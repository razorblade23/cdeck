"""A Done Task's Worktree is removed only once no Session is being opened in its Project.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import move, moved
from test_parallel_sessions import switched_on
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_tasks import board, make_task, titles
from test_worktree_concurrency import client  # noqa: F401  (fixture)
from test_worktree_done import shown_worktree
from test_worktree_removal import with_worktree


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:  # noqa: F811
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def test_a_move_to_done_during_an_opening_is_saved_at_once_and_removes_once_it_is_through(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "finished")
    opened = make_task(client, project["id"], "opened")
    other = make_task(client, project["id"], "other")
    meanwhile = Meanwhile(lambda: move(client, task["id"], "done"))

    def during_the_opening() -> None:
        meanwhile()
        assert titles(board(client, project["id"])["done"]) == ["finished"]
        moved(client, other["id"], "next")  # no lock is held while the removal waits
        assert worktree.is_dir()
        assert git.removed == []

    session_host.during_launch = during_the_opening

    started(client, opened["id"])

    assert meanwhile.got_through is False  # it answers only once the removal has been tried
    response = meanwhile.response()
    assert response.status_code == 200, response.text
    assert response.json()["worktree_path"] is None
    assert not worktree.exists()


def test_a_task_moved_out_of_done_while_its_removal_waits_keeps_its_worktree(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "reopened")
    opened = make_task(client, project["id"], "opened")
    meanwhile = Meanwhile(lambda: move(client, task["id"], "done"))

    def during_the_opening() -> None:
        meanwhile()
        moved(client, task["id"], "next")

    session_host.during_launch = during_the_opening

    started(client, opened["id"])

    assert meanwhile.response().status_code == 200
    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert worktree.is_dir()
    assert git.removed == []


def test_a_task_moved_to_done_during_its_own_launch_that_fails_has_its_worktree_removed(
    client: TestClient,  # noqa: F811
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    meanwhile = Meanwhile(lambda: move(client, task["id"], "done"))
    session_host.during_launch = meanwhile
    session_host.launch_failure = "claude exited"

    assert start(client, task["id"]).status_code == 409

    assert meanwhile.response().status_code == 200
    assert shown_worktree(client, task["id"]) == (None, False)
    assert not worktree.exists()
