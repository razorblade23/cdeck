"""Notifications about Sessions waiting on you: which changes send one, to whom and with what.

The app runs over HTTP and watches the fake Session host closely, on a database file, as the
watch, the sends and the test's requests must not share a connection. The fake push sender stands
for the push services.

A test that expects silence first waits for the watch to have looked and for every send under way
to be over. It then has another Session wait, the sentinel, whose Notification shows that one
would have come.
"""

import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from pydantic import ValidationError
from task_numbers import rotate_numbers
from test_events import api, event_stream, make_settings, served
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import ADDRESS, OTHER_ADDRESS, SECRET, UNKNOWN, register, send_test

from cdeck.config import Settings
from cdeck.main import create_app

# So long that only a state said to have begun long ago has held for it during a test.
LONG_DELAY_SECONDS = 3600.0
# Short enough to wait out, long enough that a test acts well within it.
SHORT_DELAY_SECONDS = 1.0
# What a push service accepts, less what encryption adds to a message.
MAX_PAYLOAD_BYTES = 3993


def long_ago() -> datetime:
    """When a state began that has held for any delay used here."""
    return datetime.now(UTC) - timedelta(seconds=2 * LONG_DELAY_SECONDS)


def wait_for_looks(host: FakeSessionHost) -> None:
    """Wait until the watch has dealt in full with a look begun after this call.

    Only the watch lists the Sessions while a test makes no request: a second listing begins once
    the first one's look is over.
    """
    for _ in range(2):
        listed = threading.Event()
        host.during_listing = listed.set
        assert listed.wait(timeout=10), "the watch did not look"


def wait_for_sends() -> None:
    """Wait until every send begun so far is over."""
    wait_until(lambda: not any(t.name.startswith("web-push") for t in threading.enumerate()))


class App:
    """The running app, what its Session host reports and what it sends."""

    def __init__(
        self, client: TestClient, host: FakeSessionHost, sender: FakePushSender, tmp_path: Path
    ) -> None:
        self.client = client
        self.host = host
        self.sender = sender
        self.tmp_path = tmp_path
        self.project = make_project(client, tmp_path, "Website")

    def task(self, title: str = "Fix login redirect", project: dict | None = None) -> int:
        return make_task(self.client, (project or self.project)["id"], title)["id"]

    def session(self, title: str = "Fix login redirect") -> int:
        """A Task with a live Session that has reported nothing."""
        task_id = self.task(title)
        self.host.open(task_id)
        return task_id

    def messages(self, endpoint: str = ADDRESS) -> list[dict]:
        return [
            json.loads(p) for target, p in list(self.sender.sent) if target.endpoint == endpoint
        ]

    def told(self, endpoint: str = ADDRESS) -> list[tuple[int, str]]:
        """The Task and state of each Session Notification the browser got."""
        return [(m["task_id"], m["state"]) for m in self.messages(endpoint) if not settles(m)]

    def settled(self, endpoint: str = ADDRESS) -> list[dict]:
        """The settled messages the browser got, which close a Notification."""
        return [m for m in self.messages(endpoint) if settles(m)]

    def wait_for_told(self, expected: list[tuple[int, str]], endpoint: str = ADDRESS) -> None:
        wait_until(lambda: len(self.told(endpoint)) >= len(expected))
        assert self.told(endpoint) == expected

    def settle(self) -> None:
        """Wait until the watch has seen what the host now reports and all it led to is sent."""
        wait_for_looks(self.host)
        wait_for_sends()

    def expect_only(self, expected: list[tuple[int, str]]) -> None:
        """Check that these are all the Notifications there have been, and that more could be."""
        self.settle()
        sentinel = self.session("Sentinel")
        self.host.report(sentinel, "ready", long_ago())
        self.wait_for_told([*expected, (sentinel, "ready")])
        self.settle()
        assert self.told() == [*expected, (sentinel, "ready")]


def settles(message: dict) -> bool:
    return message["state"] == "settled"


def settings_for(tmp_path: Path, delay_seconds: float, **changes: object) -> Settings:
    return make_settings(
        tmp_path,
        notification_delay_seconds=delay_seconds,
        allowed_hosts="testserver",
        **changes,
    )


