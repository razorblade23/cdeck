"""Starts and Resumes refused or failing where a Worktree is involved: nothing else changes, what
the attempt made is removed, and the main checkout is never used instead.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from httpx2 import Response
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session
from task_ids import forget_the_task_sequence
from test_projects import make_project
from test_resume import resume, resumed
from test_start import start, started
from test_tasks import board, make_task
from worktree_helpers import break_it, directory, run_once, updated

from cdeck.board.sessions import start_session

pytestmark = pytest.mark.parallel_sessions


def get_task(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def assert_refused(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    task: dict,
    reason: str,
    request: Callable[..., Response] = start,
    **options,
) -> str:
    """Open a Session, which must be refused for this reason with nothing launched, stopped or
    changed. Returns the message.
    """
    before = (board(client, project["id"]), get_task(client, task["id"]))
    running, launches = live_ids(session_host), list(session_host.launches)

    response = request(client, task["id"], **options)

    assert (response.status_code, response.json()["reason"]) == (409, reason), response.text
    assert live_ids(session_host) == running
    assert session_host.launches == launches
    assert (board(client, project["id"]), get_task(client, task["id"])) == before
    return response.json()["message"]


@pytest.mark.parametrize("busy", [False, True], ids=["free Project", "another Session live"])
def test_a_start_whose_worktree_cannot_be_made_is_refused_with_the_reason(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    busy: bool,
) -> None:
    if busy:
        started(client, make_task(client, project["id"], "other")["id"])
    wanted = make_task(client, project["id"], "wanted")
    git.add_failure = "fatal: the disk is full"

    message = assert_refused(client, session_host, project, wanted, "worktree_failed")

    assert "the disk is full" in message


def test_a_worktree_without_the_projects_subfolder_is_refused_and_removed(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    subfolder = Path(project["working_dir"]) / "not-committed"
    subfolder.mkdir()
    updated(client, project["id"], parallel_sessions=False, working_dir=str(subfolder))
    holder = make_task(client, project["id"], "holder")
    started(client, holder["id"])
    updated(client, project["id"], parallel_sessions=True)
    wanted = make_task(client, project["id"], "wanted")

    message = assert_refused(
        client,
        session_host,
        project,
        wanted,
        "worktree_unusable",
        stop_session_task_ids=[holder["id"]],
    )

    assert "not-committed" in message
    assert git.worktrees == {}
    assert git.branches == {}


def put_a_file_there(worktree: Path) -> None:
    shutil.rmtree(worktree)
    worktree.write_text("not a directory")


@pytest.mark.parametrize("damage", [break_it, put_a_file_there], ids=["broken", "a file"])
@pytest.mark.parametrize("switch", [True, False], ids=["switched on", "switched off"])
@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_a_task_whose_worktree_cannot_be_used_is_refused_and_never_runs_elsewhere(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    damage: Callable[[Path], None],
    switch: bool,
    request_: Callable[..., Response],
) -> None:
    task = make_task(client, project["id"], "damaged")
    worktree = run_once(client, session_host, task["id"])
    other = make_task(client, project["id"], "holder")
    started(client, other["id"])
    updated(client, project["id"], parallel_sessions=switch)
    damage(worktree)
    left = sorted(worktree.rglob("*"))

    message = assert_refused(
        client,
        session_host,
        project,
        task,
        "worktree_unusable",
        request_,
        stop_session_task_ids=[other["id"]],
    )

    assert str(worktree) in message
    assert len(git.added) == 2  # none was made in its place
    assert sorted(worktree.rglob("*")) == left


def test_a_failed_launch_removes_the_worktree_and_branch_it_made(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "t")
    session_host.launch_failure = "Claude Code exited right after starting."

    assert_refused(client, session_host, project, task, "launch_failed")

    [made] = git.added
    assert not Path(made.path).exists()
    assert git.worktrees == {}
    assert git.branches == {}
    session_host.launch_failure = None
    started(client, task["id"])
    assert git.branch_of(directory(session_host)) == made.branch  # the name is free again


def test_a_failed_launch_leaves_an_existing_worktree_and_branch(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "t")
    worktree = run_once(client, session_host, task["id"])
    (worktree / "uncommitted.txt").write_text("half done")
    branch = git.branch_of(worktree)
    session_host.launch_failure = "Claude Code exited right after starting."

    assert_refused(client, session_host, project, task, "launch_failed", resume)

    assert git.branch_of(worktree) == branch
    assert (worktree / "uncommitted.txt").read_text() == "half done"
    session_host.launch_failure = None
    resumed(client, task["id"])
    assert directory(session_host) == worktree


def in_done(client: TestClient, project: dict, wanted: dict) -> None:
    moved(client, wanted["id"], "done")


def full_now(client: TestClient, project: dict, wanted: dict) -> None:
    for title in ("one", "two"):
        make_task(client, project["id"], title, column="now")


def has_session(client: TestClient, project: dict, wanted: dict) -> None:
    client.app.state.session_host.open(wanted["id"])


@pytest.mark.parametrize(
    ("prepare", "reason", "request_"),
    [
        (in_done, "task_done", start),
        (full_now, "wip_limit_reached", start),
        (has_session, "task_has_session", start),
        (lambda *_: None, "nothing_to_resume", resume),
    ],
    ids=["Task in Done", "WIP limit", "Task has a Session", "nothing to Resume"],
)
def test_a_request_refused_for_another_reason_makes_no_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    prepare: Callable[[TestClient, dict, dict], None],
    reason: str,
    request_: Callable[..., Response],
) -> None:
    wanted = make_task(client, project["id"], "wanted")
    prepare(client, project, wanted)

    assert_refused(client, session_host, project, wanted, reason, request_)

    assert git.added == []


def test_a_task_deleted_during_the_launch_leaves_no_new_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    session_host.after_launch = lambda: client.delete(
        f"/api/tasks/{task['id']}", params={"stop_session": True}
    )

    response = start(client, task["id"])

    assert response.status_code == 404, response.text
    assert live_ids(session_host) == []
    assert git.worktrees == {}
    assert git.branches == {}


def test_a_failed_opening_leaves_the_session_of_a_new_task_that_has_the_tasks_id(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
) -> None:
    elsewhere = make_project(client, tmp_path, "other")["id"]
    task = make_task(client, project["id"])

    def pass_the_id_on() -> None:
        client.delete(f"/api/tasks/{task['id']}", params={"stop_session": True}).raise_for_status()
        forget_the_task_sequence(client)
        assert make_task(client, elsewhere, "new")["id"] == task["id"]
        started(client, task["id"])

    session_host.after_launch = pass_the_id_on

    response = start(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")
    assert live_ids(session_host) == [task["id"]]  # the new Task's
    assert git.worktrees == {}


def test_a_failed_opening_of_a_deleted_task_whose_id_is_unused_stops_its_session(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])

    def delete_and_stay_live() -> None:
        client.delete(f"/api/tasks/{task['id']}", params={"stop_session": True}).raise_for_status()
        session_host.open(task["id"])  # as one the deletion did not end

    session_host.after_launch = delete_and_stay_live

    assert start(client, task["id"]).status_code == 404

    assert live_ids(session_host) == []
    assert git.worktrees == {}


def test_a_failed_opening_of_a_task_that_still_exists_stops_its_session(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])

    def archive_and_stay_live() -> None:
        session_host.end(task["id"])  # archiving is refused while it is live
        client.post(f"/api/projects/{project['id']}/archive").raise_for_status()
        session_host.open(task["id"])

    session_host.after_launch = archive_and_stay_live

    response = start(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")
    assert live_ids(session_host) == []
    assert git.worktrees == {}


def stop_taking_the_write_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the board's Session rules get the database's write lock no more."""

    def locked(_: Session) -> None:
        raise OperationalError("UPDATE project", {}, Exception("database is locked"))

    monkeypatch.setattr("cdeck.board.sessions.lock_out_other_changes", locked)


