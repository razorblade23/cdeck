"""Sync and Worktrees: the Worktree of a Task that Sync moves to Done, whatever the reason its
Issue closed with, follows the rules of any Task in Done, and no work is discarded.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from installed_agents import installed_agents
from test_sync import REPO, sync, unexpected
from test_sync_state import CLOSED_AT, RECLOSED_AT, full_board
from test_sync_timer import wait_until
from test_tasks import board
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
def test_a_task_closed_as_not_planned_has_its_worktree_removed_and_its_branch_kept(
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
    [done] = board(client, project["id"])["done"]
    assert (done["id"], done["worktree_path"]) == (task["id"], None)
    assert [label["name"] for label in done["labels"]] == ["wontfix"]
    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


def assert_kept(client: TestClient, task: dict, worktree: Path) -> None:
    """The Task is still there with its Worktree."""
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(worktree)
    assert worktree.is_dir()


@pytest.mark.parametrize("unchecked", [False, True], ids=["unfinished", "can't be checked"])
def test_a_task_closed_as_not_planned_keeps_a_worktree_with_unfinished_work(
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

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert [t["id"] for t in board(client, project["id"])["done"]] == [task["id"]]
    assert_kept(client, task, worktree)
    assert git.removed == []


def test_a_task_closed_as_not_planned_keeps_its_worktree_while_a_session_is_live(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    session_host.open(task["id"])
    github.close_issue(REPO, 1, "not_planned")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert [t["id"] for t in board(client, project["id"])["done"]] == [task["id"]]
    assert git.removed == []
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

    status = sync(client, project["id"])

    assert status["last_error"] == unexpected("IntegrityError")
    assert_kept(client, task, worktree)
    assert git.removed == []
    assert [t["id"] for t in board(client, project["id"])["later"]] == [task["id"]]


def test_the_timers_sync_moves_a_task_to_done_and_removes_its_worktree(
    github: FakeGitHub, session_host: FakeSessionHost, git: FakeGit, tmp_path: Path
) -> None:
    # A database file, so the timer's Syncs and the requests don't share a connection.
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    app = create_app(
        settings,
        github=github,
        session_host=session_host,
        git=git,
        agents=installed_agents(settings),
    )
    with TestClient(app) as client:
        project = switched_on(client, git, tmp_path)
        project = updated(client, project["id"], github_repo=REPO)
        [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "not_planned")

    settings = settings.model_copy(
        update={"sync_timer_enabled": True, "sync_interval_seconds": 0.05}
    )
    app = create_app(
        settings,
        github=github,
        session_host=session_host,
        git=git,
        agents=installed_agents(settings),
    )
    with TestClient(app) as client:
        wait_until(lambda: client.get(f"/api/tasks/{task['id']}").json()["column"] == "done")
        wait_until(lambda: client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] is None)

    assert not worktree.exists()


def test_a_task_reclosed_as_not_planned_has_its_worktree_removed_once_it_is_clean(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync(client, project["id"])
    moved(client, task["id"], "next")
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, "not_planned", RECLOSED_AT)

    sync(client, project["id"])

    [done] = full_board(client, project["id"])["done"]
    assert (done["id"], done["worktree_path"]) == (task["id"], None)
    assert [label["name"] for label in done["labels"]] == ["wontfix"]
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
