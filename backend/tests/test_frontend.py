"""Serving the built frontend."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response

from cdeck.config import Settings
from cdeck.main import create_app


def get_from_built_app(dist: Path, path: str) -> Response:
    """What the app answers for the path, with `dist` as its built frontend and an `index.html`
    put there.
    """
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text("the app")
    settings = Settings(database_url="sqlite://", frontend_dist=dist)
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())

    with TestClient(app) as client:
        return client.get(path)


@pytest.mark.parametrize(
    "path", ["/", "/focus", "/focus/", "/tasks/1/terminal", "/runs/7", "/apifoo"]
)
def test_every_page_of_the_app_is_served_so_that_a_reload_stays_on_it(
    tmp_path: Path, path: str
) -> None:
    response = get_from_built_app(tmp_path, path)

    assert response.status_code == 200
    assert response.text == "the app"


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/missing", "/api/missing/7"])
def test_an_unknown_api_path_is_not_found_rather_than_answered_with_the_app(
    tmp_path: Path, path: str
) -> None:
    response = get_from_built_app(tmp_path, path)

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"detail": "Not Found"}


def test_an_api_endpoint_still_answers_with_the_app_built(tmp_path: Path) -> None:
    response = get_from_built_app(tmp_path, "/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("name", "media_type"),
    [
        ("manifest.webmanifest", "application/manifest+json"),
        ("icon-192.png", "image/png"),
        # A browser takes a service worker only as JavaScript.
        ("service-worker.js", "text/javascript; charset=utf-8"),
    ],
)
def test_the_files_that_make_the_app_installable_or_notify_are_served_as_themselves(
    tmp_path: Path, name: str, media_type: str
) -> None:
    (tmp_path / name).write_text("the file")

    response = get_from_built_app(tmp_path, f"/{name}")

    assert response.status_code == 200
    assert response.headers["content-type"] == media_type
    assert response.text == "the file"
