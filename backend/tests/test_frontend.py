"""Serving the built frontend."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.mark.parametrize("path", ["/", "/focus", "/focus/", "/tasks/1/terminal"])
def test_every_page_of_the_app_is_served_so_that_a_reload_stays_on_it(
    tmp_path: Path, path: str
) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("the app")
    settings = Settings(database_url="sqlite://", frontend_dist=dist)
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())

    with TestClient(app) as client:
        response = client.get(path)

    assert response.status_code == 200
    assert response.text == "the app"
