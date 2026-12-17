"""Handoff notes written from the exchanges of ended Sessions, which cdeck picks up from the
Session host.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Empty
from threading import Event

import httpx2
import pytest
from fake_condenser import FakeCondenser
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from task_ids import forget_the_task_sequence
from test_conversation_tracking import watching_app
from test_events import QUIET_SECONDS, api, event_stream, make_settings, served
from test_handoff_notes import noted, read_note
from test_projects import make_project
from test_start import started
from test_sync_timer import wait_until
from test_tasks import board, make_task

from cdeck.agents.registry import CLAUDE_CODE, claude_code_agent
from cdeck.main import create_app


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, condenser: FakeCondenser
) -> Iterator[TestClient]:
    """The app, watching the Session host closely."""
    with watching_app(tmp_path, github, session_host, condenser) as client:
        yield client


def started_task(client: TestClient, tmp_path: Path) -> dict:
    return started(client, make_task(client, make_project(client, tmp_path)["id"])["id"])


def picked_up(host: FakeSessionHost) -> None:
    """Wait until every exchange of an ended Session has been dealt with and discarded."""
    wait_until(lambda: not host.ended_exchanges())


def test_a_session_that_ends_leaves_an_excerpt_of_the_last_reply_on_its_task(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    finished_at = datetime.now(UTC) - timedelta(minutes=7)
    reply = "The parser is done. Next: wire it up."
    session_host.finish_turn(task["id"], reply, finished_at=finished_at)

    session_host.end(task["id"])
    picked_up(session_host)

    note = read_note(client, task["id"])
    assert note == {
        "text": "The parser is done. Next: wire it up.",
        "is_excerpt": True,
        "by_user": False,
        "at": note["at"],
    }
    assert datetime.fromisoformat(note["at"]) == finished_at


def ended_with(
    host: FakeSessionHost, task_id: int, reply: str, finished_at: datetime | None = None
) -> None:
    """End a Session of the Task whose last finished turn got this reply, and wait for cdeck to
    have dealt with it.
    """
    host.open(task_id)
    host.finish_turn(task_id, reply, finished_at=finished_at)
    host.end(task_id)
    picked_up(host)


@pytest.mark.parametrize(
    ("reply", "excerpt"),
    [
        ("x" * 200, "x" * 200),
        ("x" * 199 + "yz", "x" * 199 + "y"),
        ("é" * 300, "é" * 200),
        ("Done.\nNext: tests.", "Done. Next: tests."),
        ("\n\n  Done. \r\n\r\n\n   - Next:  tests. \n", "Done. - Next:  tests."),
        ("a\n" * 150, "a " * 99 + "a"),  # cut after the line breaks are collapsed
    ],
    ids=["200", "201", "characters-not-bytes", "two-lines", "blank-lines", "many-lines"],
)
def test_the_excerpt_is_the_first_200_characters_of_the_reply_on_one_line(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, reply: str, excerpt: str
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    ended_with(session_host, task["id"], reply)

    assert read_note(client, task["id"])["text"] == excerpt


def new_task(client: TestClient, tmp_path: Path) -> dict:
    return make_task(client, make_project(client, tmp_path)["id"])


def minutes_from_now(minutes: float) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


def note_text(client: TestClient, task_id: int) -> str | None:
    note = read_note(client, task_id)
    return None if note is None else note["text"]


def looked_again(host: FakeSessionHost) -> None:
    """Wait until cdeck has acted on what the host holds now: for three more pickups to begin."""
    before = host.pickups
    wait_until(lambda: host.pickups >= before + 3)


def test_the_board_shows_the_excerpt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)

    ended_with(session_host, task["id"], "half way")

    [on_board] = board(client, task["project_id"])["later"]
    assert on_board["handoff_note"] == read_note(client, task["id"])
    assert on_board["handoff_note"]["is_excerpt"]


@pytest.mark.parametrize("ending", ["stop", "exit"])
def test_however_a_session_ends_its_excerpt_appears(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, ending: str
) -> None:
    task = started_task(client, tmp_path)
    session_host.finish_turn(task["id"], "half way")

    if ending == "stop":
        assert client.post(f"/api/tasks/{task['id']}/stop").status_code == 200
    else:
        session_host.end(task["id"])
    picked_up(session_host)

    assert note_text(client, task["id"]) == "half way"


def test_a_live_sessions_note_is_not_refreshed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    written = noted(client, task["id"], "mine")["handoff_note"]

    session_host.finish_turn(task["id"], "half way")
    looked_again(session_host)

    assert read_note(client, task["id"]) == written


def test_a_session_without_a_finished_turn_leaves_the_note(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    written = noted(client, task["id"], "mine")["handoff_note"]

    session_host.end(task["id"])
    looked_again(session_host)

    assert read_note(client, task["id"]) == written


def test_only_the_latest_note_is_kept(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)

    ended_with(session_host, task["id"], "first")
    ended_with(session_host, task["id"], "second")

    assert note_text(client, task["id"]) == "second"


def test_a_session_resumed_straight_away_loses_nothing_of_the_one_that_ended(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    session_host.listing_failure = "tmux did not answer."  # so that nothing is picked up yet
    session_host.finish_turn(task["id"], "before the Resume")
    session_host.end(task["id"])
    session_host.listing_failure = None
    session_host.open(task["id"])
    session_host.finish_turn(task["id"], "still going")

    picked_up(session_host)

    assert note_text(client, task["id"]) == "before the Resume"


@pytest.mark.parametrize("older_first", [True, False], ids=["in-order", "older-late"])
def test_an_excerpt_never_replaces_one_from_a_later_turn(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, older_first: bool
) -> None:
    task = new_task(client, tmp_path)
    turns = [("older", minutes_from_now(-20)), ("newer", minutes_from_now(-10))]

    for reply, finished_at in turns if older_first else reversed(turns):
        ended_with(session_host, task["id"], reply, finished_at)

    assert note_text(client, task["id"]) == "newer"


@pytest.mark.parametrize("edit", ["mine", ""], ids=["edited", "cleared"])
def test_a_turn_that_finished_before_my_edit_leaves_it(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, edit: str
) -> None:
    task = new_task(client, tmp_path)
    ended_with(session_host, task["id"], "first", minutes_from_now(-20))
    edited = noted(client, task["id"], edit)["handoff_note"]

    ended_with(session_host, task["id"], "finished before the edit", minutes_from_now(-10))

    assert read_note(client, task["id"]) == edited


@pytest.mark.parametrize("edit", ["mine", ""], ids=["edited", "cleared"])
def test_a_turn_that_finished_after_my_edit_replaces_it(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, edit: str
) -> None:
    task = new_task(client, tmp_path)
    noted(client, task["id"], edit)
    finished_at = datetime.now(UTC)

    ended_with(session_host, task["id"], "finished after the edit", finished_at)

    note = read_note(client, task["id"])
    assert (note["text"], note["is_excerpt"], note["by_user"]) == (
        "finished after the edit",
        True,
        False,
    )
    assert datetime.fromisoformat(note["at"]) == finished_at


def test_nothing_is_picked_up_while_the_session_host_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = started_task(client, tmp_path)
    session_host.finish_turn(task["id"], "half way")
    session_host.listing_failure = "tmux did not answer."
    session_host.end(task["id"])

    looked_again(session_host)
    assert read_note(client, task["id"]) is None

    session_host.listing_failure = None
    picked_up(session_host)
    assert note_text(client, task["id"]) == "half way"


def test_the_exchange_of_a_deleted_task_is_discarded_and_applied_to_no_other(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    kept = make_task(client, pid, "kept")
    gone = make_task(client, pid, "gone")
    session_host.open(gone["id"])
    session_host.finish_turn(gone["id"], "half way")
    assert client.delete(f"/api/tasks/{gone['id']}?stop_session=true").status_code == 204

    picked_up(session_host)

    assert read_note(client, kept["id"]) is None


@pytest.mark.parametrize("when", ["at-startup", "while-running"])
def test_exchanges_are_picked_up_with_the_watch_turned_off(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, when: str
) -> None:
    changes = {"session_watch_enabled": False, "session_watch_interval_seconds": 0.05}
    with down(tmp_path, github, session_host) as client:
        task = new_task(client, tmp_path)
    if when == "at-startup":
        session_host.leave_exchange(task["id"], "half way")

    with watching_app(tmp_path, github, session_host, **changes) as client:
        if when == "while-running":
            looked_again(session_host)
            session_host.leave_exchange(task["id"], "half way")

        picked_up(session_host)

        assert note_text(client, task["id"]) == "half way"


@contextmanager
def down(tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost) -> Iterator[TestClient]:
    """The app on the same database, but picking nothing up: what is done through it happens as
    far as pickup goes while cdeck is down.
    """
    session_host.exchanges_withheld = True
    try:
        with watching_app(tmp_path, github, session_host, session_watch_enabled=False) as client:
            yield client
    finally:
        session_host.exchanges_withheld = False


def test_a_session_that_ended_while_cdeck_was_down_leaves_its_excerpt_at_startup(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    with down(tmp_path, github, session_host) as client:
        task = started_task(client, tmp_path)
        session_host.finish_turn(task["id"], "half way")
        session_host.end(task["id"])
        assert read_note(client, task["id"]) is None

    # No look but the first comes within this test.
    with watching_app(
        tmp_path, github, session_host, session_watch_interval_seconds=3600
    ) as client:
        picked_up(session_host)

        assert note_text(client, task["id"]) == "half way"


def test_an_exchange_is_not_applied_to_a_later_task_given_the_same_id(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    with down(tmp_path, github, session_host) as client:
        pid = make_project(client, tmp_path)["id"]
        gone = make_task(client, pid, "gone")
        session_host.open(gone["id"])
        session_host.finish_turn(gone["id"], "of the deleted Task")
        session_host.end(gone["id"])
        assert client.delete(f"/api/tasks/{gone['id']}").status_code == 204
        forget_the_task_sequence(client)
        later = make_task(client, pid, "later")
        assert later["id"] == gone["id"]

    with watching_app(tmp_path, github, session_host) as client:
        picked_up(session_host)

        assert read_note(client, later["id"]) is None


def test_an_exchange_that_could_not_be_saved_does_not_hold_up_the_others(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first, second = make_task(client, pid, "first"), make_task(client, pid, "second")
    session_host.listing_failure = "tmux did not answer."  # so that both are picked up at once
    for task in (first, second):
        session_host.open(task["id"])
        session_host.finish_turn(task["id"], task["title"])
        session_host.end(task["id"])
    session_host.undiscardable.add(first["id"])
    session_host.listing_failure = None

    wait_until(lambda: note_text(client, second["id"]) == "second")

    session_host.undiscardable.clear()
    picked_up(session_host)
    assert note_text(client, first["id"]) == "first"


@pytest.fixture
def port(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, condenser: FakeCondenser
) -> Iterator[int]:
    """The port of the app, watching the Session host closely."""
    settings = make_settings(tmp_path)
    agents = {CLAUDE_CODE: claude_code_agent(settings, installed=True, condenser=condenser)}
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with served(app) as (_, port):
        yield port


def served_task(client: httpx2.Client, tmp_path: Path) -> dict:
    body = {"name": "p", "working_dir": str(tmp_path)}
    project = client.post("/projects", json=body).json()
    return client.post(f"/projects/{project['id']}/tasks", json={"title": "a"}).json()


@pytest.mark.heavy
def test_a_saved_excerpt_is_announced_and_one_that_is_not_saved_is_not(
    port: int, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    with api(port) as client:
        task = served_task(client, tmp_path)

        with event_stream(port) as events:
            session_host.leave_exchange(task["id"], "half way")

            events.expect_message()
            events.expect_quiet()

            session_host.leave_exchange(task["id"], "older", minutes_from_now(-10))
            session_host.leave_exchange(99, "of no Task")
            picked_up(session_host)

            events.expect_quiet()


@pytest.mark.heavy
def test_a_pickup_that_takes_long_holds_up_neither_requests_nor_the_watch(
    port: int, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    held, release = Event(), Event()
    session_host.during_discard = lambda: (held.set(), release.wait(timeout=30))
    with api(port) as client:
        task = served_task(client, tmp_path)
        session_host.leave_exchange(task["id"], "half way")
        assert held.wait(timeout=10)

        try:
            with event_stream(port) as events:
                for request in ("start", "stop", "resume"):
                    response = client.post(f"/tasks/{task['id']}/{request}", json={})
                    assert response.is_success, response.text
                    events.expect_message()
                assert client.get(f"/projects/{task['project_id']}/board").is_success
                # The watch may still be about to announce what the requests did.
                with pytest.raises(Empty):
                    while True:
                        events.next_block(QUIET_SECONDS)

                session_host.end(task["id"])

                events.expect_message()  # the watch has seen it end
        finally:
            release.set()
