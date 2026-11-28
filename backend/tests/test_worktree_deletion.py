"""Deleting or Dismissing a Task removes its Worktree, after confirming if that would discard
unfinished work.
"""

import shutil
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import open_and_sync
from httpx2 import Response
from test_parallel_sessions import switched_on, updated
from test_resume import resumed
from test_start import started
from test_sync import REPO, numbers, sync
from test_tasks import board, make_task
from test_worktree_removal import with_worktree
from test_worktree_sessions import directory, run_once


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


@pytest.fixture
def synced(client: TestClient, project: dict) -> dict:
    """The Project, synced with a repository of GitHub."""
    return updated(client, project["id"], github_repo=REPO)


def came_back(client: TestClient, github: FakeGitHub, project: dict) -> bool:
    """Whether the Task of Issue 7 comes back when the Issue is closed and opened again: only a
    Dismissal keeps an Issue that Sync removed from doing so. Its Worktree must have no
    unfinished work, or Sync keeps the Task.
    """
    github.close_issue(REPO, 7, "not_planned")
    sync(client, project["id"])
    state = board(client, project["id"])
    assert state["now"] == state["next"] == state["later"] == state["done"] == []
    github.reopen_issue(REPO, 7)
    sync(client, project["id"])
    return numbers(board(client, project["id"])["later"]) == [7]


def delete(client: TestClient, task_id: int, **params: bool) -> Response:
    return client.delete(f"/api/tasks/{task_id}", params=params)


def deleted(client: TestClient, task_id: int, **params: bool) -> None:
    """Delete the Task, which must succeed."""
    response = delete(client, task_id, **params)
    assert response.status_code == 204, response.text
    assert client.get(f"/api/tasks/{task_id}").status_code == 404


