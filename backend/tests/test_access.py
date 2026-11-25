"""Which Host and Origin headers the app answers for."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def app_client(tmp_path: Path) -> Iterator[TestClient]:
    """The app with no access settings, serving a built frontend and a WebSocket to greet."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("the app")
    (dist / "assets" / "app.js").write_text("the script")
    settings = Settings(database_url="sqlite://", frontend_dist=dist, allowed_hosts="")
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())

    @app.websocket("/ws/_greet")
    async def greet(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("hello")

    with TestClient(app) as client:
        yield client


# The API, a mounted static file, a page of the app, and the HTTP routes FastAPI adds itself.
PATHS = ["/api/health", "/assets/app.js", "/", "/projects/1", "/openapi.json"]


def greeting(client: TestClient, headers: dict[str, str]) -> str:
    with client.websocket_connect("/ws/_greet", headers=headers) as websocket:
        return websocket.receive_text()


@pytest.mark.parametrize(
    "host",
    ["localhost", "localhost:8420", "127.0.0.1", "127.0.0.1:5173", "[::1]", "[::1]:8420"]
    + ["LocalHost:8420"],
)
@pytest.mark.parametrize("path", PATHS)
def test_local_host_names_are_always_allowed(app_client: TestClient, host: str, path: str) -> None:
    assert app_client.get(path, headers={"host": host}).status_code == 200


@pytest.mark.parametrize("host", ["127.0.0.1:8420", "[::1]:8420", "localhost"])
def test_a_websocket_for_a_local_host_name_is_accepted(app_client: TestClient, host: str) -> None:
    assert greeting(app_client, {"host": host}) == "hello"


FOREIGN_HOSTS = [
    "evil.example",
    "evil.example:8420",
    "localhost.evil.example",
    "127.0.0.1.evil.example",
    "evil.example@localhost",
    "localhost@evil.example",
    "localhost/evil.example",
    "localhost, evil.example",
    "localhost:evil.example",
    "[::1].evil.example",
    "[evil.example]",
    "::1",
    "",
]


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
@pytest.mark.parametrize("path", PATHS)
def test_a_request_for_a_foreign_host_is_refused(
    app_client: TestClient, host: str, path: str
) -> None:
    response = app_client.get(path, headers={"host": host})

    assert response.status_code == 403
    assert response.json()["reason"] == "host_not_allowed"
    assert "CDECK_ALLOWED_HOSTS" in response.json()["message"]


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_a_websocket_for_a_foreign_host_is_refused(app_client: TestClient, host: str) -> None:
    with pytest.raises(WebSocketDisconnect) as refusal:
        greeting(app_client, {"host": host})

    assert refusal.value.code == 1008


@pytest.mark.parametrize(
    ("host", "origin"),
    [
        # Production: the page and the API come from one server.
        ("127.0.0.1:8420", "http://127.0.0.1:8420"),
        ("localhost:8420", "http://localhost:8420"),
        ("[::1]:8420", "http://[::1]:8420"),
        # The development proxy, which keeps the Host the browser sent.
        ("localhost:5173", "http://localhost:5173"),
        ("LocalHost:5173", "http://localhost:5173"),
        # A default port may be written or left out.
        ("localhost", "https://localhost"),
        ("localhost:443", "https://localhost"),
        ("localhost:80", "http://localhost"),
    ],
)
def test_an_origin_for_the_same_host_is_accepted(
    app_client: TestClient, host: str, origin: str
) -> None:
    headers = {"host": host, "origin": origin}

    assert app_client.get("/api/health", headers=headers).status_code == 200
    assert app_client.get("/assets/app.js", headers=headers).status_code == 200
    assert greeting(app_client, dict(headers)) == "hello"


FOREIGN_ORIGINS = [
    "http://evil.example",
    "https://evil.example:8420",
    "http://localhost.evil.example:8420",
    # Allowed host names, but not the host the request names.
    "http://127.0.0.1:8420",
    "http://[::1]:8420",
    # Another server on the same machine.
    "http://localhost:3000",
    "http://localhost",
    "https://localhost",
    # Not an origin of a web page.
    "null",
    "",
    "localhost:8420",
    "file://localhost:8420",
    "http://localhost:8420/",
    "http://evil.example@localhost:8420",
    "http://localhost:8420 http://evil.example",
]


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
@pytest.mark.parametrize("path", PATHS)
def test_a_request_with_a_foreign_origin_is_refused(
    app_client: TestClient, origin: str, path: str
) -> None:
    response = app_client.get(path, headers={"host": "localhost:8420", "origin": origin})

    assert response.status_code == 403
    assert response.json()["reason"] == "origin_not_allowed"


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
def test_a_websocket_with_a_foreign_origin_is_refused(app_client: TestClient, origin: str) -> None:
    with pytest.raises(WebSocketDisconnect) as refusal:
        greeting(app_client, {"host": "localhost:8420", "origin": origin})

    assert refusal.value.code == 1008


@pytest.mark.parametrize("header", ["host", "origin"])
def test_a_request_sending_a_header_twice_is_refused(app_client: TestClient, header: str) -> None:
    headers = [
        ("host", "localhost"),
        ("origin", "http://localhost"),
        (header, "http://localhost" if header == "origin" else "localhost"),
    ]

    assert app_client.get("/api/health", headers=headers).status_code == 403


def test_a_foreign_origin_changes_nothing_on_the_board(
    app_client: TestClient, tmp_path: Path
) -> None:
    response = app_client.post(
        "/api/projects",
        json={"name": "p", "working_dir": str(tmp_path)},
        headers={"host": "localhost", "origin": "http://evil.example"},
    )

    assert response.status_code == 403
    assert app_client.get("/api/projects", headers={"host": "localhost"}).json() == []


@pytest.mark.parametrize(
    "setting",
    [
        "box.tail1234.ts.net",
        " BOX.tail1234.ts.net , other.example ",
        "other.example,box.tail1234.ts.net,",
    ],
)
def test_the_allow_list_setting_adds_host_names(monkeypatch, tmp_path: Path, setting: str) -> None:
    monkeypatch.setenv("CDECK_ALLOWED_HOSTS", setting)
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())
    name = "box.tail1234.ts.net"

    with TestClient(app) as client:

        def status(host: str, origin: str | None = None) -> int:
            headers = {"host": host} | ({"origin": origin} if origin else {})
            return client.get("/api/health", headers=headers).status_code

        assert status(name) == 200
        assert status(name, f"https://{name}") == 200
        assert status("localhost") == 200  # still allowed
        assert status("evil.example") == 403
        assert status(f"sub.{name}") == 403
        assert status(name, "https://evil.example") == 403
        # Both names are allowed, but a page on one may not call the other.
        assert status(name, "http://localhost") == 403
        assert status("localhost", f"https://{name}") == 403


@pytest.mark.parametrize("setting", ["fd7a:115c:a1e0::1", "[FD7A:115C:A1E0::1]"])
def test_an_ipv6_address_can_be_allowed_with_or_without_brackets(
    tmp_path: Path, setting: str
) -> None:
    settings = Settings(
        database_url="sqlite://", frontend_dist=tmp_path / "no-dist", allowed_hosts=setting
    )
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())

    with TestClient(app) as client:
        response = client.get("/api/health", headers={"host": "[fd7a:115c:a1e0::1]:8420"})

    assert response.status_code == 200


def test_cdeck_listens_on_localhost_and_allows_no_other_name_unless_set(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_HOST", raising=False)
    monkeypatch.delenv("CDECK_ALLOWED_HOSTS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.host == "127.0.0.1"
    assert settings.allowed_hosts == ""
