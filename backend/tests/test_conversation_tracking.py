"""Keeping a Task's stored conversation to the one a prompt was last sent in, as its live Session
reports it. Which one is stored shows in the conversation Resume continues.
"""

import contextlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_condenser import FakeCondenser
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from test_events import api, event_stream, make_settings, served
from test_projects import make_project
from test_resume import resumed_id
from test_start import start, started
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.agents.registry import CLAUDE_CODE, claude_code_agent
from cdeck.main import create_app

SWITCHED = "22222222-2222-4222-8222-222222222222"


def started_task(client: TestClient, tmp_path: Path) -> dict:
    return started(client, make_task(client, make_project(client, tmp_path)["id"])["id"])


def stop(client: TestClient, task_id: int) -> None:
    response = client.post(f"/api/tasks/{task_id}/stop")
    assert response.status_code == 200, response.text


def test_stop_keeps_the_conversation_a_prompt_was_last_sent_in(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    session_host.report_conversation(task["id"], SWITCHED)

    stop(client, task["id"])

    assert resumed_id(client, session_host, task["id"]) == SWITCHED


@pytest.mark.parametrize("reported", [False, True], ids=["nothing-reported", "after-a-switch"])
def test_stop_never_stores_a_conversation_without_a_prompt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, reported: bool
) -> None:
    task = started_task(client, tmp_path)
    if reported:
        session_host.report_conversation(task["id"], SWITCHED)
        session_host.report_conversation(task["id"], None)  # as after `/clear`

    stop(client, task["id"])

    started_with = session_host.launches[0].conversation.id
    assert resumed_id(client, session_host, task["id"]) == started_with


