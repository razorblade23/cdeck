"""The save of a Take on (ADR-0082) is where "being taken on" ends: what follows it goes on with no
mark on the Task, and a stop of the app leaves nothing of a Take on that had not saved.

Pressed over HTTP and looked at through what a page reads, on apps that share a database in a file.
The Projects are laid out unlike this repository, one with a GitHub repo and one without.
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from sqlite3 import connect
from time import monotonic, sleep

import pytest
from fake_condenser import FakeCondenser
from fake_git import FakeGit
from fake_github import FakeGitHub, Hold
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient
from installed_agents import CLAUDE_CODE, claude_code_agent
from migrated_database import fill_migrated
from sqlalchemy.exc import OperationalError
from sqlmodel import Session
from test_intake import read, runs_of, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import carried_out, press, shown
from test_tasks import board
from track_helpers import pick
from workflow_helpers import write_workflow

from cdeck.board import merge_progress
from cdeck.board.models import Task
from cdeck.config import Settings
from cdeck.git import GitError
from cdeck.main import create_app
from cdeck.workflows import admission, records, take_ons, taking_on

# The two ways the first step of a Run is started: at once, or after a Worktree is made for it.
AGENT_STEP = """\
version: 1
projects: [{project}]
steps:
  - id: look
    type: agent
    changes_files: {changes_files}
    prompt: Look.
"""
Start = Callable[..., TestClient]
Stop = Callable[[TestClient], None]


@pytest.fixture
def apps(
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    git: FakeGit,
    push_sender: FakePushSender,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Start, Stop]]:
    """Starts and stops apps that share the database, as one cdeck after another does."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))  # for what Attempts write
    running: list[TestClient] = []

    def start(**settings_given) -> TestClient:
        settings = Settings(
            database_url=f"sqlite:///{database_file}",
            frontend_dist=tmp_path / "no-dist",
            **settings_given,
        )
        agent = claude_code_agent(
            settings, installed=True, condenser=FakeCondenser(), skill_lister=FakeSkillLister()
        )
        app = create_app(
            settings,
            runtime_paths=("/run",),
            github=github,
            session_host=session_host,
            agents={CLAUDE_CODE: agent},
            push_sender=push_sender,
            git=git,
        )
        if not database_file.exists():
            fill_migrated(app.state.engine)
        client = TestClient(app)
        client.__enter__()
        running.append(client)
        return client

    def stop(client: TestClient) -> None:
        running.remove(client)
        client.__exit__(None, None, None)

    yield start, stop
    for client in list(running):
        stop(client)


