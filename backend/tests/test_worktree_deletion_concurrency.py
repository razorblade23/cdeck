"""Deleting a Task with a Worktree and the opening of Sessions in the same Project never
interleave.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_parallel_sessions import switched_on
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_tasks import make_task
from test_worktree_concurrency import client, while_adding  # noqa: F401  (fixture)
from test_worktree_deletion import delete, deleted
from test_worktree_removal import with_worktree
from test_worktree_removal_concurrency import BUSY_MESSAGE


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:  # noqa: F811
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def test_deleting_a_task_with_a_worktree_while_a_session_is_being_opened_is_refused(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "kept")
    other = make_task(client, project["id"], "opened")
    meanwhile = while_adding(git, lambda: delete(client, task["id"], discard_unfinished=True))

    started(client, other["id"])

    assert meanwhile.got_through is True  # refused at once, rather than waiting
    refusal = meanwhile.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "session_opening")
    assert refusal.json()["message"] == BUSY_MESSAGE
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(worktree)
    assert worktree.is_dir()


def test_a_task_without_a_worktree_is_deleted_while_a_session_is_being_opened(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    project: dict,
) -> None:
    task = make_task(client, project["id"], "deleted")
    other = make_task(client, project["id"], "opened")
    meanwhile = while_adding(git, lambda: delete(client, task["id"]))

    started(client, other["id"])

    assert meanwhile.got_through is True
    assert meanwhile.response().status_code == 204


def test_a_start_during_a_deletion_waits_for_it_and_finds_the_task_gone(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    meanwhile = Meanwhile(lambda: start(client, task["id"]))
    git.during_remove = meanwhile

    deleted(client, task["id"])

    assert meanwhile.got_through is False  # it waited for the deletion
    refusal = meanwhile.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (404, "task_not_found")
    assert not worktree.exists()
    assert session_host.live_sessions() == []
