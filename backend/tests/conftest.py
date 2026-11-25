import os

# Keep tests off the real database file. Must run before cdeck.main is imported.
os.environ.setdefault("CDECK_DATABASE_URL", "sqlite://")
# No test syncs on a timer unless it says so in its own settings.
os.environ["CDECK_SYNC_TIMER_ENABLED"] = "false"
# Nor watches the Session host, whose listings a test may be counting on for itself.
os.environ["CDECK_SESSION_WATCH_ENABLED"] = "false"
# TestClient names itself "testserver" as the Host of its requests.
os.environ["CDECK_ALLOWED_HOSTS"] = "testserver"
# Every test passes the app a fake Session host. Should one forget, it still can't reach a
# tmux server of the user's.
os.environ.pop("TMUX", None)
os.environ["TMUX_TMPDIR"] = os.devnull  # no directory, so tmux can make no socket in it

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_sync import make_synced_project

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def session_host() -> FakeSessionHost:
    return FakeSessionHost()


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    """The real app over HTTP, on a fresh in-memory database built by the startup migrations.

    The frontend is pointed at an empty directory so a local `frontend/dist` build never adds
    a catch-all route that shadows routes the tests register.
    """
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        yield client


@pytest.fixture
def project(client: TestClient, tmp_path: Path) -> dict:
    """A Project with a repo, not yet holding any Issue."""
    return make_synced_project(client, tmp_path)