@pytest.fixture
def started_steps(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The directories of the Attempts started, whose supervisors are stand-ins that stay alive."""
    started: list[Path] = []

    def start_supervisor(directory: Path, _adapter_path: str) -> int:
        started.append(directory)
        return 1

    monkeypatch.setattr(records, "start_supervisor", start_supervisor)
    monkeypatch.setattr(records, "supervisor_alive", lambda *_: True)
    return started


def _project(client, git, tmp_path, workflows, name, repo=None, changes_files=False) -> dict:
    repository = tmp_path / name
    git.make_repository(repository)
    project = make_project(client, repository, name, github_repo=repo)
    assert client.patch(
        f"/api/projects/{project['id']}", json={"parallel_sessions": True}
    ).is_success
    write_workflow(
        workflows,
        f"look-{name}",
        AGENT_STEP.format(project=name, changes_files=str(changes_files).lower()),
    )
    assert pick(client, project["id"], triage=f"look-{name}").status_code == 200
    return project


def _until(holds: Callable[[], object]) -> None:
    deadline = monotonic() + 10
    while not holds():
        assert monotonic() < deadline, "It did not happen."
        sleep(0.01)


def _accepted(client: TestClient, task: dict, approved: dict, **body) -> None:
    response = press(client, task["id"], approved, **body)
    assert response.status_code == 202, response.text


def _in_intake_untouched(client: TestClient, task: dict) -> None:
    found = read(client, task["id"])
    assert (found["column"], found["take_on"], found["taken_on_at"]) == ("intake", None, None)
    assert runs_of(client, task["id"]) == []


def _told_when_later(
    client: TestClient, database_file: Path, task: dict, monkeypatch: pytest.MonkeyPatch
) -> threading.Event:
    """Set once pages are told of a change with the Task's move saved."""
    told = threading.Event()
    changes = client.app.state.changes
    publish = changes.publish

    def publishes() -> None:
        publish()
        with closing(connect(database_file)) as other:
            [(column,)] = other.execute('SELECT "column" FROM task WHERE id = ?', (task["id"],))
        if column == "later":
            told.set()

    monkeypatch.setattr(changes, "publish", publishes)
    return told


def _hold_the_start(git: FakeGit, monkeypatch: pytest.MonkeyPatch, changes_files: bool) -> Hold:
    """Keep the start of the first step waiting: at the making of its Worktree, or, for a step
    that needs none, at the launch of its supervisor.
    """
    hold = Hold()
    where, name = (git, "add_worktree") if changes_files else (records, "start_supervisor")
    real = getattr(where, name)

    def held(*args, **kwargs):
        hold.wait()
        return real(*args, **kwargs)

    monkeypatch.setattr(where, name, held)
    return hold


@pytest.mark.parametrize(
    "changes_files",
    # The start of a step that changes files asks the real git which files are ignored.
    [False, pytest.param(True, marks=pytest.mark.heavy)],
)
def test_the_task_has_moved_while_the_first_step_is_still_starting(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    database_file: Path,
    started_steps: list[Path],
    monkeypatch: pytest.MonkeyPatch,
    changes_files: bool,
) -> None:
    client = apps[0]()
    project = _project(client, git, tmp_path, workflows, "ledger", changes_files=changes_files)
    task = waiting(client, project)
    approved = shown(client, task["id"])["approved"]
    told = _told_when_later(client, database_file, task, monkeypatch)
    hold = _hold_the_start(git, monkeypatch, changes_files)

    _accepted(client, task, approved)
    try:
        assert hold.reached.wait(10)
        assert told.wait(10), "No page was told that the Task moved."
        found = read(client, task["id"])
        assert (found["column"], found["take_on"]) == ("later", None)
        assert board(client, project["id"])["intake"] == []
        assert [r["state"] for r in runs_of(client, task["id"])] == ["queued"]
        assert started_steps == []
    finally:
        hold.release()
        carried_out()

    assert len(started_steps) == 1
    assert [r["state"] for r in runs_of(client, task["id"])] == ["running"]


@pytest.mark.parametrize(
    ("changes_files", "reason"), [(False, "error_result"), (True, "worktree_failed")]
)
def test_a_start_that_fails_after_the_save_is_the_runs_to_show(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes_files: bool,
    reason: str,
) -> None:
    def fails(*_args, **_kwargs):
        raise GitError("no room") if changes_files else OSError("no room")

    where, name = (git, "add_worktree") if changes_files else (records, "start_supervisor")
    monkeypatch.setattr(where, name, fails)
    client = apps[0]()
    project = _project(client, git, tmp_path, workflows, "ledger", changes_files=changes_files)
    taken, dispatched = waiting(client, project, "taken"), waiting(client, project, "dispatched")

    _accepted(client, taken, shown(client, taken["id"])["approved"])
    carried_out()
    _accepted(client, dispatched, shown(client, dispatched["id"])["approved"], triage=False)
    carried_out()
    body = {"workflow_id": "look-ledger", "approved": {"title": "dispatched", "body": ""}}
    assert client.post(f"/api/tasks/{dispatched['id']}/runs", json=body).is_success

    found = read(client, taken["id"])
    assert (found["column"], found["take_on"]) == ("later", None)
    ends = []
    for task in (taken, dispatched):
        [run] = runs_of(client, task["id"])
        [step] = client.get(f"/api/runs/{run['id']}").json()["steps"]
        ends.append((run["state"], step["state"], step["failure_reason"]))
    assert ends == [("failed", "failed", reason)] * 2


def test_an_error_after_the_save_does_not_say_not_taken_on(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = apps[0]()
    project = _project(client, git, tmp_path, workflows, "ledger")
    task = waiting(client, project)
    approved = shown(client, task["id"])["approved"]

    def fails(*_args, **_kwargs):
        raise RuntimeError("something after the save")

    monkeypatch.setattr(client.app.state.runs, "_do_what_is_due", fails)
    _accepted(client, task, approved)
    carried_out()

    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("later", None)
    assert len(runs_of(client, task["id"])) == 1


@pytest.mark.parametrize("triage", [True, False])
def test_a_stop_while_github_is_held_up_leaves_the_task_in_intake(
    apps: tuple[Start, Stop],
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    started_steps: list[Path],
    triage: bool,
) -> None:
    start, stop = apps
    first = start()
    project = _project(first, git, tmp_path, workflows, "almanac", REPO)
    github.open_issue(REPO, 1, "Issue 1", "Body 1.")
    sync(first, project["id"])
    [task] = board(first, project["id"])["intake"]
    approved = shown(first, task["id"])["approved"]
    hold = github.hold_issue_reads()
    _accepted(first, task, approved, triage=triage)
    assert hold.reached.wait(10)

    before = monotonic()
    stop(first)
    assert monotonic() - before < 5
    second = start()
    _in_intake_untouched(second, task)
    hold.release()
    carried_out()

    _in_intake_untouched(second, task)
    assert started_steps == []
    _accepted(second, task, approved, triage=triage)  # and you can press again
    carried_out()
    assert read(second, task["id"])["column"] == "later"


def test_a_stop_while_the_database_is_written_to_leaves_the_task_in_intake(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    database_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start, stop = apps
    first = start()
    project = _project(first, git, tmp_path, workflows, "ledger")
    task = waiting(first, project)
    approved = shown(first, task["id"])["approved"]
    asked = threading.Event()
    lock = taking_on.lock_out_other_changes

    def asks(db: Session) -> None:
        asked.set()
        lock(db)

    monkeypatch.setattr(taking_on, "lock_out_other_changes", asks)

    with closing(connect(database_file, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        _accepted(first, task, approved)
        assert asked.wait(10)
        before = monotonic()
        stop(first)
        assert monotonic() - before < 5
        other.execute("COMMIT")
    carried_out()

    _in_intake_untouched(start(), task)


def test_a_stop_drops_a_take_on_that_waits_for_a_place(
    apps: tuple[Start, Stop],
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
) -> None:
    start, stop = apps
    first = start()
    linked = _project(first, git, tmp_path, workflows, "almanac", REPO)
    local = _project(first, git, tmp_path, workflows, "ledger")
    for number in range(1, 5):
        github.open_issue(REPO, number, f"Issue {number}", f"Body {number}.")
    sync(first, linked["id"])
    held = board(first, linked["id"])["intake"]
    approved = [shown(first, task["id"])["approved"] for task in held]
    hold = github.hold_issue_reads()
    for task, text in zip(held, approved, strict=True):
        _accepted(first, task, text)
    fifth = waiting(first, local)
    _accepted(first, fifth, shown(first, fifth["id"])["approved"])

    stop(first)
    second = start()
    hold.release()
    carried_out()

    for task in [*held, fifth]:
        _in_intake_untouched(second, task)


def test_no_take_on_saves_while_a_stop_waits_for_a_merge(
    apps: tuple[Start, Stop],
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    started_steps: list[Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start, stop = apps
    first = start()
    linked = _project(first, git, tmp_path, workflows, "almanac", REPO)
    local = _project(first, git, tmp_path, workflows, "ledger")
    github.open_issue(REPO, 1, "Issue 1", "Body 1.")
    sync(first, linked["id"])
    [held] = board(first, linked["id"])["intake"]
    late, merging = waiting(first, local, "late"), waiting(first, local, "merging")
    held_text, late_text = (shown(first, t["id"])["approved"] for t in (held, late))
    hold = github.hold_issue_reads()
    _accepted(first, held, held_text)
    assert hold.reached.wait(10)
    merges = merge_progress.of(first.app.state.engine)
    with Session(first.app.state.engine) as db:
        merging_task = db.get(Task, merging["id"])
        assert merging_task is not None
        merges.claim(merging_task)
    waits = threading.Event()
    wait_until_idle = merges.wait_until_idle

    def waited(timeout: float) -> bool:
        waits.set()
        return wait_until_idle(timeout)

    monkeypatch.setattr(merges, "wait_until_idle", waited)

    stopping = threading.Thread(target=stop, args=(first,))
    stopping.start()
    try:
        assert waits.wait(10)
        hold.release()
        carried_out()
        refused = press(first, late["id"], late_text)
        carried_out()
        assert stopping.is_alive(), "The stop did not wait for the merge."
    finally:
        hold.release()
        merges.release(merging["id"])
        stopping.join(10)

    assert not stopping.is_alive()
    assert (refused.status_code, refused.json()["reason"]) == (409, "cdeck_stopping")
    second = start()
    for task in (held, late):
        _in_intake_untouched(second, task)
    assert started_steps == []
    stop(second)
    with first:  # the same app, started again
        for task, text in ((held, held_text), (late, late_text)):
            _in_intake_untouched(first, task)
            _accepted(first, task, text)
            carried_out()
            assert read(first, task["id"])["column"] == "later"


def test_a_stop_after_the_save_leaves_a_run_that_the_next_app_carries_on(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    started_steps: list[Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start, stop = apps
    first = start()
    project = _project(first, git, tmp_path, workflows, "ledger")
    task = waiting(first, project)
    approved = shown(first, task["id"])["approved"]
    hold = Hold()
    try_to_start = admission.try_to_start

    def held(*args) -> None:
        hold.wait()
        try_to_start(*args)

    monkeypatch.setattr(admission, "try_to_start", held)
    _accepted(first, task, approved)
    assert hold.reached.wait(10)

    stop(first)
    assert started_steps == []
    second = start(run_observer_enabled=True, run_observer_interval_seconds=0.02)
    _until(lambda: [r["state"] for r in runs_of(second, task["id"])] == ["running"])
    hold.release()
    carried_out()

    assert read(second, task["id"])["column"] == "later"
    assert len(started_steps) == 1


def test_a_stop_waits_for_a_move_that_is_being_saved(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start, stop = apps
    first = start()
    project = _project(first, git, tmp_path, workflows, "ledger")
    task = waiting(first, project)
    approved = shown(first, task["id"])["approved"]
    hold = Hold()
    commit = Session.commit

    def held(db: Session) -> None:
        if threading.current_thread().name == "take-on":
            hold.wait()
        commit(db)

    monkeypatch.setattr(Session, "commit", held)
    _accepted(first, task, approved, triage=False)
    assert hold.reached.wait(10)
    stopping = threading.Thread(target=stop, args=(first,))
    stopping.start()
    stopping.join(0.5)
    waited = stopping.is_alive()
    hold.release()
    stopping.join(10)
    carried_out()

    assert waited and not stopping.is_alive()
    assert read(start(), task["id"])["column"] == "later"


def test_a_database_busy_after_the_save_does_not_repeat_the_take_on(
    apps: tuple[Start, Stop],
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = apps[0]()
    project = _project(client, git, tmp_path, workflows, "ledger")
    task = waiting(client, project)
    approved = shown(client, task["id"])["approved"]
    pauses: list[float] = []
    monkeypatch.setattr(take_ons, "sleep", pauses.append)

    def busy(*_args, **_kwargs):
        raise OperationalError("UPDATE", {}, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(client.app.state.runs, "_do_what_is_due", busy)
    _accepted(client, task, approved)
    carried_out()

    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("later", None)
    assert len(runs_of(client, task["id"])) == 1
    assert pauses == []


def test_a_stop_ends_a_take_on_that_is_between_two_attempts(
    apps: tuple[Start, Stop],
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start, stop = apps
    first = start()
    project = _project(first, git, tmp_path, workflows, "almanac", REPO)
    github.open_issue(REPO, 1, "Issue 1", "Body 1.")
    sync(first, project["id"])
    [task] = board(first, project["id"])["intake"]
    approved = shown(first, task["id"])["approved"]
    github.issue_reads.clear()
    hold = Hold()
    monkeypatch.setattr(take_ons, "sleep", lambda _seconds: hold.wait())

    def busy(_db) -> None:
        raise OperationalError("BEGIN", {}, sqlite3.OperationalError("database is locked"))

    with monkeypatch.context() as patched:
        patched.setattr(taking_on, "lock_out_other_changes", busy)
        _accepted(first, task, approved)
        assert hold.reached.wait(10)
    stop(first)
    hold.release()
    carried_out()

    assert len(github.issue_reads) == 1
    _in_intake_untouched(start(), task)