def test_a_session_is_stopped_even_if_its_conversation_cannot_be_read(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    session_host.report_conversation(task["id"], SWITCHED)
    session_host.listing_failure = "tmux did not answer."

    stop(client, task["id"])

    session_host.listing_failure = None
    assert live_ids(session_host) == []
    started_with = session_host.launches[0].conversation.id
    assert resumed_id(client, session_host, task["id"]) == started_with


def test_a_move_to_done_that_stops_the_session_keeps_its_conversation(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    session_host.report_conversation(task["id"], SWITCHED)

    move = {"column": "done", "position": 0, "stop_session": True}
    assert client.post(f"/api/tasks/{task['id']}/move", json=move).status_code == 200

    moved(client, task["id"], "later")  # Resume refuses a Task in Done
    assert resumed_id(client, session_host, task["id"]) == SWITCHED


@pytest.mark.parametrize("failing", [False, True], ids=["launched", "launch-failed"])
def test_stop_it_and_continue_keeps_the_stopped_sessions_conversation(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, failing: bool
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = started(client, make_task(client, pid, "holder")["id"])
    wanted = make_task(client, pid, "wanted")
    session_host.report_conversation(holder["id"], SWITCHED)
    session_host.launch_failure = "Claude Code exited." if failing else None

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert response.status_code == (409 if failing else 200), response.text
    session_host.launch_failure = None
    for task_id in live_ids(session_host):
        session_host.end(task_id)
    assert resumed_id(client, session_host, holder["id"]) == SWITCHED


def test_stop_it_and_continue_keeps_a_switch_made_shortly_before_the_old_session_ends(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = started(client, make_task(client, pid, "holder")["id"])
    wanted = make_task(client, pid, "wanted")

    def switch() -> None:
        session_host.report_conversation(holder["id"], SWITCHED)

    def switch_after_the_next_listing() -> None:
        session_host.during_listing = switch

    # Between the request's first look at the Sessions and its stopping the old one.
    session_host.during_listing = switch_after_the_next_listing

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    session_host.end(wanted["id"])
    assert resumed_id(client, session_host, holder["id"]) == SWITCHED


def watching_app(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    condenser: FakeCondenser | None = None,
    **changes: object,
) -> TestClient:
    """The app, watching the Session host closely, with no page open on it."""
    settings = make_settings(tmp_path, allowed_hosts="testserver", **changes)
    agents = {
        CLAUDE_CODE: claude_code_agent(
            settings, installed=True, condenser=condenser or FakeCondenser()
        )
    }
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    return TestClient(app)


@pytest.fixture
def watching(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    with watching_app(tmp_path, github, session_host) as client:
        yield client


def watched(host: FakeSessionHost) -> None:
    """Wait until the watch has acted on what the host says now: for three more listings to
    begin, as acting on one may take a second.
    """
    for _ in range(3):
        host.during_listing = lambda: None
        wait_until(lambda: host.during_listing is None)


def test_the_watch_keeps_the_conversation_of_a_session_that_then_ends(
    watching: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(watching, tmp_path)

    session_host.report_conversation(task["id"], SWITCHED)
    watched(session_host)
    session_host.end(task["id"])

    assert resumed_id(watching, session_host, task["id"]) == SWITCHED


def test_the_watch_never_stores_a_conversation_without_a_prompt(
    watching: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(watching, tmp_path)
    session_host.report_conversation(task["id"], SWITCHED)
    watched(session_host)

    session_host.report_conversation(task["id"], None)  # as after `/clear`
    watched(session_host)
    session_host.end(task["id"])

    assert resumed_id(watching, session_host, task["id"]) == SWITCHED


def test_each_switch_replaces_the_stored_conversation(
    watching: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(watching, tmp_path)
    started_with = session_host.launches[0].conversation.id

    for conversation_id in (SWITCHED, started_with, SWITCHED):  # as `/resume` goes back and forth
        session_host.report_conversation(task["id"], conversation_id)
        watched(session_host)
    session_host.end(task["id"])

    assert resumed_id(watching, session_host, task["id"]) == SWITCHED


def test_a_task_gains_a_conversation_from_a_session_the_watch_finds_at_startup(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    with watching_app(tmp_path, github, session_host, session_watch_enabled=False) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])
    # While cdeck is down.
    session_host.open(task["id"])
    session_host.report_conversation(task["id"], SWITCHED)

    once = {"session_watch_interval_seconds": 3600}
    with watching_app(tmp_path, github, session_host, **once) as client:
        wait_until(lambda: client.get(f"/api/tasks/{task['id']}").json()["has_conversation"])
        session_host.end(task["id"])

        assert resumed_id(client, session_host, task["id"]) == SWITCHED


def test_a_switch_while_a_start_is_still_launching_is_kept(
    watching: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(watching, make_project(watching, tmp_path)["id"])

    def switch() -> None:
        session_host.report_conversation(task["id"], SWITCHED)
        watched(session_host)

    session_host.during_launch = switch
    started(watching, task["id"])  # which stores the conversation it began, once the launch is over
    watched(session_host)
    session_host.end(task["id"])

    assert resumed_id(watching, session_host, task["id"]) == SWITCHED


def test_a_conversation_sent_a_prompt_during_a_launch_that_then_fails_stays_stored(
    watching: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(watching, tmp_path)
    session_host.end(task["id"])

    def prompt_the_new_conversation() -> None:
        session_host.report_conversation(task["id"], SWITCHED)
        watched(session_host)

    session_host.during_launch = prompt_the_new_conversation
    session_host.launch_failure = "Claude Code exited."
    assert start(watching, task["id"]).status_code == 409  # Start fresh
    session_host.launch_failure = None

    assert resumed_id(watching, session_host, task["id"]) == SWITCHED


def test_the_watch_stores_a_conversation_once_the_database_lets_it(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    impatient = f"sqlite:///{tmp_path / 'cdeck.db'}?timeout=0.05"
    with watching_app(tmp_path, github, session_host, database_url=impatient) as client:
        task = started_task(client, tmp_path)
        with contextlib.closing(sqlite3.connect(tmp_path / "cdeck.db")) as other:
            other.execute("BEGIN IMMEDIATE")  # holds the write lock
            session_host.report_conversation(task["id"], SWITCHED)
            watched(session_host)
            other.rollback()
        watched(session_host)
        session_host.end(task["id"])

        assert resumed_id(client, session_host, task["id"]) == SWITCHED


@pytest.mark.heavy
def test_a_switch_is_announced_once_it_is_stored(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    app = create_app(make_settings(tmp_path), github=github, session_host=session_host)
    with served(app) as (_, port), api(port) as client:
        body = {"name": "p", "working_dir": str(tmp_path)}
        project = client.post("/projects", json=body).json()
        task = client.post(f"/projects/{project['id']}/tasks", json={"title": "a"}).json()
        with event_stream(port) as events:
            session_host.open(task["id"])
            events.expect_message()

            session_host.report_conversation(task["id"], SWITCHED)

            events.expect_message()
            assert client.get(f"/tasks/{task['id']}").json()["has_conversation"] is True