def test_deleting_a_task_removes_its_worktree_and_keeps_its_branch(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = with_worktree(client, session_host, project)
    branches = git.branches_of(repository)

    deleted(client, task["id"])

    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


def with_session(client: TestClient, host: FakeSessionHost, project: dict) -> tuple[dict, Path]:
    """A Task with a Worktree and a live Session in it."""
    task = make_task(client, project["id"], "task")
    started(client, task["id"])
    return task, directory(host)


def live(host: FakeSessionHost) -> list[int]:
    return [session.task_id for session in host.live_sessions()]


def assert_kept(
    response: Response, reason: str, client: TestClient, task: dict, path: Path
) -> dict:
    """The deletion was refused, and the Task and its Worktree stay."""
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == reason
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(path)
    assert path.is_dir()
    return response.json()


def test_a_live_session_is_stopped_before_the_worktree_is_removed(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_session(client, session_host, project)
    live_at_removal: list[list[int]] = []
    git.during_remove = lambda: live_at_removal.append(live(session_host))

    deleted(client, task["id"], stop_session=True)

    assert live_at_removal == [[]]
    assert not worktree.exists()


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"discard_unfinished": True}, "delete_needs_stop"),
        ({"stop_session": True}, "worktree_unfinished"),
    ],
    ids=["discard does not confirm the stop", "stop does not confirm the discard"],
)
def test_each_confirmation_stands_for_itself_and_a_refusal_leaves_the_session(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    params: dict,
    reason: str,
) -> None:
    task, worktree = with_session(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")

    assert_kept(delete(client, task["id"], **params), reason, client, task, worktree)

    assert live(session_host) == [task["id"]]
    assert (worktree / "notes.txt").is_file()


def test_work_appearing_while_the_session_is_stopped_asks_for_confirmation_again(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_session(client, session_host, project)
    session_host.report_conversation(task["id"], "the-last-one")
    session_host.during_stop = lambda: (worktree / "notes.txt").write_text("saved at the end")

    response = delete(client, task["id"], stop_session=True)

    assert_kept(response, "worktree_unfinished", client, task, worktree)
    assert live(session_host) == []
    assert git.removed == []
    # The Task is left able to Resume the conversation of the Session that was stopped.
    resumed(client, task["id"])
    assert session_host.launches[-1].conversation.id == "the-last-one"
    session_host.end(task["id"])

    deleted(client, task["id"], stop_session=True, discard_unfinished=True)

    assert not worktree.exists()


def test_dismissing_a_linked_task_removes_its_worktree(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    synced: dict,
) -> None:
    [task] = open_and_sync(client, github, synced, 7)
    worktree = run_once(client, session_host, task["id"])

    deleted(client, task["id"])

    assert not worktree.exists()
    sync(client, synced["id"])
    assert board(client, synced["id"])["later"] == []


@pytest.mark.parametrize("params", [{}, {"discard_unfinished": False}], ids=["unsaid", "declined"])
def test_unfinished_work_refuses_the_deletion_until_the_discard_is_confirmed(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    synced: dict,
    params: dict,
) -> None:
    [task] = open_and_sync(client, github, synced, 7)
    worktree = run_once(client, session_host, task["id"])
    (worktree / "notes.txt").write_text("not yet committed")
    before = board(client, synced["id"])

    response = delete(client, task["id"], **params)

    assert response.status_code == 409, response.text
    refusal = response.json()
    assert refusal["reason"] == "worktree_unfinished"
    assert (refusal["task_id"], refusal["worktree"]) == (task["id"], str(worktree))
    assert "untracked files" in refusal["unfinished"]
    assert board(client, synced["id"]) == before
    assert (worktree / "notes.txt").is_file()
    assert git.removed == []
    (worktree / "notes.txt").unlink()
    assert came_back(client, github, synced)


def test_a_confirmed_discard_deletes_the_task_and_its_unfinished_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")

    deleted(client, task["id"], discard_unfinished=True)

    assert not worktree.exists()
    assert git.worktrees_of(Path(project["working_dir"])) == []


@pytest.mark.parametrize("discard", [False, True], ids=["unconfirmed", "confirmed discard"])
def test_a_locked_worktree_fails_the_deletion_and_the_stopped_session_stays_stopped(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    synced: dict,
    discard: bool,
) -> None:
    [task] = open_and_sync(client, github, synced, 7)
    started(client, task["id"])
    worktree = directory(session_host)
    git.locked.add(worktree)
    session_host.report_conversation(task["id"], "the-last-one")

    response = delete(client, task["id"], stop_session=True, discard_unfinished=discard)

    refusal = assert_kept(response, "worktree_not_removed", client, task, worktree)
    assert "locked working tree" in refusal["message"]
    assert live(session_host) == []
    resumed(client, task["id"])
    assert session_host.launches[-1].conversation.id == "the-last-one"
    session_host.end(task["id"])
    git.locked.clear()
    assert came_back(client, github, synced)


def test_a_session_that_cannot_be_stopped_fails_the_deletion_and_removes_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    synced: dict,
) -> None:
    [task] = open_and_sync(client, github, synced, 7)
    started(client, task["id"])
    worktree = directory(session_host)
    session_host.stop_failure = "tmux is stuck"

    response = delete(client, task["id"], stop_session=True)

    assert (response.status_code, response.json()["reason"]) == (502, "stop_failed")
    assert worktree.is_dir()
    assert git.removed == []
    assert live(session_host) == [task["id"]]
    session_host.stop_failure = None
    session_host.end(task["id"])
    assert came_back(client, github, synced)


def test_sessions_that_cannot_be_listed_fail_the_deletion_and_remove_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    session_host.listing_failure = "tmux is stuck"

    response = delete(client, task["id"], discard_unfinished=True)

    assert (response.status_code, response.json()["reason"]) == (502, "sessions_unreadable")
    session_host.listing_failure = None
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(worktree)
    assert git.removed == []


def test_sessions_that_cannot_be_listed_once_the_worktree_is_removed_do_not_fail_the_deletion(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    synced: dict,
) -> None:
    [task] = open_and_sync(client, github, synced, 7)
    worktree = run_once(client, session_host, task["id"])

    def break_the_listing() -> None:
        session_host.listing_failure = "tmux is stuck"

    git.during_remove = break_the_listing

    deleted(client, task["id"])

    session_host.listing_failure = None
    assert not worktree.exists()
    assert came_back(client, github, synced) is False  # it was dismissed


def test_a_worktree_deleted_by_hand_needs_no_confirmation(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    shutil.rmtree(worktree)

    deleted(client, task["id"])

    assert git.worktrees_of(Path(project["working_dir"])) == []
