"""Sync and Worktrees: Sync never discards work, so a Task it would remove stays while its
Worktree has unfinished work.
"""

import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from test_archiving import archive, unarchive
from test_sync import REPO, refuse_to_save_sync_errors, sync, sync_status, unexpected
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

    status = sync(client, project["id"])

    assert status["last_error"] == unexpected("IntegrityError")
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


def test_an_unexpected_error_on_one_removal_stops_no_other_and_is_the_sync_error(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    [(failing, failing_worktree), (second, second_worktree), (third, third_worktree)] = (
        with_worktrees(client, github, session_host, project, 1, 2, 3)
    )
    [(done, done_worktree)] = with_worktrees(client, github, session_host, project, 4)
    before = sync_status(client, project["id"])
    crash = git.remove_crashes[failing_worktree] = OSError("disk on fire")
    for number in (1, 2, 3):
        github.close_issue(REPO, number, "not_planned")
    github.close_issue(REPO, 4, "completed")
    caplog.clear()

    status = sync(client, project["id"])

    assert status["last_error"] == unexpected("OSError")
    assert status["last_synced_at"] > before["last_synced_at"]
    assert sync_status(client, project["id"]) == status
    assert_kept(client, failing, failing_worktree)
    for task, worktree in ((second, second_worktree), (third, third_worktree)):
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
        assert not worktree.exists()
    assert client.get(f"/api/tasks/{done['id']}").json()["worktree_path"] is None
    assert not done_worktree.exists()
    [record] = [r for r in caplog.records if r.name == "cdeck.board.sync"]
    assert record.levelno == logging.ERROR
    assert f"Task {failing['id']} " in record.getMessage()
    assert record.exc_info is not None
    assert record.exc_info[1] is crash
    assert record.exc_info[2] is not None


def test_a_later_sync_tries_a_failed_removal_again_and_clears_the_sync_error(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    git.remove_crashes[worktree] = OSError("disk on fire")
    github.close_issue(REPO, 1, "not_planned")

    first = sync(client, project["id"])
    second = sync(client, project["id"])

    assert first["last_error"] == second["last_error"] == unexpected("OSError")
    assert second["last_synced_at"] > first["last_synced_at"]
    assert_kept(client, task, worktree)

    git.remove_crashes.clear()
    third = sync(client, project["id"])

    assert third["last_error"] is None
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


def test_the_sync_error_names_the_first_of_several_failed_removals_and_each_is_logged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    made = with_worktrees(client, github, session_host, project, 1, 2)
    crashes = [OSError("first"), RuntimeError("second")]
    for number, ((_, worktree), crash) in enumerate(zip(made, crashes, strict=True), start=1):
        git.remove_crashes[worktree] = crash
        github.close_issue(REPO, number, "not_planned")
    caplog.clear()

    status = sync(client, project["id"])

    assert status["last_error"] == unexpected("OSError")
    records = [r for r in caplog.records if r.name == "cdeck.board.sync"]
    assert [r.exc_info and r.exc_info[1] for r in records] == crashes
    for record, (task, worktree) in zip(records, made, strict=True):
        assert f"Task {task['id']} " in record.getMessage()
        assert_kept(client, task, worktree)


def test_done_worktrees_are_removed_even_if_the_sync_error_cannot_be_saved(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    [(failing, failing_worktree), (done, done_worktree)] = with_worktrees(
        client, github, session_host, project, 1, 2
    )
    git.remove_crashes[failing_worktree] = OSError("disk on fire")
    github.close_issue(REPO, 1, "not_planned")
    github.close_issue(REPO, 2, "completed")
    refuse_to_save_sync_errors(client)

    # The test client raises what the server would answer with a 500.
    with pytest.raises(IntegrityError):
        client.post(f"/api/projects/{project['id']}/sync")

    assert sync_status(client, project["id"])["last_error"] is None
    assert_kept(client, failing, failing_worktree)
    assert client.get(f"/api/tasks/{done['id']}").json()["worktree_path"] is None
    assert not done_worktree.exists()


@pytest.mark.parametrize("change", ["archived", "another repo"])
def test_no_sync_error_is_saved_for_a_project_changed_since_the_read_began(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    change: str,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    git.remove_crashes[worktree] = OSError("disk on fire")
    github.close_issue(REPO, 1, "not_planned")
    # A change of repo has the new one synced at once, which is to succeed.
    github.open_issue("octo/elsewhere", 9)
    if change == "archived":
        git.during_remove = lambda: archive(client, project["id"])
    else:
        git.during_remove = lambda: updated(client, project["id"], github_repo="octo/elsewhere")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    if change == "archived":
        assert unarchive(client, project["id"]).status_code == 200
    assert sync_status(client, project["id"])["last_error"] is None
    assert_kept(client, task, worktree)


def fail_reads_once_a_sync_is_applied(client: TestClient) -> Event:
    """From the commit that applies the next successful Sync until the write lock is next taken,
    make every database read fail, as a locked database would. Returns what is set at that commit.
    """
    applied = Event()
    applying = failing = False

    def before_statement(conn, cursor, statement: str, *args) -> None:
        nonlocal applying, failing
        if statement.startswith("UPDATE project SET last_synced_at"):
            applying = True
        elif statement == "UPDATE project SET id = id WHERE 0":  # `lock_out_other_changes`
            failing = False
        elif failing and statement.startswith("SELECT"):
            raise sqlite3.OperationalError("database is locked")

    def on_commit(conn) -> None:
        nonlocal applying, failing
        if applying:
            applying, failing = False, True
            applied.set()

    event.listen(client.app.state.engine, "before_cursor_execute", before_statement)
    event.listen(client.app.state.engine, "commit", on_commit)
    return applied


def test_a_database_that_cannot_be_read_once_a_sync_is_applied_costs_no_worktree_removal(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [(done, done_worktree), (abandoned, abandoned_worktree)] = with_worktrees(
        client, github, session_host, project, 1, 2
    )
    before = sync_status(client, project["id"])
    github.close_issue(REPO, 1, "completed")
    github.close_issue(REPO, 2, "not_planned")
    applied = fail_reads_once_a_sync_is_applied(client)

    status = sync(client, project["id"])

    assert applied.is_set()
    assert status["last_error"] is None
    assert status == sync_status(client, project["id"])
    last_synced_at = datetime.fromisoformat(status["last_synced_at"])
    assert last_synced_at > datetime.fromisoformat(before["last_synced_at"])
    assert last_synced_at.utcoffset() == timedelta(0)
    assert client.get(f"/api/tasks/{done['id']}").json()["worktree_path"] is None
    assert not done_worktree.exists()
    assert client.get(f"/api/tasks/{abandoned['id']}").status_code == 404
    assert not abandoned_worktree.exists()
