"""A Take on that was slow, or failed on a busy database, logs one line saying where its time went
(ADR-0082). Pressed over HTTP, and looked at through the log.

The Projects are those of `test_take_on_background`, laid out unlike this repository.
"""

import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session
from test_intake import read, waiting
from test_sync import REPO, sync
from test_take_on import carried_out, press, shown
from test_take_on_background import accepted, issues, linked, local, write_lock
from test_take_on_busy import agent_triage
from test_tasks import board

from cdeck.board import merge_check
from cdeck.db import lock_out_other_changes
from cdeck.workflows import admission, records, take_ons, taking_on

__all__ = ["agent_triage", "linked", "local"]  # fixtures of the modules above

LIMIT = 0.3  # what counts as slow here, in seconds
DELAY = 0.6  # how long a Take on is held up
PARTS = ("place", "github", "git", "database", "step")
LINE = re.compile(
    r"Take on of (?P<task>.+) took (?P<total>[\d.]+) s"
    r"(?P<busy> and failed on a busy database)?: "
    r"waiting for a place (?P<place>[\d.]+) s, GitHub (?P<github>[\d.]+) s, "
    r"git (?P<git>[\d.]+) s, waiting for the database (?P<database>[\d.]+) s, "
    r"starting the Run's step (?P<step>[\d.]+) s\."
)
# A part that was held up is given to a tenth of a second.
HELD = DELAY - 0.05


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(take_ons, "SLOW_SECONDS", LIMIT)


def lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    found = (r.getMessage() for r in caplog.records if r.name == take_ons.__name__)
    return [message for message in found if message.startswith("Take on of ")]


def parsed(line: str) -> dict:
    match = LINE.fullmatch(line)
    assert match is not None, line
    found: dict = match.groupdict()
    for name in ("total", *PARTS):
        found[name] = float(found[name])
    return found


def only_line(caplog: pytest.LogCaptureFixture) -> dict:
    [line] = lines(caplog)
    return parsed(line)


def held_in(found: dict, part: str) -> None:
    """That the delay is in this part and in no other, and in the total."""
    assert found[part] >= HELD, found
    assert found["total"] >= HELD, found
    assert all(found[other] < HELD for other in PARTS if other != part), found


def named(task: dict, project: dict) -> str:
    return f"T-{task['number']} of {project['name']}"


def in_take_on() -> bool:
    return threading.current_thread().name == take_ons.THREAD_NAME


def busy() -> OperationalError:
    return OperationalError("UPDATE", {}, sqlite3.OperationalError("database is locked"))


def slowed(call: Callable, seconds: float = DELAY) -> Callable:
    def later(*args, **kwargs):
        time.sleep(seconds)
        return call(*args, **kwargs)

    return later


@pytest.fixture
def short_waits(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def shorten(connection, _record, _proxy) -> None:
        connection.execute("PRAGMA busy_timeout = 50")

    event.listen(client.app.state.engine, "checkout", shorten)
    monkeypatch.setattr(take_ons, "PAUSE_SECONDS", 0.1)


def test_one_held_up_at_github_logs_one_line_without_the_tasks_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    slow: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    github.open_issue(REPO, 1, "Quokka title", "Numbat body")
    github.comment(REPO, 1, "Wombat comment")
    sync(client, linked["id"])
    [task] = board(client, linked["id"])["intake"]
    assert client.post(f"/api/tasks/{task['id']}/notes", json={"text": "Dingo note"}).is_success
    approved = shown(client, task["id"])["approved"]
    hold = github.hold_issue_reads()

    accepted(press(client, task["id"], approved))
    assert hold.reached.wait(10)
    time.sleep(DELAY)
    hold.release()
    carried_out()

    assert read(client, task["id"])["column"] == "later"
    [line] = lines(caplog)
    found = parsed(line)
    held_in(found, "github")
    assert (found["task"], found["busy"]) == (named(task, linked), None)
    assert not any(word in line for word in ("Quokka", "Numbat", "Wombat", "Dingo"))


def test_one_held_up_by_the_write_lock_adds_up_its_attempts(
    client: TestClient,
    local: dict,
    database_file: Path,
    short_waits: None,
    slow: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved))
        time.sleep(DELAY + 0.1)  # each attempt waits 0.05 s, and rests 0.1 s after
        other.execute("COMMIT")
    carried_out()

    assert read(client, task["id"])["column"] == "later"
    found = only_line(caplog)
    held_in(found, "database")
    assert found["busy"] is None  # it was taken on


