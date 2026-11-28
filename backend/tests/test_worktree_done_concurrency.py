"""A Done Task's Worktree is removed only once no Session is being opened in its Project, which
no request waits for, and not if the Task has left Done meanwhile.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, move, moved, open_and_sync
from httpx2 import Response
from test_projects import make_project
from test_resume import resume
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_sync import REPO
from test_tasks import board, make_task, titles
from test_worktree_done_session_ends import done_with_session
from worktree_helpers import (
    finish_removals,
    removals_in_background,
    run_once,
    shown_worktree,
    updated,
    with_worktree,
)

from cdeck.board import claude_sessions
from cdeck.board.turns import project_turn, turn_to_open

pytestmark = [pytest.mark.parallel_sessions, pytest.mark.file_database]


def test_a_move_to_done_during_an_opening_answers_at_once_and_removes_once_it_is_through(
    client: TestClient,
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
    finish_removals()

    assert meanwhile.got_through is True  # it did not wait for the opening
    response = meanwhile.response()
    assert response.status_code == 200, response.text
    assert response.json()["worktree_path"] == str(worktree)
    assert shown_worktree(client, task["id"]) == (None, False)
    assert not worktree.exists()


def test_a_task_moved_out_of_done_while_its_removal_waits_keeps_its_worktree(
    client: TestClient,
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
    finish_removals()

    assert meanwhile.response().status_code == 200
    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert worktree.is_dir()
    assert git.removed == []


def test_a_task_moved_to_done_during_its_own_launch_that_fails_has_its_worktree_removed(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    meanwhile = Meanwhile(lambda: move(client, task["id"], "done"))
    session_host.during_launch = meanwhile
    session_host.launch_failure = "claude exited"

    assert start(client, task["id"]).status_code == 409
    assert meanwhile.response().status_code == 200
    finish_removals()

    assert shown_worktree(client, task["id"]) == (None, False)
    assert not worktree.exists()


class Published:
    """Counts what open pages are told, in place of the app's news of changes."""

    def __init__(self, client: TestClient) -> None:
        self.count = 0
        client.app.state.changes.publish = self

    def __call__(self) -> None:
        self.count += 1


def assert_answers_at_once_and_removes_later(
    client: TestClient,
    project_id: int,
    task_id: int,
    worktree: Path,
    request: Callable[[], Response],
    unfinished: bool = False,
) -> Response:
    """With the Project's turn taken, the request answers without waiting; once the turn is
    given up, the Worktree is removed, or marked if `unfinished`, and a change is published.
    """
    if unfinished:
        (worktree / "notes.txt").write_text("not yet committed")
    published = Published(client)
    with project_turn(project_id, wait=False):
        meanwhile = Meanwhile(request)
        meanwhile()
        answered_at_once = meanwhile.got_through
        if answered_at_once:
            assert shown_worktree(client, task_id) == (str(worktree), False)
            assert worktree.is_dir()
        told = published.count
    response = meanwhile.response()
    finish_removals()

    assert answered_at_once is True
    assert published.count == told + 1
    expected = (str(worktree), True) if unfinished else (None, False)
    assert shown_worktree(client, task_id) == expected
    assert worktree.is_dir() is unfinished
    return response


