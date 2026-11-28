"""A Task in Done has its Worktree removed if nothing would be lost and no Session is live."""

import shutil
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from httpx2 import Response
from test_parallel_sessions import switched_on, updated
from test_resume import resumed
from test_start import started
from test_tasks import board, make_task
from test_worktree_removal import remove, removed, with_worktree
from test_worktree_sessions import directory


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def shown_worktree(client: TestClient, task_id: int) -> tuple[str | None, bool]:
    """The Worktree directory the Task API shows, and its unfinished-work mark."""
    task = client.get(f"/api/tasks/{task_id}").json()
    return task["worktree_path"], task["worktree_unfinished"]


def kept_unfinished(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> tuple[dict, Path]:
    """A Done Task whose Worktree was kept for the unfinished work in it."""
    task, worktree = with_worktree(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")
    moved(client, task["id"], "done")
    return task, worktree


def fill_now(client: TestClient, project_id: int) -> None:
    """Put two Tasks in Now, which fills it."""
    for title in ("now one", "now two"):
        make_task(client, project_id, title, column="now")


def move_with_swap_to_done(client: TestClient, task_id: int, out: int) -> Response:
    body = {"column": "now", "position": 0, "swap_out_task_id": out, "swap_destination": "done"}
    return client.post(f"/api/tasks/{task_id}/move", json=body)


def create_with_swap_to_done(client: TestClient, project_id: int, out: int) -> Response:
    body = {"title": "new", "column": "now", "swap_out_task_id": out, "swap_destination": "done"}
    return client.post(f"/api/projects/{project_id}/tasks", json=body)


def move_to_done_stopping(client: TestClient, task_id: int) -> Response:
    body = {"column": "done", "position": 0, "stop_session": True}
    return client.post(f"/api/tasks/{task_id}/move", json=body)


def test_a_move_to_done_removes_a_worktree_without_unfinished_work_and_keeps_its_branch(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = with_worktree(client, session_host, project)
    branches = git.branches_of(repository)

    shown = moved(client, task["id"], "done")

    assert shown["column"] == "done"
    assert (shown["worktree_path"], shown["worktree_unfinished"]) == (None, False)
    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


def test_a_move_to_done_keeps_and_marks_a_worktree_with_unfinished_work(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")

    shown = moved(client, task["id"], "done")

    assert shown["column"] == "done"
    assert (shown["worktree_path"], shown["worktree_unfinished"]) == (str(worktree), True)
    assert shown_worktree(client, task["id"]) == (str(worktree), True)
    [listed] = board(client, project["id"])["done"]
    assert listed["worktree_unfinished"] is True
    assert (worktree / "notes.txt").is_file()
    assert git.removed == []


def test_a_worktree_whose_state_cannot_be_checked_is_kept_and_marked(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    git.unchecked_failure = "git did not finish within 10.0 s."

    moved(client, task["id"], "done")

    assert shown_worktree(client, task["id"]) == (str(worktree), True)
    assert worktree.is_dir()


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_the_mark_shows_only_while_the_task_is_done(
    client: TestClient, session_host: FakeSessionHost, project: dict, column: str
) -> None:
    task, worktree = kept_unfinished(client, session_host, project)

    shown = moved(client, task["id"], column)

    assert (shown["worktree_path"], shown["worktree_unfinished"]) == (str(worktree), False)
    [listed] = board(client, project["id"])[column]
    assert listed["worktree_unfinished"] is False


def test_a_task_that_enters_done_again_with_a_live_session_is_not_marked_from_before(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = kept_unfinished(client, session_host, project)
    moved(client, task["id"], "next")
    resumed(client, task["id"])
    (worktree / "notes.txt").unlink()

    moved(client, task["id"], "done")

    assert shown_worktree(client, task["id"]) == (str(worktree), False)


def test_a_kept_worktree_is_not_looked_at_again_when_the_task_moves_within_done(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = kept_unfinished(client, session_host, project)
    (worktree / "notes.txt").unlink()

    moved(client, task["id"], "done", 0)
    board(client, project["id"])

    assert shown_worktree(client, task["id"]) == (str(worktree), True)
    assert git.removed == []


def test_remove_worktree_clears_the_mark(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = kept_unfinished(client, session_host, project)

    shown = removed(client, task["id"], discard_unfinished=True)

    assert (shown["worktree_path"], shown["worktree_unfinished"]) == (None, False)
    assert not worktree.exists()


def test_a_refused_remove_worktree_leaves_the_mark(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = kept_unfinished(client, session_host, project)

    assert remove(client, task["id"]).status_code == 409

    assert shown_worktree(client, task["id"]) == (str(worktree), True)


@pytest.mark.parametrize("registered", [True, False], ids=["registered", "unknown to git"])
def test_a_worktree_deleted_by_hand_is_removed_and_not_marked(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    registered: bool,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    shutil.rmtree(worktree)
    if not registered:
        del git.worktrees[worktree]

    moved(client, task["id"], "done")

    assert shown_worktree(client, task["id"]) == (None, False)
    assert git.worktrees_of(Path(project["working_dir"])) == []


@pytest.mark.parametrize("refused", ["locked", "permissions", "locked, deleted by hand"])
def test_a_removal_git_refuses_keeps_the_worktree_and_the_move_succeeds(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    refused: str,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    if refused == "permissions":
        git.remove_failure = "error: failed to delete 'x': Permission denied"
    else:
        git.lock(Path(project["working_dir"]), worktree)
    if refused == "locked, deleted by hand":
        shutil.rmtree(worktree)

    assert moved(client, task["id"], "done")["column"] == "done"

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


def test_a_task_with_a_live_session_keeps_its_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])
    worktree = directory(session_host)

    moved(client, task["id"], "done")

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert live_ids(session_host) == [task["id"]]
    assert worktree.is_dir()
    assert git.removed == []


def test_a_task_keeps_its_worktree_while_the_sessions_cannot_be_queried(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    session_host.listing_failure = "tmux is gone"

    assert moved(client, task["id"], "done")["column"] == "done"

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


def test_a_move_to_done_that_stops_the_session_removes_the_worktree_once_it_has_ended(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])
    worktree = directory(session_host)
    live_at_removal: list[list[int]] = []
    git.during_remove = lambda: live_at_removal.append(live_ids(session_host))

    response = move_to_done_stopping(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["worktree_path"] is None
    assert live_at_removal == [[]]
    assert not worktree.exists()


@pytest.mark.parametrize("stopping", [False, True], ids=["refused", "rolled back"])
def test_a_move_to_done_that_does_not_go_through_removes_nothing(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    stopping: bool,
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])
    worktree = directory(session_host)
    session_host.stop_failure = "no such session"
    # Without `stop_session`, the move is refused for its position.
    body = {"column": "done", "position": 0 if stopping else -1, "stop_session": stopping}

    response = client.post(f"/api/tasks/{task['id']}/move", json=body)

    assert response.status_code >= 400
    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert worktree.is_dir()
    assert git.removed == []


def test_a_swap_that_sends_a_task_to_done_removes_its_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    make_task(client, project["id"], "also now", column="now")
    into = make_task(client, project["id"], "in")

    response = move_with_swap_to_done(client, into["id"], out["id"])

    assert response.status_code == 200, response.text
    assert shown_worktree(client, out["id"]) == (None, False)
    assert not worktree.exists()


def test_creating_a_task_with_a_swap_to_done_removes_the_swapped_tasks_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    make_task(client, project["id"], "also now", column="now")

    response = create_with_swap_to_done(client, project["id"], out["id"])

    assert response.status_code == 201, response.text
    assert response.json()["title"] == "new"
    assert shown_worktree(client, out["id"]) == (None, False)
    assert not worktree.exists()


@pytest.mark.parametrize("by", ["moving", "creating"])
def test_a_swap_that_was_not_needed_leaves_a_kept_worktree_alone(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict, by: str
) -> None:
    done, worktree = kept_unfinished(client, session_host, project)
    (worktree / "notes.txt").unlink()

    # There is room in Now, so the Swap is moot.
    if by == "moving":
        into = make_task(client, project["id"], "in")
        response = move_with_swap_to_done(client, into["id"], done["id"])
    else:
        response = create_with_swap_to_done(client, project["id"], done["id"])

    assert response.status_code < 300, response.text
    assert shown_worktree(client, done["id"]) == (str(worktree), True)
    assert git.removed == []


def test_a_refused_swap_to_done_removes_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    moved(client, out["id"], "next")
    fill_now(client, project["id"])  # a Swap is needed, and only a Task in Now can leave it
    into = make_task(client, project["id"], "in")

    response = move_with_swap_to_done(client, into["id"], out["id"])

    assert response.status_code == 422, response.text
    assert worktree.is_dir()
    assert git.removed == []


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_a_move_elsewhere_removes_nothing(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    column: str,
) -> None:
    task, worktree = with_worktree(client, session_host, project)

    moved(client, task["id"], column)

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


def test_with_the_switch_off_a_done_tasks_worktree_is_removed_too(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    updated(client, project["id"], parallel_sessions=False)

    moved(client, task["id"], "done")

    assert shown_worktree(client, task["id"]) == (None, False)
    assert not worktree.exists()
