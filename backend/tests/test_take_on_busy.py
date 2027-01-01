"""While the database is busy, a Take on is repeated from its start for a while (ADR-0082). Pressed
over HTTP with another connection holding the database, and looked at through what a page reads.

The Projects are those of `test_take_on_background`, laid out unlike this repository.
"""

import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import TRIAGE_LOCAL
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session
from test_intake import read, runs_of, waiting
from test_sync import REPO
from test_take_on import carried_out, not_taken, press, shown
from test_take_on_background import (
    TAKING_ON,
    accepted,
    card,
    issues,
    linked,
    local,
    state_of,
    write_lock,
)
from workflow_helpers import write_workflow

from cdeck.workflows import records, take_ons, taking_on

__all__ = ["linked", "local"]  # fixtures of the module above

A_WAIT = 0.05  # how long a statement waits for the database here, in seconds


@pytest.fixture(autouse=True)
def short_waits(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def shorten(connection, _record, _proxy) -> None:
        connection.execute(f"PRAGMA busy_timeout = {int(A_WAIT * 1000)}")

    event.listen(client.app.state.engine, "checkout", shorten)
    monkeypatch.setattr(take_ons, "PAUSE_SECONDS", 0.02)


class Between:
    """Holds a Take on between two attempts: `failed` once one met a busy database, and no next one
    begins before `go_on`.
    """

    def __init__(self) -> None:
        self.failed = threading.Event()
        self.go_on = threading.Event()
        self.pauses = 0

    def __call__(self, _seconds: float) -> None:
        self.pauses += 1
        self.failed.set()
        assert self.go_on.wait(10)


@pytest.fixture
def between(monkeypatch: pytest.MonkeyPatch) -> Iterator[Between]:
    held = Between()
    monkeypatch.setattr(take_ons, "sleep", held)
    yield held
    held.go_on.set()
    carried_out()


def meet_a_busy_database(client, database_file: Path, task: dict, approved, between) -> None:
    """Press Take on, and let its first attempt find the database busy."""
    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved))
        assert between.failed.wait(10)
        other.execute("COMMIT")


def moved_with_one_run(client: TestClient, task: dict) -> None:
    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("later", None)
    assert len(runs_of(client, task["id"])) == 1


@pytest.mark.parametrize("kind", ["local", "linked"])
def test_a_database_busy_for_longer_than_one_wait_does_not_stop_the_take_on(
    client: TestClient,
    github: FakeGitHub,
    local: dict,
    linked: dict,
    database_file: Path,
    kind: str,
) -> None:
    if kind == "local":
        task = waiting(client, local)
    else:
        [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved))
        time.sleep(A_WAIT * 6)
        project = local if kind == "local" else linked
        assert state_of(card(client, project, task)) == TAKING_ON
        other.execute("COMMIT")
    carried_out()

    moved_with_one_run(client, task)


