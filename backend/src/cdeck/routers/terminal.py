"""The Terminal connection: one WebSocket per Terminal, joined to a Task's live Session, and the
upload of files sent there.

Terminal bytes travel as binary messages both ways, and control messages as JSON text messages:
`resize` from the browser; `ended` and `error` from the server.

A Terminal is interactive unless its connection asks to be read-only, which it stays for as long
as it lasts. Of what a read-only one sends to be typed, only turns of the mouse wheel reach the
Session. tmux's own read-only attach would drop those too.

A file is uploaded by a request of its own, which names the connection of the Terminal it was
sent to: the browser chooses that name, of its own for each connection. The upload is refused
unless a connection of that name is joined to the Task's Session and is not read-only.
"""

import asyncio
import contextlib
import re
from collections.abc import Iterator
from typing import Annotated, Literal, NamedTuple

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from cdeck.board import sessions, uploaded_files
from cdeck.board.errors import DomainError, RuleViolation
from cdeck.board.task_lookup import get_task
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import user_only
from cdeck.session_host import Attachment

router = APIRouter()
uploads = APIRouter(tags=["terminal"])  # the HTTP part, which belongs under the API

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


# What a browser names a connection by: 128 random bits in hex.
ConnectionName = Annotated[str, Query(pattern="^[0-9a-f]{32}$")]


class Connection(NamedTuple):
    task_id: int
    read_only: bool


class Terminals:
    """The Terminal connections now joined to a Session, of those the browser has named. Used from
    the app's event loop only.
    """

    def __init__(self) -> None:
        self._joined: dict[str, Connection] = {}

    @contextlib.contextmanager
    def joined(self, name: str | None, connection: Connection) -> Iterator[None]:
        """Count the connection as joined under this name, if it has one, while the context
        lasts.
        """
        if name is None:
            yield
            return
        self._joined[name] = connection
        try:
            yield
        finally:
            if self._joined.get(name) is connection:
                del self._joined[name]

    def ensure_takes_files(self, name: str, task_id: int) -> None:
        """Refuse a file unless the connection of this name shows the Task's Session and is
        not read-only.
        """
        found = self._joined.get(name)
        if found is None or found.task_id != task_id:
            raise RuleViolation(
                "terminal_not_live", "This Terminal is not showing the Session live."
            )
        if found.read_only:
            raise RuleViolation(
                "read_only", "This Terminal is read-only, so nothing can be pasted into it."
            )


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
    connection: ConnectionName | None = None,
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
        terminals: Terminals = websocket.app.state.terminals
        try:
            with terminals.joined(connection, Connection(task_id, read_only)):
                client_ended = await _relay(websocket, attachment, read_only)
        finally:
            await attachment.close()
        if not client_ended:
            return
        states = await run_in_threadpool(sessions.read_states, websocket.app.state.session_host)
        if states.has_session(task_id) is False:
            await websocket.send_json({"type": "ended"})
            await websocket.close(ENDED)
        else:
            await websocket.close(LOST)


@uploads.post(
    "/tasks/{task_id}/terminal/files",
    status_code=204,
    dependencies=[
        Depends(publishes_itself),
        user_only("paste into a Terminal"),
    ],  # the board is unchanged
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def paste_file(
    request: Request,
    task_id: int,
    connection: ConnectionName,
    name: Annotated[str, Query()] = "",
) -> None:
    """Paste the file that is the request's body into the Session that the Terminal of this
    connection shows. `name` is the uploaded file's.
    """
    terminals: Terminals = request.app.state.terminals
    try:
        content = await _read_file(request)
    except ClientDisconnect:
        return  # the browser gave up on the upload, so nobody is left to answer
    # Only now, as the Terminal may have gone while the file was on its way.
    terminals.ensure_takes_files(connection, task_id)
    await run_in_threadpool(_paste_upload, request, task_id, name, content)


def _paste_upload(request: Request, task_id: int, name: str, content: bytes) -> None:
    state = request.app.state
    # Closed before the upload is pasted, which takes tmux a while.
    with Session(state.engine) as db:
        owner = uploaded_files.owner_of(
            get_task(db, task_id), uploaded_files.scope_of(state.engine)
        )
    uploaded_files.paste_upload(state.session_host, task_id, owner, name, content)


async def _read_file(request: Request) -> bytes:
    """The request's body, refusing one larger than a file may be."""
    content = bytearray()
    size = 0
    # Taken to its end even when too large, as a browser still sending may miss the answer.
    async for chunk in request.stream():
        size += len(chunk)
        if size <= uploaded_files.MAX_FILE_BYTES:
            content += chunk
    uploaded_files.ensure_size(size)
    return bytes(content)


def _attach(websocket: WebSocket, task_id: int, columns: int, rows: int) -> Attachment:
    state = websocket.app.state
    # Closed before the Terminal is used, which may be for hours.
    with Session(state.engine) as db:
        return sessions.attach_viewer(db, state.session_host, task_id, columns, rows)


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