@contextmanager
def running(
    tmp_path: Path,
    host: FakeSessionHost,
    sender: FakePushSender,
    delay_seconds: float = LONG_DELAY_SECONDS,
    **changes: object,
) -> Iterator[TestClient]:
    app = create_app(
        settings_for(tmp_path, delay_seconds, **changes),
        github=FakeGitHub(),
        session_host=host,
        push_sender=sender,
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture
def app(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> Iterator[App]:
    """The app with one enabled browser, past its first look at the Session host."""
    with running(tmp_path, session_host, push_sender) as client:
        assert register(client).status_code == 204
        wait_for_looks(session_host)
        yield App(client, session_host, push_sender, tmp_path)


@pytest.fixture
def brief(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> Iterator[App]:
    """The same with a settling delay short enough to wait out."""
    with running(tmp_path, session_host, push_sender, SHORT_DELAY_SECONDS) as client:
        assert register(client).status_code == 204
        wait_for_looks(session_host)
        yield App(client, session_host, push_sender, tmp_path)


def wait_out_the_delay() -> None:
    time.sleep(SHORT_DELAY_SECONDS + 0.1)


@pytest.mark.parametrize("state", ["needs_input", "ready"])
def test_a_session_waiting_on_you_sends_one_notification(app: App, state: str) -> None:
    task_id = app.session()

    app.host.report(task_id, state, long_ago())

    app.wait_for_told([(task_id, state)])
    app.expect_only([(task_id, state)])


def test_the_message_holds_the_state_task_and_project_and_nothing_else(app: App) -> None:
    task_id = app.task()
    app.client.patch(f"/api/tasks/{task_id}", json={"body": "Words of the work"})
    app.host.open(task_id)
    app.host.finish_turn(task_id, "A reply that is nobody else's business")

    app.host.report(task_id, "needs_input", long_ago())

    app.wait_for_told([(task_id, "needs_input")])
    assert app.messages() == [
        {
            "kind": "session",
            "state": "needs_input",
            "task_id": task_id,
            "task_title": "Fix login redirect",
            "project_name": "Website",
            "title": f"T-{task_id} · Fix login redirect",
            "body": "Needs your input.\nWebsite",
        }
    ]


def test_it_tells_of_the_title_and_name_as_they_are_when_it_is_sent(app: App) -> None:
    task_id = app.session()
    app.client.patch(f"/api/tasks/{task_id}", json={"title": "A new title"})
    app.client.patch(f"/api/projects/{app.project['id']}", json={"name": "A new name"})

    app.host.report(task_id, "ready", long_ago())

    app.wait_for_told([(task_id, "ready")])
    [message] = app.messages()
    assert (message["task_title"], message["project_name"]) == ("A new title", "A new name")


@pytest.mark.parametrize("character", ["a", "é", "\x01", "🚀"])
def test_a_very_long_title_and_name_are_shortened_to_fit_a_push(app: App, character: str) -> None:
    project = make_project(app.client, app.tmp_path, character * 10_000)
    task_id = app.task(character * 10_000, project)
    app.host.open(task_id)

    app.host.report(task_id, "needs_input", long_ago())

    app.wait_for_told([(task_id, "needs_input")])
    [(_, payload)] = app.sender.sent
    assert len(payload) <= MAX_PAYLOAD_BYTES
    message = json.loads(payload)
    for text in (message["task_title"], message["project_name"]):
        assert text.endswith("…")
        assert len(text) >= 50
        assert set(text[:-1]) == {character}


def test_every_enabled_browser_is_told_of_sessions_of_every_project(app: App) -> None:
    register(app.client, OTHER_ADDRESS)
    other = make_project(app.client, app.tmp_path, "Another")
    first, second = app.task(), app.task("Another Task", other)
    app.host.open(first)
    app.host.open(second)

    app.host.report(first, "ready", long_ago())
    for endpoint in (ADDRESS, OTHER_ADDRESS):  # each is sent to by itself, in no fixed order
        app.wait_for_told([(first, "ready")], endpoint)
    app.host.report(second, "needs_input", long_ago())

    for endpoint in (ADDRESS, OTHER_ADDRESS):
        app.wait_for_told([(first, "ready"), (second, "needs_input")], endpoint)
    assert [m["project_name"] for m in app.messages()] == ["Website", "Another"]


def test_each_task_has_a_topic_of_its_own_and_a_test_has_none(app: App) -> None:
    first, second = app.session("one"), app.session("two")
    told = []
    for task_id, state in [(first, "needs_input"), (second, "needs_input"), (first, "ready")]:
        app.host.report(task_id, state, long_ago())
        told.append((task_id, state))
        app.wait_for_told(told)
    send_test(app.client)

    one, two, one_again, test = app.sender.topics
    assert one == one_again != two
    assert test is None
    for topic in (one, two):
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,32}", topic)


def test_a_move_between_needs_input_and_ready_notifies_again(app: App) -> None:
    task_id = app.session()
    told = []
    for number, state in enumerate(["needs_input", "ready", "needs_input"]):
        app.host.report(task_id, state, long_ago() + timedelta(seconds=number))
        told.append((task_id, state))
        app.wait_for_told(told)

    app.expect_only(told)


def test_the_same_state_begun_anew_notifies_again(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "ready", long_ago())
    app.wait_for_told([(task_id, "ready")])

    # As after a turn too short for the watch to have seen.
    app.host.report(task_id, "working")
    app.host.report(task_id, "ready", long_ago() + timedelta(seconds=1))

    app.wait_for_told([(task_id, "ready")] * 2)


def test_a_notified_session_that_goes_back_to_work_settles_once(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "needs_input", long_ago())
    app.wait_for_told([(task_id, "needs_input")])

    app.host.report(task_id, "working")

    wait_until(lambda: app.settled())
    app.settle()
    assert app.settled() == [{"kind": "session", "state": "settled", "task_id": task_id}]
    assert app.sender.topics[-1] == f"task{task_id:012}"


def test_a_notified_session_that_ends_settles(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "ready", long_ago())
    app.wait_for_told([(task_id, "ready")])

    app.host.end(task_id)

    wait_until(lambda: app.settled())
    assert app.settled()[0]["task_id"] == task_id


def test_a_move_between_needs_input_and_ready_does_not_settle(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "needs_input", long_ago())
    app.wait_for_told([(task_id, "needs_input")])
    app.host.report(task_id, "ready", long_ago() + timedelta(seconds=1))
    app.wait_for_told([(task_id, "needs_input"), (task_id, "ready")])

    app.expect_only([(task_id, "needs_input"), (task_id, "ready")])

    assert app.settled() == []


def test_working_sends_nothing(app: App) -> None:
    task_id = app.session()

    app.host.report(task_id, "working", long_ago())

    app.expect_only([])


def test_a_session_that_reports_nothing_sends_nothing(app: App) -> None:
    app.session()

    app.expect_only([])


def test_a_further_prompt_while_still_needing_input_sends_nothing_new(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "needs_input", long_ago())
    app.wait_for_told([(task_id, "needs_input")])

    app.host.report(task_id, "needs_input")  # the time it began stays, as with a real one

    app.expect_only([(task_id, "needs_input")])


def test_nothing_is_sent_before_the_state_has_held_for_the_delay(app: App) -> None:
    task_id = app.session()

    nearly = datetime.now(UTC) - timedelta(seconds=LONG_DELAY_SECONDS - 60)
    app.host.report(task_id, "needs_input", nearly)

    app.expect_only([])


def test_a_state_is_sent_once_it_has_held_for_the_delay(brief: App) -> None:
    task_id = brief.session()
    began = time.monotonic()

    brief.host.report(task_id, "needs_input")  # nothing changes from here on

    brief.wait_for_told([(task_id, "needs_input")])
    # A little less than the delay, as the two clocks read may differ by a hair.
    assert time.monotonic() - began >= SHORT_DELAY_SECONDS - 0.05


def test_a_session_that_ends_before_the_delay_is_over_sends_nothing(brief: App) -> None:
    task_id = brief.session()
    brief.host.report(task_id, "needs_input")
    wait_for_looks(brief.host)

    brief.host.end(task_id)
    wait_out_the_delay()

    brief.expect_only([])


def test_a_session_that_goes_back_to_work_before_the_delay_is_over_sends_nothing(
    brief: App,
) -> None:
    task_id = brief.session()
    brief.host.report(task_id, "ready")
    wait_for_looks(brief.host)

    brief.host.report(task_id, "working")
    wait_out_the_delay()

    brief.expect_only([])


def test_only_the_state_moved_on_to_is_sent_if_the_first_did_not_last(brief: App) -> None:
    task_id = brief.session()
    brief.host.report(task_id, "needs_input")
    wait_for_looks(brief.host)

    brief.host.report(task_id, "ready")

    brief.wait_for_told([(task_id, "ready")])
    brief.expect_only([(task_id, "ready")])


def test_a_wait_that_ends_while_the_watch_is_held_up_sends_nothing(brief: App) -> None:
    task_id = brief.session()
    held_up = threading.Event()

    def hold_up() -> None:
        # The watch asks again before storing the conversation, and is kept at it for longer
        # than the delay, by the end of which the Session is over.
        wait_out_the_delay()
        brief.host.end(task_id)
        held_up.set()

    def look() -> None:
        brief.host.report(task_id, "needs_input")
        brief.host.report_conversation(task_id, "a-conversation")  # to be stored
        brief.host.during_listing = hold_up

    brief.host.during_listing = look
    assert held_up.wait(timeout=10)

    brief.expect_only([])


@pytest.mark.parametrize("held_long", [True, False], ids=["for long", "for a moment"])
def test_what_is_waiting_at_startup_sends_nothing(
    tmp_path: Path,
    session_host: FakeSessionHost,
    push_sender: FakePushSender,
    held_long: bool,
) -> None:
    session_host.open(1)  # the first Task there will be
    session_host.open(2)
    began = long_ago() if held_long else datetime.now(UTC)
    session_host.report(1, "needs_input", began)
    session_host.report(2, "ready", began)

    with running(tmp_path, session_host, push_sender, SHORT_DELAY_SECONDS) as client:
        app = App(client, session_host, push_sender, tmp_path)
        assert [app.task(), app.task()] == [1, 2]
        register(client)
        wait_for_looks(session_host)
        wait_out_the_delay()

        app.expect_only([])


def test_a_session_waiting_at_startup_that_goes_to_work_does_not_settle(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> None:
    session_host.open(1)
    session_host.report(1, "needs_input", long_ago())

    with running(tmp_path, session_host, push_sender) as client:
        app = App(client, session_host, push_sender, tmp_path)
        assert app.task() == 1
        register(client)
        wait_for_looks(session_host)

        session_host.report(1, "working")

        app.expect_only([])
        assert app.settled() == []


def test_what_is_waiting_at_the_first_successful_look_sends_nothing(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> None:
    session_host.listing_failure = "tmux did not answer"
    with running(tmp_path, session_host, push_sender) as client:
        app = App(client, session_host, push_sender, tmp_path)
        register(client)
        task_id = app.session()
        session_host.report(task_id, "needs_input", long_ago())
        wait_for_looks(session_host)

        session_host.listing_failure = None

        app.expect_only([])


def test_a_restart_sends_nothing_again(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> None:
    with running(tmp_path, session_host, push_sender) as client:
        app = App(client, session_host, push_sender, tmp_path)
        register(client)
        wait_for_looks(session_host)
        task_id = app.session()
        session_host.report(task_id, "ready", long_ago())
        app.wait_for_told([(task_id, "ready")])

    with running(tmp_path, session_host, push_sender) as client:
        app.client = client
        wait_for_looks(session_host)

        app.expect_only([(task_id, "ready")])


def test_nothing_is_sent_again_after_the_host_was_unqueryable(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "needs_input", long_ago())
    app.wait_for_told([(task_id, "needs_input")])

    app.host.listing_failure = "tmux did not answer"
    wait_for_looks(app.host)
    app.host.listing_failure = None

    app.expect_only([(task_id, "needs_input")])


def test_a_state_begun_while_the_host_was_unqueryable_is_sent_once_it_answers(app: App) -> None:
    task_id = app.session()
    wait_for_looks(app.host)
    app.host.listing_failure = "tmux did not answer"
    app.host.report(task_id, "ready", long_ago())
    app.settle()
    assert app.told() == []

    app.host.listing_failure = None

    app.wait_for_told([(task_id, "ready")])


def test_a_session_of_no_task_on_the_board_sends_nothing(app: App) -> None:
    app.host.open(999)

    app.host.report(999, "ready", long_ago())

    app.expect_only([])


def test_a_browser_enabled_later_is_not_told_of_what_was_already_announced(app: App) -> None:
    task_id = app.session()
    app.host.report(task_id, "ready", long_ago())
    app.wait_for_told([(task_id, "ready")])

    register(app.client, OTHER_ADDRESS)

    app.expect_only([(task_id, "ready")])
    assert (task_id, "ready") not in app.told(OTHER_ADDRESS)


def test_a_disabled_browser_is_sent_nothing_more(app: App) -> None:
    register(app.client, OTHER_ADDRESS)
    app.client.request("DELETE", "/api/web-push/subscriptions", json={"endpoint": OTHER_ADDRESS})
    task_id = app.session()

    app.host.report(task_id, "ready", long_ago())

    app.expect_only([(task_id, "ready")])
    assert OTHER_ADDRESS not in app.sender.attempts


def test_a_failed_send_is_logged_not_retried_and_keeps_no_other_browser_waiting(
    app: App, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="cdeck")
    register(app.client, OTHER_ADDRESS)
    app.sender.failing.add(ADDRESS)
    task_id = app.session()

    app.host.report(task_id, "needs_input", long_ago())

    app.wait_for_told([(task_id, "needs_input")], OTHER_ADDRESS)
    app.settle()
    assert app.sender.attempts.count(ADDRESS) == 1
    assert "Could not send a web push" in caplog.text
    assert SECRET not in caplog.text
    app.sender.failing.clear()
    assert send_test(app.client).status_code == 204  # it is still enabled


def test_a_sender_that_crashes_keeps_no_other_browser_from_being_told(
    app: App, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    register(app.client, OTHER_ADDRESS)
    send = app.sender.send

    def crashing(target, *args) -> None:
        if target.endpoint == ADDRESS:
            raise RuntimeError("boom")
        send(target, *args)

    monkeypatch.setattr(app.sender, "send", crashing)
    task_id = app.session()

    app.host.report(task_id, "ready", long_ago())

    app.wait_for_told([(task_id, "ready")], OTHER_ADDRESS)
    app.settle()
    assert "Could not send a web push" in caplog.text
    assert SECRET not in caplog.text


def test_a_subscription_reported_gone_is_removed(app: App) -> None:
    register(app.client, OTHER_ADDRESS)
    app.sender.gone.add(ADDRESS)
    task_id = app.session()

    app.host.report(task_id, "ready", long_ago())

    app.wait_for_told([(task_id, "ready")], OTHER_ADDRESS)
    app.settle()
    assert send_test(app.client).json()["reason"] == UNKNOWN
    assert send_test(app.client, OTHER_ADDRESS).status_code == 204


@pytest.mark.heavy
def test_a_slow_push_service_delays_neither_the_watch_nor_the_event_stream_nor_others(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> None:
    release = push_sender.held[ADDRESS] = threading.Event()
    app = create_app(
        make_settings(tmp_path, notification_delay_seconds=LONG_DELAY_SECONDS),
        github=FakeGitHub(),
        session_host=session_host,
        push_sender=push_sender,
    )
    with served(app) as (_, port), api(port) as http, event_stream(port) as events:
        project = http.post("/projects", json={"name": "p", "working_dir": str(tmp_path)}).json()
        events.expect_message()
        tasks = f"/projects/{project['id']}/tasks"
        task_id = http.post(tasks, json={"title": "a"}).json()["id"]
        events.expect_message()
        for endpoint in (ADDRESS, OTHER_ADDRESS):
            body = {"endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"}}
            assert http.put("/web-push/subscriptions", json=body).status_code == 204
        wait_for_looks(session_host)
        try:
            session_host.open(task_id)
            events.expect_message()
            told = []
            for number, state in enumerate(["needs_input", "ready"]):
                session_host.report(task_id, state, long_ago() + timedelta(seconds=number))
                told.append(state)

                events.expect_message()
                wait_until(lambda: len(push_sender.sent) == len(told))

            assert [target.endpoint for target, _ in push_sender.sent] == [OTHER_ADDRESS] * 2
            assert [json.loads(payload)["state"] for _, payload in push_sender.sent] == told
            assert push_sender.attempts.count(ADDRESS) == 1  # still waiting
        finally:
            release.set()
        wait_for_sends()


def wait_for_dispatch() -> None:
    """Wait until every Notification that has fallen due has been handed on to be sent."""
    wait_until(lambda: not any(t.name == "web-push-session" for t in threading.enumerate()))


def test_a_newer_message_waits_for_a_stalled_one_and_takes_the_place_of_those_between(
    app: App,
) -> None:
    register(app.client, OTHER_ADDRESS)
    first, second = app.session("one"), app.session("two")
    release = app.sender.held[ADDRESS] = threading.Event()
    states = ["ready", "needs_input", "ready"]
    try:
        told = []
        for number, state in enumerate(states):
            app.host.report(first, state, long_ago() + timedelta(seconds=number))
            told.append((first, state))
            app.wait_for_told(told, OTHER_ADDRESS)  # the other browser waits for none
            wait_for_dispatch()
        wait_until(lambda: app.sender.attempts.count(ADDRESS) == 1)

        app.host.report(second, "needs_input", long_ago())

        # Nor does another Task: its send to the slow service begins meanwhile.
        wait_until(lambda: app.sender.attempts.count(ADDRESS) == 2)
    finally:
        release.set()
    wait_for_sends()
    assert [state for task_id, state in app.told() if task_id == first] == ["ready", "ready"]
    assert [state for task_id, state in app.told() if task_id == second] == ["needs_input"]
    assert app.sender.attempts.count(ADDRESS) == 3  # the one between was never tried

    # Nothing is left held up.
    app.host.report(first, "needs_input", long_ago() + timedelta(seconds=len(states)))
    wait_until(lambda: app.told()[-1] == (first, "needs_input"))


def test_a_newer_message_is_still_sent_after_a_stalled_one_that_fails(app: App) -> None:
    task_id = app.session()
    release = app.sender.held[ADDRESS] = threading.Event()
    app.sender.failure = "It did not work."
    try:
        app.host.report(task_id, "needs_input", long_ago())
        wait_until(lambda: app.sender.attempts == [ADDRESS])
        app.host.report(task_id, "ready", long_ago() + timedelta(seconds=1))
        wait_for_looks(app.host)
        wait_for_dispatch()
        assert app.sender.attempts == [ADDRESS]
    finally:
        release.set()

    wait_for_sends()

    assert app.sender.attempts == [ADDRESS] * 2


@pytest.mark.parametrize("delay", ["0", "-1", "3600.5", "1e300", "inf", "-inf", "nan"])
def test_a_delay_out_of_range_is_refused(monkeypatch, delay: str) -> None:
    monkeypatch.setenv("CDECK_NOTIFICATION_DELAY_SECONDS", delay)

    with pytest.raises(ValidationError, match="notification_delay_seconds"):
        Settings(_env_file=None)


def test_a_delay_of_an_hour_is_allowed(monkeypatch) -> None:
    monkeypatch.setenv("CDECK_NOTIFICATION_DELAY_SECONDS", "3600")

    assert Settings(_env_file=None).notification_delay_seconds == 3600


def test_with_the_watch_off_no_session_notifies_but_the_test_still_works(
    tmp_path: Path, session_host: FakeSessionHost, push_sender: FakePushSender
) -> None:
    with running(
        tmp_path,
        session_host,
        push_sender,
        SHORT_DELAY_SECONDS,
        session_watch_enabled=False,
    ) as client:
        app = App(client, session_host, push_sender, tmp_path)
        register(client)
        task_id = app.session()
        session_host.report(task_id, "needs_input", long_ago())
        # What else runs as often as a watch would has had time for several rounds.
        pickups = session_host.pickups
        wait_until(lambda: session_host.pickups >= pickups + 5)
        wait_for_sends()
        assert push_sender.attempts == []

        assert send_test(client).status_code == 204

        assert app.messages() == [{"kind": "test"}]


def test_a_state_is_told_of_after_10_seconds_unless_set_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_NOTIFICATION_DELAY_SECONDS", raising=False)

    assert Settings(_env_file=None).notification_delay_seconds == 10

    monkeypatch.setenv("CDECK_NOTIFICATION_DELAY_SECONDS", "2.5")

    assert Settings(_env_file=None).notification_delay_seconds == 2.5


def test_the_title_names_the_task_by_its_number_not_its_id(app: App) -> None:
    other = app.task("Another Task")
    task_id = app.task()
    numbers = rotate_numbers(app.client, app.project["id"])
    assert numbers[task_id] == other
    app.host.open(task_id)

    app.host.report(task_id, "needs_input", long_ago())

    app.wait_for_told([(task_id, "needs_input")])
    [message] = app.messages()
    assert message["title"] == f"T-{other} · Fix login redirect"
    assert message["body"] == "Needs your input.\nWebsite"
