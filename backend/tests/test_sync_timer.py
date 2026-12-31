"""The timer: every unarchived Project with a repo is synced at startup and then on an interval.

The app runs on a database file, so it can be restarted with the timer on, and so the timer's
Syncs and the test's requests don't share a connection.
"""

import time
from collections.abc import Callable
from pathlib import Path
from threading import Event

from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_archiving import archive, unarchive
from test_projects import make_project
from test_sync import NEVER_SYNCED, numbers
from test_tasks import board

from cdeck.config import Settings
from cdeck.github import GitHubError
from cdeck.main import create_app


def wait_until(condition: Callable[[], object], seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting for the timer"
        time.sleep(0.01)


def test_the_timer_syncs_at_startup_and_then_on_each_interval(
    github: FakeGitHub, tmp_path: Path
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        sync_timer_enabled=False,
    )
    with TestClient(create_app(settings, github=github, session_host=FakeSessionHost())) as client:
        broken, crashing, archived, plain, healthy = (
            make_project(client, tmp_path, name, github_repo=repo)["id"]
            for name, repo in [
                ("broken", "octo/broken"),
                ("crashing", "octo/crashing"),
                ("archived", "octo/archived"),
                ("plain", None),
                ("healthy", "octo/healthy"),
            ]
        )
        archive(client, archived)
    for name in ("broken", "crashing", "archived", "healthy"):
        github.open_issue(f"octo/{name}", 1)
    github.crashes["octo/broken"] = GitHubError("Repository not found.")
    github.crashes["octo/crashing"] = RuntimeError("boom")
    fetching, release = Event(), Event()
    github.during_fetch = lambda: (fetching.set(), release.wait(timeout=10))

    settings = settings.model_copy(
        update={"sync_timer_enabled": True, "sync_interval_seconds": 0.05}
    )
    with TestClient(create_app(settings, github=github, session_host=FakeSessionHost())) as client:
        # Startup and requests carry on while the first read of GitHub has not come back.
        assert fetching.wait(timeout=10)
        assert numbers(board(client, healthy)["intake"]) == []
        make_project(client, tmp_path, "meanwhile")
        release.set()

        wait_until(lambda: numbers(board(client, healthy)["intake"]) == [1])
        assert board(client, broken)["sync_status"]["last_error"] == "Repository not found."
        assert "RuntimeError" in board(client, crashing)["sync_status"]["last_error"]
        assert board(client, plain)["sync_status"] == NEVER_SYNCED

        github.open_issue("octo/healthy", 2)
        wait_until(lambda: numbers(board(client, healthy)["intake"]) == [1, 2])

    with TestClient(
        create_app(
            settings.model_copy(update={"sync_timer_enabled": False}),
            github=github,
            session_host=FakeSessionHost(),
        )
    ) as client:
        unarchive(client, archived)
        assert board(client, archived)["intake"] == []


def test_the_timer_runs_every_300_seconds_unless_set_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_SYNC_TIMER_ENABLED", raising=False)
    monkeypatch.delenv("CDECK_SYNC_INTERVAL_SECONDS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.sync_timer_enabled is True
    assert settings.sync_interval_seconds == 300