def test_a_read_that_finds_the_database_busy_is_waiting_for_it(
    client: TestClient,
    local: dict,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An attempt can meet a busy database before it ever asks for the write lock."""
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    get_same_task = taking_on.get_same_task
    met: list[bool] = []

    def busy_once(*args):
        if not met:
            met.append(True)
            time.sleep(DELAY)
            raise busy()
        return get_same_task(*args)

    monkeypatch.setattr(taking_on, "get_same_task", busy_once)
    monkeypatch.setattr(take_ons, "PAUSE_SECONDS", 0)
    accepted(press(client, task["id"], approved))
    carried_out()

    held_in(only_line(caplog), "database")


def test_one_held_up_while_the_move_is_saved_is_waiting_for_the_database(
    client: TestClient, local: dict, slow: None, caplog: pytest.LogCaptureFixture
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    met: list[bool] = []

    def held_once(_db: Session) -> None:
        if in_take_on() and not met:
            met.append(True)
            time.sleep(DELAY)

    event.listen(Session, "before_commit", held_once)
    try:
        accepted(press(client, task["id"], approved))
        carried_out()
    finally:
        event.remove(Session, "before_commit", held_once)

    held_in(only_line(caplog), "database")


def test_the_times_of_repeated_attempts_are_added_up(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    monkeypatch.setattr(github, "issue", slowed(github.issue))
    lock = taking_on.lock_out_other_changes
    met: list[bool] = []

    def busy_once(db: Session) -> None:
        if not met:
            met.append(True)
            raise busy()
        lock(db)

    monkeypatch.setattr(taking_on, "lock_out_other_changes", busy_once)
    monkeypatch.setattr(take_ons, "PAUSE_SECONDS", 0)
    accepted(press(client, task["id"], approved))
    carried_out()

    assert only_line(caplog)["github"] >= 2 * DELAY - 0.05


def test_one_that_waited_for_a_place_shows_that(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    local: dict,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(take_ons, "AT_ONCE", 1)
    [first] = issues(client, github, linked, 1)
    first_approved = shown(client, first["id"])["approved"]
    second = waiting(client, local)
    second_approved = shown(client, second["id"])["approved"]
    hold = github.hold_issue_reads()

    accepted(press(client, first["id"], first_approved))
    assert hold.reached.wait(10)
    accepted(press(client, second["id"], second_approved))
    time.sleep(DELAY)
    hold.release()
    carried_out()

    found = {one["task"]: one for one in map(parsed, lines(caplog))}
    held_in(found[named(second, local)], "place")
    held_in(found[named(first, linked)], "github")


def test_one_held_up_at_git_shows_that(
    client: TestClient,
    local: dict,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    monkeypatch.setattr(merge_check, "check_blockers_of", slowed(merge_check.check_blockers_of))

    accepted(press(client, task["id"], approved))
    carried_out()

    held_in(only_line(caplog), "git")


def test_the_write_lock_asked_for_among_the_git_checks_is_not_gits_time(
    client: TestClient,
    local: dict,
    database_file: Path,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check of the blockers' merges writes what git answered."""
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    asking = threading.Event()

    def stores(session: Session, _git, _task_id: int) -> list[int]:
        asking.set()
        lock_out_other_changes(session)
        session.commit()
        return []

    monkeypatch.setattr(merge_check, "check_blockers_of", stores)
    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved))
        assert asking.wait(10)
        time.sleep(DELAY)
        other.execute("COMMIT")
    carried_out()

    held_in(only_line(caplog), "database")


def test_one_held_up_at_the_start_of_the_step_shows_that(
    client: TestClient,
    local: dict,
    agent_triage: Path,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    monkeypatch.setattr(records, "start_supervisor", slowed(records.start_supervisor))

    accepted(press(client, task["id"], approved))
    carried_out()

    assert read(client, task["id"])["column"] == "later"
    held_in(only_line(caplog), "step")


def test_what_the_start_of_the_step_waits_for_is_the_steps(
    client: TestClient,
    local: dict,
    agent_triage: Path,
    database_file: Path,
    slow: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    try_to_start = admission.try_to_start

    def behind_the_write_lock(*args) -> None:
        if not in_take_on():
            return try_to_start(*args)
        with write_lock(database_file) as other:
            release = threading.Timer(DELAY, other.execute, ["COMMIT"])
            release.start()
            try_to_start(*args)
            release.join()

    monkeypatch.setattr(admission, "try_to_start", behind_the_write_lock)
    accepted(press(client, task["id"], approved))
    carried_out()

    held_in(only_line(caplog), "step")


def test_one_that_fails_on_a_busy_database_is_logged_however_quick(
    client: TestClient,
    local: dict,
    database_file: Path,
    short_waits: None,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    monkeypatch.setattr(take_ons, "KEEP_TRYING_SECONDS", 0)

    with write_lock(database_file):
        accepted(press(client, task["id"], approved))
        carried_out()

    found = only_line(caplog)
    assert found["busy"] and found["total"] < take_ons.SLOW_SECONDS
    assert found["task"] == named(task, local)


def test_a_database_busy_once_the_move_is_saved_is_logged_too(
    client: TestClient,
    local: dict,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    runs = client.app.state.runs
    do_what_is_due = runs._do_what_is_due

    def fails() -> None:
        if in_take_on():
            raise busy()
        do_what_is_due()

    monkeypatch.setattr(runs, "_do_what_is_due", fails)
    accepted(press(client, task["id"], approved))
    carried_out()

    assert read(client, task["id"])["column"] == "later"
    assert only_line(caplog)["busy"]


def test_a_quick_one_logs_no_line(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    local: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger=take_ons.__name__)
    [first] = issues(client, github, linked, 1)
    second = waiting(client, local)
    for task in (first, second):
        accepted(press(client, task["id"]))
    carried_out()

    assert [read(client, t["id"])["column"] for t in (first, second)] == ["later", "later"]
    assert lines(caplog) == []