@pytest.mark.parametrize("id_passed_on", [False, True], ids=["same Task", "id passed on"])
def test_a_failed_opening_that_cannot_lock_the_database_stops_only_its_own_session(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    id_passed_on: bool,
) -> None:
    elsewhere = make_project(client, tmp_path, "other")["id"]
    task = make_task(client, project["id"])

    def after_launch() -> None:
        if id_passed_on:
            client.delete(
                f"/api/tasks/{task['id']}", params={"stop_session": True}
            ).raise_for_status()
            forget_the_task_sequence(client)
            assert make_task(client, elsewhere, "new")["id"] == task["id"]
            started(client, task["id"])
        stop_taking_the_write_lock(monkeypatch)

    session_host.after_launch = after_launch

    with pytest.raises(OperationalError):
        start(client, task["id"])

    assert live_ids(session_host) == ([task["id"]] if id_passed_on else [])
    assert git.worktrees == {}
    assert git.branches == {}


def test_a_failed_opening_that_cannot_read_the_task_leaves_the_session_and_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = make_task(client, project["id"])

    def unreadable(_: object) -> None:
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    def after_launch() -> None:
        stop_taking_the_write_lock(monkeypatch)
        event.listen(Session, "do_orm_execute", unreadable)

    session_host.after_launch = after_launch

    try:
        with pytest.raises(OperationalError):
            start(client, task["id"])
    finally:
        event.remove(Session, "do_orm_execute", unreadable)

    [made] = git.added
    assert live_ids(session_host) == [task["id"]]
    assert Path(made.path).is_dir()