@pytest.mark.parametrize("unfinished", [False, True], ids=["removed", "marked"])
def test_a_move_to_done_does_not_wait_for_a_taken_turn(
    client: TestClient, session_host: FakeSessionHost, project: dict, unfinished: bool
) -> None:
    task, worktree = with_worktree(client, session_host, project)

    response = assert_answers_at_once_and_removes_later(
        client,
        project["id"],
        task["id"],
        worktree,
        lambda: move(client, task["id"], "done"),
        unfinished,
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("by", ["move", "creating a Task"])
def test_a_swap_into_done_does_not_wait_for_a_taken_turn(
    client: TestClient, session_host: FakeSessionHost, project: dict, by: str
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    make_task(client, project["id"], "also now", column="now")
    swap = {"swap_out_task_id": out["id"], "swap_destination": "done"}
    if by == "move":
        into = make_task(client, project["id"], "in")

        def request() -> Response:
            body = {"column": "now", "position": 0, **swap}
            return client.post(f"/api/tasks/{into['id']}/move", json=body)

    else:

        def request() -> Response:
            body = {"title": "in", "column": "now", **swap}
            return client.post(f"/api/projects/{project['id']}/tasks", json=body)

    response = assert_answers_at_once_and_removes_later(
        client, project["id"], out["id"], worktree, request
    )

    assert response.status_code == (200 if by == "move" else 201), response.text
    assert sorted(titles(board(client, project["id"])["now"])) == ["also now", "in"]


def test_stopping_the_session_of_a_done_task_does_not_wait_for_a_taken_turn(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)

    response = assert_answers_at_once_and_removes_later(
        client,
        project["id"],
        task["id"],
        worktree,
        lambda: client.post(f"/api/tasks/{task['id']}/stop"),
    )

    assert response.status_code == 200, response.text
    assert live_ids(session_host) == []


@pytest.mark.parametrize("open_", [start, resume], ids=["Start", "Resume"])
def test_an_opening_that_swaps_a_task_into_done_does_not_wait_for_its_turn(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    open_: Callable[..., Response],
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    repository = tmp_path / "second"
    git.make_repository(repository)
    second = make_project(client, repository, "beta")
    into = make_task(client, second["id"], "in")
    run_once(client, session_host, into["id"])  # so that it can be Resumed
    moved(client, into["id"], "next")
    make_task(client, project["id"], "also now", column="now")

    response = assert_answers_at_once_and_removes_later(
        client,
        project["id"],
        out["id"],
        worktree,
        lambda: open_(client, into["id"], swap_out_task_id=out["id"], swap_destination="done"),
    )

    assert response.status_code == 200, response.text
    assert live_ids(session_host) == [into["id"]]


class KeptTurn:
    """The Project's turn, which another gets the moment the holder is through with it."""

    def __init__(self, project_id: int) -> None:
        self.lock = turn_to_open(project_id)

    def __enter__(self) -> None:
        assert self.lock.acquire(timeout=10)

    def __exit__(self, *_: object) -> None:
        pass  # whoever got it holds it until the test gives it up


@pytest.mark.parametrize("launches", [True, False], ids=["launched", "launch failed"])
@pytest.mark.parametrize("open_", [start, resume], ids=["Start", "Resume"])
def test_an_opening_that_stops_a_done_tasks_session_does_not_wait_for_a_taken_turn(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    monkeypatch: pytest.MonkeyPatch,
    open_: Callable[..., Response],
    launches: bool,
) -> None:
    other = make_task(client, project["id"], "other")
    run_once(client, session_host, other["id"])  # so that it can be Resumed
    done, worktree = done_with_session(client, session_host, project, "done")
    updated(client, project["id"], parallel_sessions=False)
    if not launches:
        session_host.launch_failure = "claude exited"
    kept = KeptTurn(project["id"])
    monkeypatch.setattr(claude_sessions, "turn_to_open", lambda _: kept)
    published = Published(client)
    meanwhile = Meanwhile(lambda: open_(client, other["id"], stop_other_session=True))

    meanwhile()
    answered_at_once = meanwhile.got_through
    told = published.count
    still_there = worktree.is_dir()
    kept.lock.release()
    response = meanwhile.response()
    finish_removals()

    assert answered_at_once is True
    assert still_there
    assert response.status_code == (200 if launches else 409), response.text
    assert published.count == told + 1
    assert shown_worktree(client, done["id"]) == (None, False)
    assert not worktree.exists()


@pytest.mark.parametrize("unfinished", [False, True], ids=["removed", "marked"])
def test_a_sync_does_not_wait_for_a_taken_turn(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    unfinished: bool,
) -> None:
    updated(client, project["id"], github_repo=REPO)
    [task] = open_and_sync(client, github, project, 1)
    worktree = run_once(client, session_host, task["id"])
    github.close_issue(REPO, 1, "completed")

    response = assert_answers_at_once_and_removes_later(
        client,
        project["id"],
        task["id"],
        worktree,
        lambda: client.post(f"/api/projects/{project['id']}/sync"),
        unfinished,
    )

    assert response.json()["last_error"] is None


def test_a_done_task_without_a_worktree_needs_no_turn_and_no_thread(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])

    with project_turn(project["id"], wait=False):
        meanwhile = Meanwhile(lambda: move(client, task["id"], "done"))
        meanwhile()
        threads = removals_in_background()

    assert meanwhile.response().status_code == 200
    assert meanwhile.got_through is True
    assert threads == []


@pytest.mark.parametrize("unfinished", [False, True], ids=["clean", "unfinished work"])
@pytest.mark.parametrize("turn", ["free", "taken"])
def test_a_task_moved_out_of_done_during_the_check_for_unfinished_work_keeps_its_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    turn: str,
    unfinished: bool,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    if unfinished:
        (worktree / "notes.txt").write_text("not yet committed")
    out = Meanwhile(lambda: move(client, task["id"], "next"))
    git.during_check = out

    if turn == "free":
        assert move(client, task["id"], "done").status_code == 200
    else:
        with project_turn(project["id"], wait=False):
            assert move(client, task["id"], "done").status_code == 200
    finish_removals()

    assert out.got_through is True  # no write lock is held while git is asked
    assert out.response().status_code == 200
    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert worktree.is_dir()
    assert git.removed == []
