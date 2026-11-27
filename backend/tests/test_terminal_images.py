"""Images pasted into a Terminal: uploaded by a request that names the Terminal's connection, and
pasted into its Session.
"""

import os
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from starlette.testclient import WebSocketTestSession
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_terminal import OWN_PAGE, terminal

from cdeck.config import Settings
from cdeck.main import create_app

PNG = b"\x89PNG\r\n\x1a\n" + b"the rest of a PNG"
JPEG = b"\xff\xd8\xff\xe0" + b"the rest of a JPEG"
WEBP = b"RIFF\x20\x00\x00\x00WEBP" + b"the rest of a WebP"
LIMIT = 30 * 1024 * 1024


@pytest.fixture
def task_id(client: TestClient, session_host: FakeSessionHost, tmp_path: Path) -> int:
    """A Task with a live Session."""
    task_id = make_task(client, make_project(client, tmp_path)["id"], "a")["id"]
    session_host.open(task_id)
    return task_id


def connection_name() -> str:
    """As the browser makes one for each connection."""
    return uuid4().hex


def joined(socket: WebSocketTestSession, session_host: FakeSessionHost) -> None:
    """Wait until the Terminal is joined to its Session."""
    wait_until(lambda: session_host.attachments)
    attachment = session_host.attachments[-1]
    # A turn of the wheel, which a read-only Terminal passes on too.
    socket.send_bytes(b"\x1b[<64;1;1M")
    wait_until(lambda: attachment.written)


def query(name: str, read_only: bool = False) -> str:
    return f"?columns=80&rows=24&connection={name}&read_only={str(read_only).lower()}"


def upload(
    client: TestClient,
    task_id: int,
    connection: str,
    content: bytes = PNG,
    name: str = "shot.png",
    headers: dict[str, str] = OWN_PAGE,
) -> httpx2.Response:
    return client.post(
        f"/api/tasks/{task_id}/terminal/images",
        params={"connection": connection, "name": name},
        content=content,
        headers={"content-type": "image/png", **headers},
    )


def pasted_name(client: TestClient, session_host: FakeSessionHost, task_id: int, **sent) -> str:
    """The name the file of an uploaded image gets, as the Session host is given it."""
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)
        assert upload(client, task_id, connection, **sent).status_code == 204
    return os.path.basename(session_host.images[-1].path)


def refused(response: httpx2.Response, session_host: FakeSessionHost) -> tuple[int, str]:
    """The status and reason of a refusal, which has kept and pasted nothing."""
    assert (session_host.images, session_host.pastes) == ([], [])
    body = response.json()
    assert body["message"]
    return response.status_code, body["reason"]


@pytest.mark.parametrize(
    ("content", "name"),
    [(PNG, "a.png"), (JPEG, "a.jpg"), (JPEG, "a.JPEG"), (WEBP, "a.webp")],
    ids=["png", "jpg", "jpeg", "webp"],
)
def test_an_image_is_kept_and_its_path_pasted_into_the_session_without_enter(
    client: TestClient, session_host: FakeSessionHost, task_id: int, content: bytes, name: str
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)
        attachment = session_host.attachments[-1]
        typed = bytes(attachment.written)

        response = upload(client, task_id, connection, content, name)

        assert response.status_code == 204
        [image] = session_host.images
        assert (image.task_id, image.content) == (task_id, content)
        assert os.path.basename(image.path) == name
        # The path alone, so no Enter, and nothing typed besides.
        assert session_host.pastes == [(task_id, image.path)]
        assert attachment.written == typed


