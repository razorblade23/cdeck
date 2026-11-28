"""What Task responses show of a Task's Worktree."""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from sqlmodel import Session
from test_parallel_sessions import switched_on, updated
from test_start import started
from test_tasks import board, make_task

from cdeck.board.models import Task


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def worktree_shown(task: dict) -> tuple[str | None, str | None]:
    return task["worktree_path"], task["worktree_branch"]


def test_a_task_with_a_worktree_shows_its_directory_and_branch(
    client: TestClient, git: FakeGit, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the login")

    started(client, task["id"])

    [made] = git.added
    shown = client.get(f"/api/tasks/{task['id']}").json()
    assert worktree_shown(shown) == (made.path, f"cdeck/{task['id']}-fix-the-login")


def test_a_task_without_a_worktree_shows_neither(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])

    assert worktree_shown(task) == (None, None)
    assert worktree_shown(client.get(f"/api/tasks/{task['id']}").json()) == (None, None)


def test_the_board_shows_a_worktree_in_now_and_in_the_other_columns_with_the_switch_off_too(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])  # which moves it into Now
    session_host.end(task["id"])
    [made] = git.added
    expected = (made.path, made.branch)
    updated(client, project["id"], parallel_sessions=False)
    (Path(made.path) / "notes.txt").write_text("unfinished work, which Done keeps it for")

    [in_now] = board(client, project["id"])["now"]
    assert worktree_shown(in_now) == expected
    for column in ("next", "later", "done"):
        moved(client, task["id"], column)
        [there] = board(client, project["id"])[column]
        assert worktree_shown(there) == expected


def test_a_project_in_a_subfolder_shows_the_top_of_the_worktree(
    client: TestClient, git: FakeGit, project: dict
) -> None:
    repository = Path(project["working_dir"])
    git.commit_folder(repository, "apps/web")
    updated(client, project["id"], working_dir=str(repository / "apps" / "web"))
    task = make_task(client, project["id"])

    shown = started(client, task["id"])

    [made] = git.added
    assert shown["worktree_path"] == made.path


@pytest.mark.parametrize("column", ["now", "next"])
def test_a_branch_kept_for_a_task_without_a_worktree_is_not_shown(
    client: TestClient, project: dict, column: str
) -> None:
    task = make_task(client, project["id"], column=column)
    # Only removing a Worktree leaves a Task so, and nothing does that over the API yet.
    with Session(client.app.state.engine) as db:
        stored = db.get_one(Task, task["id"])
        stored.worktree_branch = "cdeck/1-removed"
        db.commit()

    [on_board] = board(client, project["id"])[column]
    assert worktree_shown(on_board) == (None, None)
    assert worktree_shown(client.get(f"/api/tasks/{task['id']}").json()) == (None, None)
