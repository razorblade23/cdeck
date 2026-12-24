"""A Done Task whose Session ends, however it ends, has its Worktree's removal tried once. Sync
moving a Task to Done removes its Worktree like any other move there.
"""

from collections.abc import Iterator
from pathlib import Path
from threading import Event

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from httpx2 import Response
from installed_agents import installed_agents
from test_projects import make_project
from test_start import start, started
from test_sync import REPO, sync
from test_sync_timer import wait_until
from test_tasks import board, make_task
from worktree_helpers import (
    directory,
    run_once,
    shown_worktree,
    switched_on,
    updated,
    with_worktree,
)

from cdeck.config import Settings
from cdeck.main import create_app

WATCH_INTERVAL_SECONDS = 0.01

pytestmark = pytest.mark.parallel_sessions


def second_project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """Another Project with Parallel Sessions on, in a repository of its own."""
    repository = tmp_path / "second"
    git.make_repository(repository)
    project = make_project(client, repository, "beta")
    return updated(client, project["id"], parallel_sessions=True)


def stop(client: TestClient, task_id: int) -> Response:
    return client.post(f"/api/tasks/{task_id}/stop")


def done_with_session(
    client: TestClient, session_host: FakeSessionHost, project: dict, title: str = "task"
) -> tuple[dict, Path]:
    """A Done Task with a Worktree and a live Session in it."""
    task = make_task(client, project["id"], title)
    started(client, task["id"])
    moved(client, task["id"], "done")
    return task, directory(session_host)


def test_stopping_the_session_of_a_done_task_removes_its_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)

    response = stop(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["worktree_path"] is None
    assert not worktree.exists()


def test_stopping_the_session_of_a_done_task_with_unfinished_work_marks_it(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")

    response = stop(client, task["id"])

    shown = response.json()
    assert (shown["worktree_path"], shown["worktree_unfinished"]) == (str(worktree), True)
    assert worktree.is_dir()


def test_a_move_to_done_that_stops_the_session_of_a_task_already_there_removes_its_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)
    body = {"column": "done", "position": 0, "stop_session": True}

    response = client.post(f"/api/tasks/{task['id']}/move", json=body)

    assert response.json()["worktree_path"] is None
    assert not worktree.exists()


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_stopping_the_session_of_a_task_that_is_not_done_removes_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict, column: str
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])
    worktree = directory(session_host)
    moved(client, task["id"], column)

    assert stop(client, task["id"]).status_code == 200

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


def test_a_stop_that_fails_removes_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)
    session_host.stop_failure = "tmux is stuck"

    assert stop(client, task["id"]).status_code == 502

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


@pytest.mark.parametrize("launches", [True, False], ids=["launched", "launch failed"])
def test_a_done_tasks_session_stopped_to_continue_with_another_removes_its_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict, launches: bool
) -> None:
    done, worktree = done_with_session(client, session_host, project, "done")
    updated(client, project["id"], parallel_sessions=False)
    other = make_task(client, project["id"], "other")
    if not launches:
        session_host.launch_failure = "claude exited"

    response = start(client, other["id"], stop_session_task_ids=[done["id"]])

    assert response.status_code == (200 if launches else 409), response.text
    assert shown_worktree(client, done["id"]) == (None, False)
    assert not worktree.exists()


@pytest.mark.parametrize("same_project", [True, False], ids=["same Project", "another Project"])
def test_a_start_whose_swap_sends_a_task_to_done_removes_its_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    same_project: bool,
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    make_task(client, project["id"], "also now", column="now")
    into_project = project if same_project else second_project(client, git, tmp_path)
    into = make_task(client, into_project["id"], "in")

    response = start(client, into["id"], swap_out_task_id=out["id"], swap_destination="done")

    assert response.status_code == 200, response.text
    assert shown_worktree(client, out["id"]) == (None, False)
    assert not worktree.exists()


@pytest.mark.parametrize("needs_worktree", [False, True], ids=["switch off", "switch on"])
def test_a_start_that_fails_removes_nothing_of_the_task_it_would_have_swapped_to_done(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    needs_worktree: bool,
) -> None:
    out, worktree = with_worktree(client, session_host, project, "out")
    make_task(client, project["id"], "also now", column="now")
    updated(client, project["id"], parallel_sessions=needs_worktree)
    into = make_task(client, project["id"], "in")
    session_host.launch_failure = "claude exited"

    response = start(client, into["id"], swap_out_task_id=out["id"], swap_destination="done")

    assert response.status_code == 409, response.text
    assert shown_worktree(client, out["id"]) == (str(worktree), False)
    assert worktree.is_dir()
    assert git.removed == []


