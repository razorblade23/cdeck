import os

# Keep tests off the real database file. Must run before cdeck.main is imported.
os.environ.setdefault("CDECK_DATABASE_URL", "sqlite://")
# No test syncs on a timer unless it says so in its own settings.
os.environ["CDECK_SYNC_TIMER_ENABLED"] = "false"

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_sync import make_synced_project

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def client(tmp_path: Path, github: FakeGitHub) -> Iterator[TestClient]:
    """The real app over HTTP, on a fresh in-memory database built by the startup migrations.

    The frontend is pointed at an empty directory so a local `frontend/dist` build never adds
    a catch-all route that shadows routes the tests register.
    """
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    with TestClient(create_app(settings, github=github)) as client:
        yield client


@pytest.fixture
def project(client: TestClient, tmp_path: Path) -> dict:
    """A Project with a repo, not yet holding any Issue."""
    return make_synced_project(client, tmp_path)
