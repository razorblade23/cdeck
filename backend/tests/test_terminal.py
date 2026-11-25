"""The Terminal connection: one WebSocket per Terminal, joined to a Task's live Session."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import anyio
import pytest
from fake_session_host import FakeAttachment, FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect
from test_projects import make_project
from test_sessions import stopped
from test_sync_timer import wait_until
from test_tasks import make_task

# What a browser on the page cdeck served sends: TestClient's own Host, and its Origin.
OWN_PAGE = {"origin": "http://testserver"}


@contextmanager
def terminal(
    client: TestClient,
    task_id: int,
    query: str = "?columns=100&rows=30",
    headers: dict[str, str] = OWN_PAGE,
) -> Iterator[WebSocketTestSession]:
    path = f"/ws/tasks/{task_id}/terminal{query}"
    with client.websocket_connect(path, headers=headers) as socket:
        yield socket


@pytest.fixture
def task_id(client: TestClient, tmp_path: Path) -> int:
    return make_task(client, make_project(client, tmp_path)["id"], "a")["id"]


def refusal(client: TestClient, task_id: int) -> dict:
    """What a Terminal is told before the server closes it without attaching."""
    with terminal(client, task_id) as socket:
        message = socket.receive_json()
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4000
    return message


def test_a_task_without_a_live_session_is_refused_a_terminal(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    message = refusal(client, task_id)

    assert (message["type"], message["reason"]) == ("error", "no_session")
    assert message["message"]
    assert session_host.attachments == []


def test_a_task_that_does_not_exist_is_refused_a_terminal(
    client: TestClient, session_host: FakeSessionHost
) -> None:
    session_host.open(99)  # a Session for no Task of cdeck's is not to be joined

    message = refusal(client, 99)

    assert (message["type"], message["reason"]) == ("error", "task_not_found")
    assert session_host.attachments == []


def test_a_terminal_is_refused_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.listing_failure = "tmux did not answer"

    message = refusal(client, task_id)

    assert message["reason"] == "sessions_unreadable"
    assert "tmux did not answer" in message["message"]


def test_a_terminal_is_refused_when_attaching_fails(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.open(task_id)
    session_host.attach_failure = "no pseudo-terminal left"

    message = refusal(client, task_id)

    assert message["reason"] == "attach_failed"
    assert "no pseudo-terminal left" in message["message"]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "http://evil.example"},
        {"origin": "null"},
        {"origin": "http://testserver:9999"},
        {"host": "evil.example", "origin": "http://evil.example"},
    ],
    ids=["no-origin", "foreign-origin", "null-origin", "other-port", "foreign-host"],
)
def test_only_cdecks_own_page_may_open_a_terminal(
    client: TestClient, session_host: FakeSessionHost, task_id: int, headers: dict[str, str]
) -> None:
    session_host.open(task_id)

    with pytest.raises(WebSocketDisconnect) as closed, terminal(client, task_id, headers=headers):
        pass

    assert closed.value.code == 1008
    assert session_host.attachments == []


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?columns=80",
        "?columns=0&rows=24",
        "?columns=80&rows=0",
        "?columns=100000&rows=24",
        "?columns=wide&rows=24",
    ],
)
def test_a_terminal_must_give_a_sensible_initial_size(
    client: TestClient, session_host: FakeSessionHost, task_id: int, query: str
) -> None:
    session_host.open(task_id)

    with pytest.raises(WebSocketDisconnect) as closed, terminal(client, task_id, query):
        pass

    assert closed.value.code == 1008
    assert session_host.attachments == []


def viewer(session_host: FakeSessionHost) -> FakeAttachment:
    """The one viewer attached, once the app has attached it."""
    wait_until(lambda: session_host.attachments)
    [attachment] = session_host.attachments
    return attachment


@pytest.fixture
def live_task_id(session_host: FakeSessionHost, task_id: int) -> int:
    session_host.open(task_id)
    return task_id


def test_a_terminal_joins_the_tasks_session_at_its_initial_size(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id, "?columns=132&rows=43"):
        attachment = viewer(session_host)

        assert (attachment.task_id, attachment.sizes) == (live_task_id, [(132, 43)])


def test_a_task_in_done_with_a_live_session_has_a_terminal(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    done = make_task(client, make_project(client, tmp_path)["id"], column="done")
    session_host.open(done["id"])

    with terminal(client, done["id"]) as socket:
        viewer(session_host).show(b"still here")

        assert socket.receive_bytes() == b"still here"


def test_what_the_session_shows_reaches_the_browser_unchanged(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    # Not text: a read may well end in the middle of a character.
    outputs = [b"\x1b[2J hello", bytes(range(256)), "\u2713".encode()[:2]]

    with terminal(client, live_task_id) as socket:
        for output in outputs:
            viewer(session_host).show(output)

        assert [socket.receive_bytes() for _ in outputs] == outputs


def test_what_the_browser_types_reaches_the_session_unchanged(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as socket:
        socket.send_bytes(b"yes\r")
        socket.send_bytes(b"\x1b\x03" + bytes(range(256)))

        attachment = viewer(session_host)
        wait_until(lambda: len(attachment.written) == 262)
        assert attachment.written == b"yes\r\x1b\x03" + bytes(range(256))


def test_the_browser_resizes_its_viewer(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as socket:
        socket.send_json({"type": "resize", "columns": 90, "rows": 20})
        socket.send_json({"type": "resize", "columns": 200, "rows": 60})

        attachment = viewer(session_host)
        wait_until(lambda: len(attachment.sizes) == 3)
        assert attachment.sizes == [(100, 30), (90, 20), (200, 60)]


@pytest.mark.parametrize(
    "message",
    [
        "yes",
        "[1]",
        "{}",
        '{"type": "shout"}',
        '{"type": "resize"}',
        '{"type": "resize", "columns": 0, "rows": 20}',
        '{"type": "resize", "columns": 90, "rows": 100000}',
        '{"type": "resize", "columns": "wide", "rows": 20}',
    ],
)
def test_a_text_message_that_is_no_control_message_is_ignored(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int, message: str
) -> None:
    with terminal(client, live_task_id) as socket:
        socket.send_text(message)
        socket.send_bytes(b"after")

        attachment = viewer(session_host)
        wait_until(lambda: attachment.written)
        # Text is never typed into the Session.
        assert (attachment.written, attachment.sizes) == (b"after", [(100, 30)])


def test_leaving_a_terminal_closes_its_viewer_and_leaves_the_session_running(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id):
        attachment = viewer(session_host)
        assert not attachment.closed

    wait_until(lambda: attachment.closed)
    assert live_ids(session_host) == [live_task_id]


def test_closing_one_terminal_leaves_another_on_the_same_session_open(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as kept:
        first = viewer(session_host)
        with terminal(client, live_task_id):
            wait_until(lambda: len(session_host.attachments) == 2)
            second = session_host.attachments[1]
        wait_until(lambda: second.closed)

        first.show(b"still joined")

        assert kept.receive_bytes() == b"still joined"
        assert not first.closed


def test_a_terminal_cut_off_while_it_is_still_closing_is_cancelled_cleanly(
    client: TestClient,
    session_host: FakeSessionHost,
    live_task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def read_slow_to_stop(self: FakeAttachment) -> bytes:
        try:
            await anyio.sleep_forever()
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.sleep(0.05)

    monkeypatch.setattr(FakeAttachment, "read", read_slow_to_stop)

    # Leaving cancels the app right after the disconnect, while the read is still stopping. The
    # app must pass that cancellation on as its own, or leaving raises CancelledError here.
    with terminal(client, live_task_id):
        attachment = viewer(session_host)

    wait_until(lambda: attachment.closed)


def last_messages(socket: WebSocketTestSession) -> tuple[list[dict], int]:
    """The messages left on a Terminal the server closes, and the code it closes with."""
    messages = []
    while True:
        message = socket.receive()
        if message["type"] == "websocket.close":
            return messages, message["code"]
        messages.append(message)


def test_a_terminal_is_told_that_its_session_ended_after_the_last_output(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as socket:
        attachment = viewer(session_host)
        attachment.show(b"bye")
        session_host.end(live_task_id)

        assert socket.receive_bytes() == b"bye"
        assert socket.receive_json() == {"type": "ended"}
        assert last_messages(socket) == ([], 1000)
    wait_until(lambda: attachment.closed)


def test_stopping_a_session_ends_its_terminal(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as socket:
        viewer(session_host)
        stopped(client, live_task_id)

        assert socket.receive_json() == {"type": "ended"}


@pytest.mark.parametrize(
    "listing_failure", [None, "tmux did not answer"], ids=["still-live", "cannot-tell"]
)
def test_a_viewer_lost_without_the_session_known_to_have_ended_is_a_lost_connection(
    client: TestClient,
    session_host: FakeSessionHost,
    live_task_id: int,
    listing_failure: str | None,
) -> None:
    with terminal(client, live_task_id) as socket:
        attachment = viewer(session_host)
        session_host.listing_failure = listing_failure
        attachment.exit()

        # No message says the Session ended.
        assert last_messages(socket) == ([], 1011)
    wait_until(lambda: attachment.closed)


def test_a_terminal_that_lost_track_of_its_session_learns_why_and_then_that_it_is_gone(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id) as socket:
        viewer(session_host)
        session_host.listing_failure = "tmux did not answer"
        session_host.end(live_task_id)

        assert last_messages(socket) == ([], 1011)

    # What the browser's next tries are told.
    assert "tmux did not answer" in refusal(client, live_task_id)["message"]
    session_host.listing_failure = None
    assert refusal(client, live_task_id)["reason"] == "no_session"


READ_ONLY = "?columns=100&rows=30&read_only=true"

# As a terminal reports the wheel turned over column 12 of row 7.
WHEEL_UP = b"\x1b[<64;12;7M"
WHEEL_DOWN = b"\x1b[<65;12;7M"


def forwarded(socket: WebSocketTestSession, session_host: FakeSessionHost, sent: bytes) -> bytes:
    """What reaches the Session of one message sent on a read-only Terminal."""
    marker = b"\x1b[<65;999;999M"  # forwarded, so it shows that `sent` has been dealt with
    attachment = viewer(session_host)
    socket.send_bytes(sent)
    socket.send_bytes(marker)
    wait_until(lambda: attachment.written.endswith(marker))
    return bytes(attachment.written.removesuffix(marker))


def test_a_read_only_terminal_drops_typing_and_forwards_the_wheel(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        socket.send_bytes(b"1")
        socket.send_bytes(b"\r")
        socket.send_bytes(WHEEL_UP)
        socket.send_bytes(b"\x1b")

        assert forwarded(socket, session_host, WHEEL_DOWN) == WHEEL_UP + WHEEL_DOWN


@pytest.mark.parametrize("button", [64, 65, 68, 72, 80, 93])
def test_a_read_only_terminal_forwards_the_wheel_with_or_without_modifiers(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int, button: int
) -> None:
    turn = b"\x1b[<%d;1;1000M" % button

    with terminal(client, live_task_id, READ_ONLY) as socket:
        assert forwarded(socket, session_host, turn) == turn


@pytest.mark.parametrize(
    "sent",
    [
        b"rm -rf ~\r",
        b"\x03",
        b"\x1b[A\x1b[B",  # arrow keys, which is what some terminals make of the wheel
        b"\x1b[200~pasted\ntext\x1b[201~",
        b"\x1b[<0;5;5M",  # a click
        b"\x1b[<0;5;5m",  # and its release
        b"\x1b[<2;5;5M",  # a right click
        b"\x1b[<32;5;5M",  # a drag
        b"\x1b[<35;5;5M",  # the pointer moving
        b"\x1b[<66;5;5M",  # a button beside the wheel's two
        b"\x1b[<96;5;5M",  # motion
        b"\x1b[<192;5;5M",
        b"\x1b[<320;5;5M",  # 64, to whoever reads only its low byte
        b"\x1b[<64;5;5m",
        b"\x1b[<64;0;5M",
        b"\x1b[<64;5;0M",
        b"\x1b[<64;5M",
        b"\x1b[<64;5;5;5M",
        b"\x1b[<64;-5;5M",
        b"\x1b[<64;5;99999999999M",
        b"\x1b[<64;5\r;5M",
        b"\x1b[<64;5;5\r",
        b"\x1b[<64;5;5",
        b"[<64;5;5M",
        b"\x1b[M`%%",  # the older form of a wheel report, which tmux does not ask for
        bytes(range(256)),
    ],
)
def test_a_read_only_terminal_drops_everything_but_the_wheel(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int, sent: bytes
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        assert forwarded(socket, session_host, sent) == b""


@pytest.mark.parametrize(
    "sent",
    [
        b"y" + WHEEL_UP,
        WHEEL_UP + b"\r",
        b"\x1b" + WHEEL_UP,
        b"\x1b[<64;5;" + WHEEL_UP,
        b"\x1b[200~" + WHEEL_UP + b"\x1b[201~",
        b"\x1b[<0;5;5M" + WHEEL_UP + b"\x1b[<0;5;5m",
    ],
)
def test_a_read_only_terminal_takes_the_wheel_out_of_whatever_surrounds_it(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int, sent: bytes
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        assert forwarded(socket, session_host, sent) == WHEEL_UP


@pytest.mark.parametrize("cut", range(1, len(WHEEL_UP)))
def test_a_read_only_terminal_does_not_put_together_what_is_sent_in_pieces(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int, cut: int
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        socket.send_bytes(WHEEL_UP[:cut])

        assert forwarded(socket, session_host, WHEEL_UP[cut:]) == b""


def test_resizes_apply_to_a_read_only_terminal(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        socket.send_json({"type": "resize", "columns": 90, "rows": 20})

        attachment = viewer(session_host)
        wait_until(lambda: len(attachment.sizes) == 2)
        assert attachment.sizes == [(100, 30), (90, 20)]


def test_a_text_message_types_nothing_on_a_read_only_terminal(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    with terminal(client, live_task_id, READ_ONLY) as socket:
        socket.send_text("yes\r")
        socket.send_text(WHEEL_UP.decode())

        assert forwarded(socket, session_host, b"") == b""


def test_a_terminal_that_says_it_is_not_read_only_types_into_the_session(
    client: TestClient, session_host: FakeSessionHost, live_task_id: int
) -> None:
    # One that says nothing about it does too: see the tests of typing above.
    with terminal(client, live_task_id, "?columns=100&rows=30&read_only=false") as socket:
        socket.send_bytes(b"yes\r")

        attachment = viewer(session_host)
        wait_until(lambda: attachment.written)
        assert attachment.written == b"yes\r"


@pytest.mark.parametrize("value", ["", "maybe", "2"])
def test_a_terminal_must_say_clearly_whether_it_is_read_only(
    client: TestClient, session_host: FakeSessionHost, task_id: int, value: str
) -> None:
    session_host.open(task_id)
    query = f"?columns=80&rows=24&read_only={value}"

    with pytest.raises(WebSocketDisconnect) as closed, terminal(client, task_id, query):
        pass

    assert closed.value.code == 1008
    assert session_host.attachments == []
