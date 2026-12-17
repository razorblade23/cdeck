"""Remove Worktree and the opening of Sessions in the same Project never interleave.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_tasks import make_task
from worktree_helpers import (
    BUSY_MESSAGE,
    directory,
    remove,
    update,
    while_adding,
    with_worktree,
)

from cdeck.board.worktrees import remove_worktree


def test_a_removal_while_a_session_is_being_opened_in_the_project_is_refused(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "kept")
    other = make_task(client, project["id"], "opened")
    meanwhile = while_adding(git, lambda: remove(client, task["id"]))

    started(client, other["id"])

    assert meanwhile.got_through is True  # refused at once, rather than waiting
    refusal = meanwhile.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "session_opening")
    assert refusal.json()["message"] == BUSY_MESSAGE
    assert worktree.is_dir()
    assert git.removed == []


pytestmark = pytest.mark.parallel_sessions


def test_a_removal_during_the_launch_of_a_session_of_the_task_is_refused(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    meanwhile = Meanwhile(lambda: remove(client, task["id"], discard_unfinished=True))
    session_host.during_launch = meanwhile

    started(client, task["id"])

    refusal = meanwhile.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "session_opening")
    assert directory(session_host) == worktree
    assert worktree.is_dir()
    assert git.removed == []


def test_a_start_during_a_removal_waits_for_it_and_runs_in_a_new_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    branch = git.branch_of(worktree)
    meanwhile = Meanwhile(lambda: start(client, task["id"]), held_back=True)
    git.during_remove = meanwhile

    assert remove(client, task["id"]).status_code == 200

    assert meanwhile.got_through is False  # it waited for the removal
    assert meanwhile.response().status_code == 200
    made = directory(session_host)
    assert made != worktree
    assert made.is_dir()
    assert not worktree.exists()
    assert git.branch_of(made) == branch


def test_a_removal_that_waits_for_the_turn_goes_ahead_once_the_opening_is_through(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "removed")
    other, _ = with_worktree(client, session_host, project, "opened")

    def remove_waiting() -> None:
        with Session(client.app.state.engine) as db:
            remove_worktree(
                db, session_host, git, task["id"], discard_unfinished=False, wait_for_turn=True
            )

    meanwhile = Meanwhile(remove_waiting, held_back=True)
    session_host.during_launch = meanwhile
    started(client, other["id"])

    meanwhile.response()  # raises nothing
    assert meanwhile.got_through is False  # it waited for the opening
    assert not worktree.exists()
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] is None


def test_a_working_directory_change_during_a_removal_is_refused_saying_what_holds_it(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
) -> None:
    task, _ = with_worktree(client, session_host, project)
    other = tmp_path / "other"
    git.make_repository(other)
    meanwhile = Meanwhile(lambda: update(client, project["id"], working_dir=str(other)))
    git.during_remove = meanwhile

    assert remove(client, task["id"]).status_code == 200

    assert meanwhile.got_through is True  # refused at once, rather than waiting
    refusal = meanwhile.response().json()
    assert refusal["reason"] == "session_opening"
    assert refusal["message"] == BUSY_MESSAGE