def test_a_sync_that_moves_a_task_to_done_removes_its_worktree(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    updated(client, project["id"], github_repo=REPO)
    first, second = open_and_sync(client, github, project, 1, 2)
    clean = run_once(client, session_host, first["id"])
    unfinished = run_once(client, session_host, second["id"])
    (unfinished / "notes.txt").write_text("not yet committed")
    github.close_issue(REPO, 1, "completed")
    github.close_issue(REPO, 2, "completed")

    assert sync(client, project["id"])["last_error"] is None

    assert shown_worktree(client, first["id"]) == (None, False)
    assert shown_worktree(client, second["id"]) == (str(unfinished), True)
    assert not clean.exists()
    assert unfinished.is_dir()


def test_a_sync_that_moves_a_task_with_a_live_session_to_done_keeps_its_worktree(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    updated(client, project["id"], github_repo=REPO)
    [task] = open_and_sync(client, github, project, 1)
    started(client, task["id"])
    github.close_issue(REPO, 1, "completed")

    sync(client, project["id"])

    assert shown_worktree(client, task["id"]) == (str(directory(session_host)), False)
    assert git.removed == []


def test_a_sync_does_not_look_again_at_a_worktree_kept_before(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    updated(client, project["id"], github_repo=REPO)
    [task] = open_and_sync(client, github, project, 1)
    worktree = run_once(client, session_host, task["id"])
    (worktree / "notes.txt").write_text("not yet committed")
    github.close_issue(REPO, 1, "completed")
    sync(client, project["id"])
    (worktree / "notes.txt").unlink()

    sync(client, project["id"])

    assert shown_worktree(client, task["id"]) == (str(worktree), True)
    assert git.removed == []


def watching_settings(tmp_path: Path, **changes: object) -> Settings:
    """An app that watches the Session host closely, on a database file, as the watch, what it
    starts and the test's requests must not share a connection.
    """
    settings: dict[str, object] = {
        "database_url": f"sqlite:///{tmp_path / 'cdeck.db'}",
        "frontend_dist": tmp_path / "no-dist",
        "session_watch_enabled": True,
        "session_watch_interval_seconds": WATCH_INTERVAL_SECONDS,
    }
    return Settings(**(settings | changes))


@pytest.fixture
def watched(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, git: FakeGit
) -> Iterator[TestClient]:
    settings = watching_settings(tmp_path)
    app = create_app(
        settings,
        github=github,
        session_host=session_host,
        git=git,
        agents=installed_agents(settings),
    )
    with TestClient(app) as client:
        yield client


def looks(session_host: FakeSessionHost, count: int = 3) -> None:
    """Wait for the watch to have looked at the Session host a few times more."""
    for _ in range(count):
        looked = Event()
        session_host.during_listing = looked.set
        assert looked.wait(timeout=10)


def removed_by_watch(client: TestClient, task_id: int) -> None:
    wait_until(lambda: shown_worktree(client, task_id) == (None, False))


def test_the_watch_removes_the_worktree_of_a_done_task_whose_session_ended_by_itself(
    watched: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(watched, git, tmp_path)
    task, worktree = done_with_session(watched, session_host, project)
    looks(session_host)

    session_host.end(task["id"])

    removed_by_watch(watched, task["id"])
    assert not worktree.exists()


def test_the_watch_tries_a_removal_once(
    watched: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(watched, git, tmp_path)
    task, worktree = done_with_session(watched, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")
    looks(session_host)
    session_host.end(task["id"])
    wait_until(lambda: shown_worktree(watched, task["id"]) == (str(worktree), True))

    (worktree / "notes.txt").unlink()
    looks(session_host)

    assert shown_worktree(watched, task["id"]) == (str(worktree), True)
    assert git.removed == []


def test_the_watch_removes_nothing_for_a_task_that_is_not_done(
    watched: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(watched, git, tmp_path)
    open_task = make_task(watched, project["id"], "open")
    started(watched, open_task["id"])
    kept = directory(session_host)
    done, _ = done_with_session(watched, session_host, project, "done")
    looks(session_host)

    session_host.end(open_task["id"])
    session_host.end(done["id"])

    removed_by_watch(watched, done["id"])
    looks(session_host)
    assert shown_worktree(watched, open_task["id"]) == (str(kept), False)
    assert kept not in git.removed


def test_a_session_that_ends_while_the_sessions_cannot_be_queried_is_noticed_once_they_can(
    watched: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(watched, git, tmp_path)
    task, worktree = done_with_session(watched, session_host, project)
    looks(session_host)
    session_host.listing_failure = "tmux is gone"
    looks(session_host)
    assert worktree.is_dir()  # not knowing is no end
    assert git.removed == []
    session_host.end(task["id"])

    session_host.listing_failure = None

    removed_by_watch(watched, task["id"])


def test_a_slow_removal_does_not_hold_the_watch_up(
    watched: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(watched, git, tmp_path)
    slow, _ = done_with_session(watched, session_host, project, "slow")
    # In another Project, as the slow removal holds the turn of its own.
    other_project = second_project(watched, git, tmp_path)
    other, _ = done_with_session(watched, session_host, other_project, "other")
    looks(session_host)
    removing, release = Event(), Event()

    def hold_removal() -> None:
        removing.set()
        release.wait(timeout=10)

    git.during_remove = hold_removal
    session_host.end(slow["id"])
    assert removing.wait(timeout=10)

    session_host.end(other["id"])  # which the watch notices and acts on all the same
    removed_by_watch(watched, other["id"])
    assert shown_worktree(watched, slow["id"])[0] is not None
    release.set()

    removed_by_watch(watched, slow["id"])


def test_a_session_that_ended_while_cdeck_was_down_is_a_missed_attempt(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, git: FakeGit
) -> None:
    def app(**changes: object) -> TestClient:
        settings = watching_settings(tmp_path, **changes)
        return TestClient(
            create_app(
                settings,
                github=github,
                session_host=session_host,
                git=git,
                agents=installed_agents(settings),
            )
        )

    with app() as client:
        project = switched_on(client, git, tmp_path)
        task, worktree = done_with_session(client, session_host, project)
    session_host.end(task["id"])

    with app() as client:
        looks(session_host)
        assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert git.removed == []


def test_with_the_watch_off_a_session_ending_by_itself_removes_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = done_with_session(client, session_host, project)

    session_host.end(task["id"])
    [shown] = board(client, project["id"])["done"]

    assert (shown["has_session"], shown["worktree_path"]) == (False, str(worktree))
    assert git.removed == []
