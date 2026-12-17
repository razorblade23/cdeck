"""Several apps in one process, as a test run has: none is kept alive once it is no longer used,
and each hears only of what its own database commits.
"""

import gc
import json
import weakref
from pathlib import Path

from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi import FastAPI
from fastapi.testclient import TestClient
from migrated_database import fill_migrated
from sqlmodel import Session
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register

from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.workflows import cancelling


def an_app(tmp_path: Path, name: str, push_sender: FakePushSender | None = None) -> FastAPI:
    """An app with a database of its own, in the file with this name."""
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / name}.db", frontend_dist=tmp_path / "no-dist"
        ),
        github=FakeGitHub(),
        session_host=FakeSessionHost(),
        push_sender=push_sender or FakePushSender(),
        git=FakeGit(tmp_path / "worktrees"),
    )
    fill_migrated(app.state.engine)
    return app


def test_an_app_is_freed_once_it_is_no_longer_used(tmp_path: Path) -> None:
    def used(name: str, start: bool) -> weakref.ref[FastAPI]:
        app = an_app(tmp_path, name)
        if start:
            with TestClient(app) as client:
                assert client.get("/api/projects").status_code == 200
        return weakref.ref(app)

    apps = [used("a", start=True), used("b", start=True), used("c", start=False)]
    gc.collect()

    assert [app() for app in apps] == [None] * 3


def test_a_cancelled_run_is_announced_only_by_the_app_whose_database_it_is_in(
    tmp_path: Path,
) -> None:
    senders = [FakePushSender(), FakePushSender()]
    apps = [an_app(tmp_path, f"app-{n}", sender) for n, sender in enumerate(senders)]
    with TestClient(apps[0]) as first, TestClient(apps[1]) as second:
        for client in (first, second):  # so that the ids are the same in both
            register(client)
            task = make_task(client, make_project(client, tmp_path, "mine")["id"], "Fix it")

        with Session(apps[0].state.engine) as db:
            db.connection()
            db.info[cancelling.NOTIFY_KEY] = [(1, task["id"])]
            db.rollback()  # which forgets it
            db.connection()
            db.info[cancelling.NOTIFY_KEY] = [(2, task["id"])]
            db.commit()

        wait_until(lambda: senders[0].sent)

    [(_, payload)] = senders[0].sent
    assert (json.loads(payload)["event"], json.loads(payload)["run_id"]) == ("cancelled", 2)
    assert senders[1].sent == []
