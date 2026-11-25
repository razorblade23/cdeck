"""The Terminal connection: one WebSocket per Terminal, joined to a Task's live Session.

Terminal bytes travel as binary messages both ways, and control messages as JSON text messages:
`resize` from the browser; `ended` and `error` from the server.

A Terminal is interactive unless its connection asks to be read-only, which it stays for as long
as it lasts. Of what a read-only one sends to be typed, only turns of the mouse wheel reach the
Session. tmux's own read-only attach would drop those too.
"""

import asyncio
import contextlib
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from cdeck.board import claude_sessions
from cdeck.board.errors import DomainError
from cdeck.session_host import Attachment

router = APIRouter()

# The codes the server closes with, which tell the browser what happened.
ENDED = 1000  # the Session ended, as an `ended` message has said
POLICY_VIOLATION = 1008
LOST = 1011  # the viewer was lost, and the Session may well be live
REFUSED = 4000  # no Terminal can be opened, as an `error` message has said

Size = Annotated[int, Field(ge=1, le=1000)]  # of a screen, in character cells


# A mouse report in the SGR form, which is the one tmux asks a terminal for: the button, then
# the column and the row, counted from 1.
MOUSE_PRESS = re.compile(rb"\x1b\[<([0-9]{1,3});[1-9][0-9]{0,3};[1-9][0-9]{0,3}M")
WHEEL_BUTTONS = (64, 65)  # up and down
MODIFIERS = 4 | 8 | 16  # Shift, Alt and Ctrl, added to a button


class Resize(BaseModel):
    type: Literal["resize"]
    columns: Size
    rows: Size


@router.websocket("/ws/tasks/{task_id}/terminal")
async def terminal(
    websocket: WebSocket,
    task_id: int,
    columns: Annotated[Size, Query()],
    rows: Annotated[Size, Query()],
    read_only: Annotated[bool, Query()] = False,
) -> None:
    # The access middleware refuses a foreign Origin but lets a request without one pass. A
    # browser always sends one here, and this connection types into a Session.
    if "origin" not in websocket.headers:
        await websocket.close(POLICY_VIOLATION)
        return
    await websocket.accept()
    # A browser that has gone needs telling nothing more.
    with contextlib.suppress(WebSocketDisconnect):
        try:
            attachment = await run_in_threadpool(_attach, websocket, task_id, columns, rows)
        except DomainError as error:
            # A refused handshake would look to the browser like a dropped connection.
            await websocket.send_json(
                {"type": "error", "reason": error.reason, "message": error.message}
            )
            await websocket.close(REFUSED)
            return
        try:
            client_ended = await _relay(websocket, attachment, read_only)
        finally:
            await attachment.close()
        if not client_ended:
            return
        states = await run_in_threadpool(
            claude_sessions.read_states, websocket.app.state.session_host
        )
        if states.has_session(task_id) is False:
            await websocket.send_json({"type": "ended"})
            await websocket.close(ENDED)
        else:
            await websocket.close(LOST)


def _attach(websocket: WebSocket, task_id: int, columns: int, rows: int) -> Attachment:
    state = websocket.app.state
    # Closed before the Terminal is used, which may be for hours.
    with Session(state.engine) as db:
        return claude_sessions.attach_viewer(db, state.session_host, task_id, columns, rows)


async def _relay(websocket: WebSocket, attachment: Attachment, read_only: bool) -> bool:
    """Pass bytes and resizes between the browser and its viewer until either side is gone.

    Returns whether it was the viewer's client that ended.
    """
    output = asyncio.create_task(_send_output(websocket, attachment))
    # Apart, so that a browser that takes no output can still type and be seen to leave.
    received = asyncio.create_task(_receive_input(websocket, attachment, read_only))
    try:
        done, _ = await asyncio.wait((output, received), return_when=asyncio.FIRST_COMPLETED)
    finally:
        output.cancel()
        received.cancel()
        # Not `gather`: cancelled itself, it raises a task's CancelledError in place of the one
        # it was sent, which a cancel scope then doesn't know for its own and lets through.
        await asyncio.wait((output, received))
    for task in done:
        task.result()  # raises whatever went wrong
    return received not in done


async def _send_output(websocket: WebSocket, attachment: Attachment) -> None:
    # A send waits while the browser is behind, so nothing more is read meanwhile.
    while output := await attachment.read():
        await websocket.send_bytes(output)


async def _receive_input(websocket: WebSocket, attachment: Attachment, read_only: bool) -> None:
    """Returns once the browser has disconnected."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        if message.get("bytes") is not None:
            typed = message["bytes"]
            await attachment.write(_wheel_turns(typed) if read_only else typed)
            continue
        try:
            resize = Resize.model_validate_json(message["text"])
        except ValidationError:
            continue  # nothing cdeck's own page sends
        attachment.resize(resize.columns, resize.rows)


def _wheel_turns(typed: bytes) -> bytes:
    """The reports of the mouse wheel that are whole within one message, and nothing else.

    Nothing is carried over to the next message, so however the bytes are cut up, only whole
    reports are passed on.
    """
    return b"".join(
        report[0]
        for report in MOUSE_PRESS.finditer(typed)
        if int(report[1]) & ~MODIFIERS in WHEEL_BUTTONS
    )