def test_an_image_of_exactly_30_mb_is_accepted(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    content = PNG.ljust(LIMIT, b"\0")
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        assert upload(client, task_id, connection, content).status_code == 204

    assert session_host.images[0].content == content


def test_a_larger_image_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        response = upload(client, task_id, connection, PNG.ljust(LIMIT + 1, b"\0"))

    assert refused(response, session_host) == (422, "image_too_large")
    assert "30 MB" in response.json()["message"]


@pytest.mark.parametrize(
    "content",
    [
        b"GIF89a and the rest",
        b"\x00\x00\x00\x18ftypheic and the rest",
        b"%PDF-1.7",
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"RIFF\x20\x00\x00\x00WAVEfmt ",
        b"\x89PNG",
        b"plain text",
        b"",
    ],
    ids=["gif", "heic", "pdf", "svg", "wave", "cut-off", "text", "empty"],
)
def test_anything_else_is_refused_whatever_it_calls_itself(
    client: TestClient, session_host: FakeSessionHost, task_id: int, content: bytes
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        # Named and declared as a PNG.
        response = upload(client, task_id, connection, content)

    assert refused(response, session_host) == (422, "image_type")


@pytest.mark.parametrize(
    ("uploaded", "content", "stored"),
    [
        ("Screenshot from today.png", PNG, "Screenshot-from-today.png"),
        ("a\tb\nc\u00a0d\u2003e.png", PNG, "a-b-c-d-e.png"),
        ("two  spaces .png", PNG, "two--spaces-.png"),
        ("caf\u00e9 (1)#;$'\"`&.png", PNG, "caf---1--------.png"),
        ("../../etc/passwd", PNG, "-..-etc-passwd.png"),
        ("..", PNG, "image.png"),
        ("", PNG, "image.png"),
        (".hidden.png", PNG, "hidden.png"),
        ("image", JPEG, "image.jpg"),
        ("photo.png", JPEG, "photo.jpg"),
        ("photo.jpg", WEBP, "photo.webp"),
        ("photo.heic", JPEG, "photo.heic.jpg"),
        ("v1.2 notes", PNG, "v1.2-notes.png"),
        ("SHOT.PNG", PNG, "SHOT.PNG"),
        ("x" * 300 + ".png", PNG, "x" * 100 + ".png"),
    ],
)
def test_the_file_is_named_after_the_uploaded_one_safely(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    uploaded: str,
    content: bytes,
    stored: str,
) -> None:
    name = pasted_name(client, session_host, task_id, content=content, name=uploaded)

    assert name == stored


def test_an_upload_may_leave_out_the_name(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        response = client.post(
            f"/api/tasks/{task_id}/terminal/images?connection={connection}", content=PNG
        )

    assert response.status_code == 204
    assert session_host.images[0].path.endswith("/image.png")


def test_images_arrive_in_the_order_uploaded_and_a_refused_one_stops_none(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        statuses = [
            upload(client, task_id, connection, content, name).status_code
            for content, name in [(PNG, "one"), (b"GIF89a", "two"), (JPEG, "three")]
        ]

    assert statuses == [204, 422, 204]
    assert [os.path.basename(path) for _, path in session_host.pastes] == ["one.png", "three.jpg"]


def test_a_read_only_terminal_takes_no_image(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection, read_only=True)) as socket:
        joined(socket, session_host)

        response = upload(client, task_id, connection)

    assert refused(response, session_host) == (409, "read_only")


def test_read_only_belongs_to_the_connection_that_is_named(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    interactive, read_only = connection_name(), connection_name()
    with terminal(client, task_id, query(interactive)) as first:
        joined(first, session_host)
        with terminal(client, task_id, query(read_only, read_only=True)) as second:
            wait_until(lambda: len(session_host.attachments) == 2)
            joined(second, session_host)

            assert upload(client, task_id, read_only).json()["reason"] == "read_only"
            assert upload(client, task_id, interactive).status_code == 204

    assert len(session_host.pastes) == 1


def test_a_connection_that_no_terminal_has_takes_no_image(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    with terminal(client, task_id, query(connection_name())) as socket:
        joined(socket, session_host)

        response = upload(client, task_id, connection_name())

    assert refused(response, session_host) == (409, "terminal_not_live")


def test_a_terminal_that_has_been_left_takes_no_image(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)
    wait_until(lambda: session_host.attachments[0].closed)

    response = upload(client, task_id, connection)

    assert refused(response, session_host) == (409, "terminal_not_live")
    assert live_ids(session_host) == [task_id]


def test_a_terminal_whose_session_has_ended_takes_no_image(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)
        session_host.end(task_id)
        assert socket.receive_json() == {"type": "ended"}

        response = upload(client, task_id, connection)

    assert refused(response, session_host) == (409, "terminal_not_live")


def test_a_terminal_that_was_refused_takes_no_image(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.end(task_id)
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        assert socket.receive_json()["reason"] == "no_session"

        response = upload(client, task_id, connection)

    assert refused(response, session_host) == (409, "terminal_not_live")


def test_a_terminal_takes_images_for_its_own_task_only(
    client: TestClient, session_host: FakeSessionHost, task_id: int, tmp_path: Path
) -> None:
    other = make_task(client, make_project(client, tmp_path, name="other")["id"], "b")["id"]
    session_host.open(other)
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        response = upload(client, other, connection)

    assert refused(response, session_host) == (409, "terminal_not_live")


@pytest.mark.parametrize("connection", ["", "abc", "g" * 32, "A" * 32])
def test_an_upload_must_name_a_connection_as_a_browser_does(
    client: TestClient, session_host: FakeSessionHost, task_id: int, connection: str
) -> None:
    assert upload(client, task_id, connection).status_code == 422
    assert session_host.images == []


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "http://evil.example"},
        {"origin": "null"},
        {"origin": "http://testserver:9999"},
        {"host": "evil.example", "origin": "http://evil.example"},
    ],
    ids=["foreign-origin", "null-origin", "other-port", "foreign-host"],
)
def test_an_upload_from_a_disallowed_host_or_origin_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int, headers: dict[str, str]
) -> None:
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        response = upload(client, task_id, connection, headers=headers)

    assert response.status_code == 403
    assert refused(response, session_host)[1] in ("host_not_allowed", "origin_not_allowed")


def test_an_upload_the_browser_abandons_is_dropped_quietly(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    connection = connection_name()
    path = f"/api/tasks/{task_id}/terminal/images"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": f"connection={connection}".encode(),
        "headers": [(b"host", b"testserver"), (b"origin", b"http://testserver")],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    # Part of the body, then the browser is gone. TestClient can only send a whole one.
    incoming = [
        {"type": "http.request", "body": PNG, "more_body": True},
        {"type": "http.disconnect"},
    ]

    async def receive() -> dict:
        return incoming.pop(0)

    async def send(message: dict) -> None:
        pass

    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        # Raises whatever the app lets through, which a server would log as an error.
        client.portal.call(client.app, scope, receive, send)

    assert incoming == []
    assert (session_host.images, session_host.pastes) == ([], [])


def test_a_failure_of_the_session_host_is_reported(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.image_paste_failure = "tmux did not answer"
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)

        response = upload(client, task_id, connection)

    assert refused(response, session_host) == (502, "paste_failed")
    assert "tmux did not answer" in response.json()["message"]


def test_the_images_of_a_session_are_removed_once_it_ends_and_not_before(
    tmp_path: Path, session_host: FakeSessionHost
) -> None:
    settings = Settings(
        database_url="sqlite://",
        frontend_dist=tmp_path / "no-dist",
        session_watch_interval_seconds=0.01,
    )
    session_host.open(1)
    session_host.open(2)
    session_host.paste_image(1, "ends.png", PNG)
    session_host.paste_image(2, "stays.png", PNG)
    # One ends while the app is down.
    session_host.end(1)

    with TestClient(create_app(settings, session_host=session_host)):
        wait_until(lambda: len(session_host.images) == 1)
        assert session_host.images[0].task_id == 2

        # And one while it runs, with the watch turned off.
        session_host.end(2)
        wait_until(lambda: not session_host.images)