class Interrupted(BaseException):
    """What is no `Exception`, as an interrupt is not."""


def start_interrupted(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    task_id: int,
    also: Callable[[], object] = lambda: None,
) -> None:
    """Start, with the launch succeeding and what it is to change interrupted as it is saved,
    after `also` has been done. Asked of the board itself, as an interrupt would end the test
    client along with the request.
    """

    def interrupt(_: Session) -> None:
        event.remove(Session, "before_commit", interrupt)
        raise Interrupted

    def after_launch() -> None:
        also()
        event.listen(Session, "before_commit", interrupt)

    session_host.after_launch = after_launch
    with Session(client.app.state.engine) as db, pytest.raises(Interrupted):
        start_session(
            db,
            github,
            session_host,
            client.app.state.agents,
            git,
            client.app.state.changes.publish,
            task_id,
            wip_limit=2,
        )


def test_an_interrupt_after_the_launch_stops_the_session_before_removing_the_worktree(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task = make_task(client, project["id"])
    live_at_discard: list[list[int]] = []
    git.during_discard = lambda: live_at_discard.append(live_ids(session_host))

    start_interrupted(client, github, git, session_host, task["id"])

    assert live_at_discard == [[]]
    assert git.worktrees == {}
    assert git.branches == {}


@pytest.mark.parametrize("interrupted", [False, True], ids=["Task deleted", "interrupt"])
def test_a_worktree_whose_session_cannot_be_stopped_is_left_and_the_log_names_it(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    caplog: pytest.LogCaptureFixture,
    interrupted: bool,
) -> None:
    task = make_task(client, project["id"])

    def fail_stops() -> None:
        session_host.stop_failure = "tmux did not answer."

    def delete_then_fail_stops() -> None:
        client.delete(f"/api/tasks/{task['id']}", params={"stop_session": True})
        # The deletion ended the Session; have one be live again, which can't be stopped.
        session_host.open(task["id"])
        fail_stops()

    if interrupted:
        start_interrupted(client, github, git, session_host, task["id"], fail_stops)
    else:
        session_host.after_launch = delete_then_fail_stops
        assert start(client, task["id"]).status_code == 404

    [made] = git.added
    assert live_ids(session_host) == [task["id"]]
    assert Path(made.path).is_dir()
    assert made.branch in git.branches_of(Path(project["working_dir"]))
    [warning] = [r for r in caplog.records if made.path in r.getMessage()]
    assert warning.levelname == "WARNING"
    assert made.branch in warning.getMessage()


def break_the_launch(
    session_host: FakeSessionHost,
    when: str,
    error: type[BaseException],
    also: Callable[[], object] = lambda: None,
) -> None:
    """Have the next launch let this escape once its Session is live, after `also` has been done.
    `when` is the Session host's hook to do it from.
    """

    def escape() -> None:
        also()
        raise error

    setattr(session_host, when, escape)


@pytest.mark.parametrize("error", [Interrupted, RuntimeError])
@pytest.mark.parametrize("when", ["during_open", "during_launch"])
def test_a_launch_broken_off_stops_the_tasks_session_before_removing_the_worktree(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    when: str,
    error: type[BaseException],
) -> None:
    bystander = make_task(client, make_project(client, tmp_path, "other")["id"], "bystander")
    session_host.open(bystander["id"])
    task = make_task(client, project["id"])
    before = (board(client, project["id"]), get_task(client, task["id"]))
    live_at_discard: list[list[int]] = []
    git.during_discard = lambda: live_at_discard.append(live_ids(session_host))
    break_the_launch(session_host, when, error)

    with Session(client.app.state.engine) as db, pytest.raises(error):
        start_session(
            db,
            github,
            session_host,
            client.app.state.agents,
            git,
            client.app.state.changes.publish,
            task["id"],
            wip_limit=2,
        )

    assert live_at_discard == [[bystander["id"]]]
    assert live_ids(session_host) == [bystander["id"]]
    assert git.worktrees == {}
    assert git.branches == {}
    assert (board(client, project["id"]), get_task(client, task["id"])) == before


@pytest.mark.parametrize("when", ["during_open", "during_launch"])
def test_a_launch_broken_off_whose_session_cannot_be_stopped_leaves_the_worktree_and_logs_it(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    caplog: pytest.LogCaptureFixture,
    when: str,
) -> None:
    task = make_task(client, project["id"])

    def fail_stops() -> None:
        session_host.stop_failure = "tmux did not answer."

    break_the_launch(session_host, when, Interrupted, fail_stops)

    with Session(client.app.state.engine) as db, pytest.raises(Interrupted):
        start_session(
            db,
            github,
            session_host,
            client.app.state.agents,
            git,
            client.app.state.changes.publish,
            task["id"],
            wip_limit=2,
        )

    [made] = git.added
    assert live_ids(session_host) == [task["id"]]
    assert Path(made.path).is_dir()
    assert made.branch in git.branches_of(Path(project["working_dir"]))
    [warning] = [r for r in caplog.records if made.path in r.getMessage()]
    assert warning.levelname == "WARNING"
    assert made.branch in warning.getMessage()


def test_a_launch_broken_off_leaves_the_session_of_a_new_task_that_has_the_tasks_id(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
) -> None:
    elsewhere = make_project(client, tmp_path, "other")["id"]
    task = make_task(client, project["id"])

    def pass_the_id_on() -> None:
        client.delete(f"/api/tasks/{task['id']}", params={"stop_session": True})
        forget_the_task_sequence(client)
        assert make_task(client, elsewhere, "new")["id"] == task["id"]
        started(client, task["id"])

    break_the_launch(session_host, "during_launch", Interrupted, pass_the_id_on)

    with Session(client.app.state.engine) as db, pytest.raises(Interrupted):
        start_session(
            db,
            github,
            session_host,
            client.app.state.agents,
            git,
            client.app.state.changes.publish,
            task["id"],
            wip_limit=2,
        )

    assert live_ids(session_host) == [task["id"]]  # the new Task's
    assert git.worktrees == {}