def test_a_database_that_stays_busy_ends_the_take_on_and_says_so(
    client: TestClient, local: dict, database_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    monkeypatch.setattr(take_ons, "KEEP_TRYING_SECONDS", 0.5)
    began = time.monotonic()

    with write_lock(database_file):
        response = press(client, task["id"], approved)
        carried_out()

    assert time.monotonic() - began >= 0.5
    message = not_taken(client, response, task["id"], "database_busy")
    assert "busy" in message and "Take it on again" in message
    assert read(client, task["id"])["taken_on_at"] is None


def test_cdeck_keeps_trying_for_two_minutes(
    client: TestClient, local: dict, database_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    clock = [0.0]
    pauses: list[float] = []

    def ten_seconds_pass(seconds: float) -> None:
        pauses.append(seconds)
        clock[0] += 10

    monkeypatch.setattr(take_ons, "monotonic", lambda: clock[0])
    monkeypatch.setattr(take_ons, "sleep", ten_seconds_pass)

    with write_lock(database_file):
        response = press(client, task["id"], approved)
        carried_out()

    not_taken(client, response, task["id"], "database_busy")
    assert len(pauses) == 12


def test_the_wait_for_a_place_does_not_count(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    local: dict,
    database_file: Path,
    between: Between,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = issues(client, github, linked, 4)
    approved = [shown(client, task["id"])["approved"] for task in held]
    clock = [0.0]
    monkeypatch.setattr(take_ons, "monotonic", lambda: clock[0])
    holds = [github.hold_issue_reads(number) for number in range(1, 5)]
    for task, text in zip(held, approved, strict=True):
        accepted(press(client, task["id"], text))
    for hold in holds:
        assert hold.reached.wait(10)
    last = waiting(client, local)
    accepted(press(client, last["id"]))
    clock[0] = 1000.0  # it has waited for a place for longer than the limit

    with write_lock(database_file) as other:
        holds[0].release()  # that one is past its limit, and the last one begins in its place
        assert between.failed.wait(10)
        other.execute("COMMIT")
    for hold in holds[1:]:
        hold.release()
    between.go_on.set()
    carried_out()

    moved_with_one_run(client, last)


def test_a_local_tasks_text_changed_while_the_database_was_busy_is_caught(
    client: TestClient, local: dict, database_file: Path, between: Between
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    meet_a_busy_database(client, database_file, task, approved, between)

    assert client.patch(f"/api/tasks/{task['id']}", json={"body": "and also this"}).is_success
    between.go_on.set()
    carried_out()

    found = read(client, task["id"])
    assert (found["column"], state_of(found)) == ("intake", ("not_taken_on", "issue_changed"))
    assert runs_of(client, task["id"]) == []


def test_github_is_read_again_and_a_changed_issue_is_caught(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    database_file: Path,
    between: Between,
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    github.issue_reads.clear()
    meet_a_busy_database(client, database_file, task, approved, between)
    assert len(github.issue_reads) == 1

    github.edit_issue(REPO, 1, body="Something else.")
    between.go_on.set()
    carried_out()

    assert len(github.issue_reads) == 2
    found = read(client, task["id"])
    assert (found["column"], state_of(found)) == ("intake", ("not_taken_on", "issue_changed"))
    assert runs_of(client, task["id"]) == []


def changed_text(github: FakeGitHub) -> None:
    github.edit_issue(REPO, 1, body="Something else.")


def closed(github: FakeGitHub) -> None:
    github.close_issue(REPO, 1)


def unreadable(github: FakeGitHub) -> None:
    github.failure = "GitHub did not answer within 30 s."


@pytest.mark.parametrize(
    ("happens", "reason"),
    [
        (changed_text, "issue_changed"),
        (closed, "issue_not_open"),
        (unreadable, "github_unreadable"),
    ],
)
def test_only_a_busy_database_is_tried_again(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    between: Between,
    happens,
    reason: str,
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    github.issue_reads.clear()
    between.go_on.set()
    happens(github)

    response = press(client, task["id"], approved)
    carried_out()

    not_taken(client, response, task["id"], reason)
    assert between.pauses == 0
    assert len(github.issue_reads) <= 1


def test_an_archived_project_ends_the_take_on_at_once(
    client: TestClient, local: dict, database_file: Path, between: Between
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    meet_a_busy_database(client, database_file, task, approved, between)

    assert client.post(f"/api/projects/{local['id']}/archive").is_success
    between.go_on.set()
    carried_out()

    assert client.post(f"/api/projects/{local['id']}/unarchive").is_success
    found = read(client, task["id"])
    assert (found["column"], state_of(found)) == ("intake", ("not_taken_on", "project_archived"))
    assert between.pauses == 1  # the one before the Project was archived, and none after
    assert runs_of(client, task["id"]) == []


def test_another_error_of_the_database_is_not_taken_for_a_busy_one(
    client: TestClient, local: dict, between: Between, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    between.go_on.set()

    def fails(_db) -> None:
        raise OperationalError("UPDATE", {}, sqlite3.OperationalError("disk I/O error"))

    monkeypatch.setattr(taking_on, "lock_out_other_changes", fails)
    response = press(client, task["id"], approved)
    carried_out()

    not_taken(client, response, task["id"], "take_on_failed")
    assert between.pauses == 0


def deleted(client: TestClient, task_id: int) -> None:
    assert client.delete(f"/api/tasks/{task_id}").is_success


def finished(client: TestClient, task_id: int) -> None:
    assert client.post(f"/api/tasks/{task_id}/turn-down", json={}).is_success


@pytest.mark.parametrize("gone", [deleted, finished])
def test_a_task_gone_between_attempts_leaves_no_mark(
    client: TestClient, local: dict, database_file: Path, between: Between, gone
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    meet_a_busy_database(client, database_file, task, approved, between)

    gone(client, task["id"])
    between.go_on.set()
    carried_out()

    assert client.app.state.take_ons.seen() == {}
    if gone is finished:
        found = read(client, task["id"])
        assert (found["column"], found["take_on"]) == ("done", None)
        assert runs_of(client, task["id"]) == []
    else:
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404


@pytest.fixture
def agent_triage(local: dict, workflows: Path, claude: Path) -> Path:
    """The Project's Triage Workflow has an Agent step, which starts as the Run begins."""
    write_workflow(workflows, f"look-{local['name']}", TRIAGE_LOCAL.format(projects=local["name"]))
    stand_in_claude.script(claude, sleep=30)
    return claude


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The directory of each supervisor that cdeck starts."""
    found: list[Path] = []
    start = records.start_supervisor

    def starts(directory: Path, adapter_path: str, **kwargs) -> int:
        found.append(directory)
        return start(directory, adapter_path, **kwargs)

    monkeypatch.setattr(records, "start_supervisor", starts)
    return found


def test_nothing_of_an_attempt_that_could_not_be_saved_is_saved_or_started(
    client: TestClient,
    local: dict,
    agent_triage: Path,
    started: list[Path],
    between: Between,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    refused = []

    def busy_once(db: Session) -> None:
        """The database is busy when the move and the Run are about to be saved."""
        if (
            not refused
            and threading.current_thread().name == take_ons.THREAD_NAME
            and db.connection().exec_driver_sql("SELECT count(*) FROM run").scalar()
        ):
            refused.append(True)
            raise OperationalError("COMMIT", {}, sqlite3.OperationalError("database is locked"))

    event.listen(Session, "before_commit", busy_once)
    try:
        accepted(press(client, task["id"], approved))
        assert between.failed.wait(10)
        found = read(client, task["id"])
        assert (found["column"], state_of(found)) == ("intake", TAKING_ON)
        assert runs_of(client, task["id"]) == []
        assert started == []

        between.go_on.set()
        carried_out()
    finally:
        event.remove(Session, "before_commit", busy_once)

    moved_with_one_run(client, task)
    [run] = runs_of(client, task["id"])
    assert run["state"] == "running"
    assert len(started) == 1
