"""Sync and Worktrees: Sync never discards work, so a Task it would remove stays while its
Worktree has unfinished work.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from sqlalchemy.exc import IntegrityError
from test_sync import REPO, sync
from test_sync_state import CLOSED_AT, RECLOSED_AT, full_board
from test_sync_timer import wait_until
from test_tasks import board, titles
from worktree_helpers import run_once, switched_on, updated

from cdeck.config import Settings
from cdeck.main import create_app

pytestmark = pytest.mark.parallel_sessions(repo=True)


def with_worktrees(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    *numbers: int,
) -> list[tuple[dict, Path]]:
    """Linked Tasks of these Issues in Later, each with a Worktree and no live Session."""
    made = []
    for task in open_and_sync(client, github, project, *numbers):
        made.append((task, run_once(client, session_host, task["id"])))
        moved(client, task["id"], "later")  # out of Now, which has a WIP limit
    return made


@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_a_removed_task_has_its_worktree_removed_and_its_branch_kept(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    reason: str,
) -> None:
    repository = Path(project["working_dir"])
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    branches = git.branches_of(repository)
    github.close_issue(REPO, 1, reason)

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches
    assert all(column == [] for column in _columns(client, project))


def _columns(client: TestClient, project: dict) -> list[list[dict]]:
    state = board(client, project["id"])
    return [state[column] for column in ("now", "next", "later", "done")]


def assert_kept(client: TestClient, task: dict, worktree: Path) -> None:
    """The Task is still there with its Worktree."""
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(worktree)
    assert worktree.is_dir()


@pytest.mark.parametrize("unchecked", [False, True], ids=["unfinished", "can't be checked"])
def test_a_task_whose_worktree_has_unfinished_work_is_kept_until_a_sync_finds_it_clean(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    unchecked: bool,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    if unchecked:
        git.unchecked_failure = "git did not finish within 10.0 s."
    else:
        (worktree / "notes.txt").write_text("not yet committed")
    github.close_issue(REPO, 1, "not_planned")

    first = sync(client, project["id"])
    second = sync(client, project["id"])

    assert first["last_error"] is second["last_error"] is None
    assert_kept(client, task, worktree)
    assert git.removed == []

    git.unchecked_failure = None
    (worktree / "notes.txt").unlink(missing_ok=True)
    sync(client, project["id"])  # nothing about the Issue has changed

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


def test_a_task_is_kept_if_its_worktree_is_locked_and_the_rest_of_the_sync_goes_on(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(locked, locked_worktree), (dirty, dirty_worktree), (clean, clean_worktree)] = with_worktrees(
        client, github, session_host, project, 1, 2, 3
    )
    git.lock(Path(project["working_dir"]), locked_worktree)
    (dirty_worktree / "notes.txt").write_text("not yet committed")
    for number in (1, 2, 3):
        github.close_issue(REPO, number, "not_planned")
    github.open_issue(REPO, 4, "new")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert_kept(client, locked, locked_worktree)
    assert_kept(client, dirty, dirty_worktree)
    assert client.get(f"/api/tasks/{clean['id']}").status_code == 404
    assert not clean_worktree.exists()
    assert titles(board(client, project["id"])["later"]) == ["issue 1", "issue 2", "new"]


def test_a_task_is_kept_if_git_may_not_remove_its_worktree(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    git.remove_failure = "error: failed to delete 'x': Permission denied"
    github.close_issue(REPO, 1, "not_planned")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert_kept(client, task, worktree)

    git.remove_failure = None
    sync(client, project["id"])

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


@pytest.mark.parametrize("unreadable", [False, True], ids=["live", "can't be queried"])
def test_a_task_with_a_session_that_is_live_or_cannot_be_ruled_out_keeps_its_worktree(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    unreadable: bool,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    if unreadable:
        session_host.listing_failure = "tmux failed: permission denied"
    else:
        session_host.open(task["id"])
    github.close_issue(REPO, 1, "not_planned")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert git.removed == []
    session_host.listing_failure = None
    assert_kept(client, task, worktree)


def test_a_sync_that_is_rolled_back_removes_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    github.open_issue(REPO, 2, title=None)  # cannot be stored

    with pytest.raises(IntegrityError):
        client.post(f"/api/projects/{project['id']}/sync")

    assert_kept(client, task, worktree)
    assert git.removed == []


def test_the_timers_sync_removes_a_task_with_its_worktree(
    github: FakeGitHub, session_host: FakeSessionHost, git: FakeGit, tmp_path: Path
) -> None:
    # A database file, so the timer's Syncs and the requests don't share a connection.
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    app = create_app(settings, github=github, session_host=session_host, git=git)
    with TestClient(app) as client:
        project = switched_on(client, git, tmp_path)
        project = updated(client, project["id"], github_repo=REPO)
        [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "not_planned")

    settings = settings.model_copy(
        update={"sync_timer_enabled": True, "sync_interval_seconds": 0.05}
    )
    app = create_app(settings, github=github, session_host=session_host, git=git)
    with TestClient(app) as client:
        wait_until(lambda: client.get(f"/api/tasks/{task['id']}").status_code == 404)

    assert not worktree.exists()


def test_a_task_reclosed_as_not_planned_is_kept_until_its_worktree_is_clean(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    (worktree / "notes.txt").write_text("not yet committed")
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync(client, project["id"])
    moved(client, task["id"], "next")
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, "not_planned", RECLOSED_AT)

    sync(client, project["id"])
    sync(client, project["id"])

    assert_kept(client, task, worktree)
    assert [t["id"] for t in board(client, project["id"])["next"]] == [task["id"]]
    assert git.removed == []

    (worktree / "notes.txt").unlink()
    sync(client, project["id"])  # nothing about the Issue has changed

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


def test_a_task_that_a_reclose_returns_to_done_has_its_worktree_removed(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    (worktree / "notes.txt").write_text("not yet committed")
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync(client, project["id"])
    moved(client, task["id"], "next")
    (worktree / "notes.txt").unlink()
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, "completed", RECLOSED_AT)

    sync(client, project["id"])

    [done] = full_board(client, project["id"])["done"]
    assert (done["id"], done["worktree_path"]) == (task["id"], None)
    assert not worktree.exists()
