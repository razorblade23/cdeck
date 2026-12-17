"""Handoff notes condensed from the exchanges of ended Sessions: the written note that replaces
the excerpt.
"""

# ruff: noqa: F811 (the fixtures imported from another test module are named as parameters)

import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty
from threading import Event

import pytest
from fake_condenser import FakeCondenser
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session
from task_ids import forget_the_task_sequence
from test_conversation_tracking import watching_app
from test_events import QUIET_SECONDS, api, event_stream, make_settings
from test_handoff_notes import noted, read_note
from test_handoff_pickup import (
    client,  # noqa: F401 (a fixture)
    ended_with,
    looked_again,
    minutes_from_now,
    new_task,
    note_text,
    picked_up,
    port,  # noqa: F401 (a fixture)
    served_task,
)
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.agents.registry import CLAUDE_CODE, CODEX, claude_code_agent, codex_agent
from cdeck.board.models import Task
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_errors import CondensingUnfinished, SessionHostError
from cdeck.session_host import Exchange

WRITTEN = "The parser is done.\nNext: wire it up."


def test_the_written_note_replaces_the_excerpt(
    client: TestClient, session_host: FakeSessionHost, condenser: FakeCondenser, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)
    condenser.condensing = lambda exchange: WRITTEN
    finished_at = minutes_from_now(-7)

    ended_with(session_host, task["id"], "a long reply", finished_at)

    note = read_note(client, task["id"])
    assert note == {"text": WRITTEN, "is_excerpt": False, "by_user": False, "at": note["at"]}
    assert datetime.fromisoformat(note["at"]) == finished_at
    [(exchange, _)] = condenser.condense_calls
    assert (exchange.prompt, exchange.reply) == ("go on", "a long reply")


def fails(exchange: Exchange) -> str:
    raise SessionHostError("Claude Code exited with status 1.")


def breaks(exchange: Exchange) -> str:
    raise RuntimeError("something nobody foresaw")


@pytest.mark.parametrize("call", [fails, breaks], ids=["failed", "broke"])
def test_a_failed_call_leaves_the_excerpt_and_is_not_retried(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    call: Callable[[Exchange], str],
) -> None:
    task = new_task(client, tmp_path)
    condenser.condensing = call

    ended_with(session_host, task["id"], "half way")
    looked_again(session_host)

    note = read_note(client, task["id"])
    assert (note["text"], note["is_excerpt"]) == ("half way", True)
    assert len(condenser.condense_calls) == 1


@pytest.mark.parametrize("call", ["succeeds", "fails"])
def test_an_exchange_that_cannot_be_discarded_is_not_condensed_again(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    call: str,
) -> None:
    task = new_task(client, tmp_path)
    if call == "succeeds":
        condenser.condensing = lambda exchange: WRITTEN
    session_host.undiscardable.add(task["id"])
    session_host.leave_exchange(task["id"], "half way")

    wait_until(lambda: condenser.condense_calls)
    looked_again(session_host)
    assert len(condenser.condense_calls) == 1

    session_host.undiscardable.clear()
    picked_up(session_host)
    assert len(condenser.condense_calls) == 1


def test_with_the_call_off_the_excerpt_stays_and_no_model_is_asked(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, condenser: FakeCondenser
) -> None:
    condenser.condensing = lambda exchange: WRITTEN
    with watching_app(tmp_path, github, session_host, condenser, handoff_summary=False) as client:
        task = new_task(client, tmp_path)

        ended_with(session_host, task["id"], "half way")

        note = read_note(client, task["id"])
        assert (note["text"], note["is_excerpt"]) == ("half way", True)
        assert condenser.condense_calls == []


@pytest.mark.parametrize("model", ["haiku", "sonnet"])
def test_the_model_asked_for_is_the_one_set(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    model: str,
) -> None:
    with watching_app(tmp_path, github, session_host, condenser, handoff_model=model) as client:
        ended_with(session_host, new_task(client, tmp_path)["id"], "half way")

    [(_, asked)] = condenser.condense_calls
    assert asked == model


def test_exchanges_are_condensed_by_haiku_unless_set_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_HANDOFF_SUMMARY", raising=False)
    monkeypatch.delenv("CDECK_HANDOFF_MODEL", raising=False)

    settings = Settings(_env_file=None)

    assert (settings.handoff_summary, settings.handoff_model) == (True, "haiku")


def test_codex_exchanges_are_condensed_by_gpt_6_luna_unless_set_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_CODEX_HANDOFF_MODEL", raising=False)
    assert Settings(_env_file=None).codex_handoff_model == "gpt-6-luna"

    monkeypatch.setenv("CDECK_CODEX_HANDOFF_MODEL", "gpt-6-mini")
    assert Settings(_env_file=None).codex_handoff_model == "gpt-6-mini"


def codex_app(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    condensers: dict[str, FakeCondenser],
    **changes: object,
) -> TestClient:
    """The app with both Agents, each with the condenser of this key."""
    settings = make_settings(tmp_path, allowed_hosts="testserver", **changes)
    agents = {
        CLAUDE_CODE: claude_code_agent(settings, installed=True, condenser=condensers[CLAUDE_CODE]),
        CODEX: codex_agent(settings, installed=True, condenser=condensers[CODEX]),
    }
    return TestClient(create_app(settings, github=github, session_host=session_host, agents=agents))


def codex_task(client: TestClient, tmp_path: Path) -> dict:
    task = new_task(client, tmp_path)
    with Session(client.app.state.engine) as db:
        db.get(Task, task["id"]).agent = CODEX
        db.commit()
    return task


def test_a_codex_sessions_note_is_condensed_by_the_codex_condenser_and_its_model(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    condensers = {CLAUDE_CODE: FakeCondenser(), CODEX: FakeCondenser()}
    condensers[CODEX].condensing = lambda exchange: WRITTEN
    with codex_app(tmp_path, github, session_host, condensers) as client:
        task = codex_task(client, tmp_path)

        ended_with(session_host, task["id"], "a long reply")

        note = read_note(client, task["id"])
        assert (note["text"], note["is_excerpt"]) == (WRITTEN, False)
    assert condensers[CLAUDE_CODE].condense_calls == []
    [(exchange, model)] = condensers[CODEX].condense_calls
    assert (exchange.reply, model) == ("a long reply", "gpt-6-luna")


def test_a_claude_code_sessions_note_is_still_condensed_by_claude_code(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    condensers = {CLAUDE_CODE: FakeCondenser(), CODEX: FakeCondenser()}
    with codex_app(
        tmp_path,
        github,
        session_host,
        condensers,
        handoff_model="sonnet",
        codex_handoff_model="gpt-6-mini",
    ) as client:
        ended_with(session_host, new_task(client, tmp_path)["id"], "half way")

    assert [model for _, model in condensers[CLAUDE_CODE].condense_calls] == ["sonnet"]
    assert condensers[CODEX].condense_calls == []


def test_the_codex_model_is_the_one_set(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    condensers = {CLAUDE_CODE: FakeCondenser(), CODEX: FakeCondenser()}
    with codex_app(
        tmp_path, github, session_host, condensers, codex_handoff_model="gpt-6-mini"
    ) as client:
        ended_with(session_host, codex_task(client, tmp_path)["id"], "half way")

    assert [model for _, model in condensers[CODEX].condense_calls] == ["gpt-6-mini"]


def test_with_the_call_off_a_codex_session_keeps_its_excerpt(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    condensers = {CLAUDE_CODE: FakeCondenser(), CODEX: FakeCondenser()}
    with codex_app(tmp_path, github, session_host, condensers, handoff_summary=False) as client:
        task = codex_task(client, tmp_path)

        ended_with(session_host, task["id"], "half way")

        note = read_note(client, task["id"])
        assert (note["text"], note["is_excerpt"]) == ("half way", True)
    assert condensers[CODEX].condense_calls == []


def test_an_agent_with_no_condenser_leaves_the_excerpt(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    settings = make_settings(tmp_path, allowed_hosts="testserver")
    agents = {
        CLAUDE_CODE: claude_code_agent(settings, installed=True, condenser=FakeCondenser()),
        CODEX: codex_agent(settings, installed=True, condenser=None),
    }
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        task = codex_task(client, tmp_path)

        ended_with(session_host, task["id"], "half way")

        note = read_note(client, task["id"])
        assert (note["text"], note["is_excerpt"]) == ("half way", True)


def test_the_settings_are_read_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("CDECK_HANDOFF_SUMMARY", "false")
    monkeypatch.setenv("CDECK_HANDOFF_MODEL", "sonnet")

    settings = Settings(_env_file=None)

    assert (settings.handoff_summary, settings.handoff_model) == (False, "sonnet")


class HeldCall:
    """A condensing call that stays in progress until the test lets it end."""

    def __init__(self, error: Exception | None = None) -> None:
        self.began = Event()
        self.release = Event()
        self._error = error

    def __call__(self, exchange: Exchange) -> str:
        self.began.set()
        assert self.release.wait(timeout=30)
        if self._error is not None:
            raise self._error
        return WRITTEN


@pytest.fixture
def held() -> Iterator[HeldCall]:
    call = HeldCall()
    try:
        yield call
    finally:
        call.release.set()


def condensing_in_progress(
    host: FakeSessionHost,
    condenser: FakeCondenser,
    task_id: int,
    held: HeldCall,
    reply: str = "half way",
    finished_at: datetime | None = None,
) -> None:
    """End a Session of the Task, and wait for the call that condenses its exchange to begin."""
    condenser.condensing = held
    host.open(task_id)
    host.finish_turn(task_id, reply, finished_at=finished_at)
    host.end(task_id)
    assert held.began.wait(timeout=10)


def test_the_excerpt_shows_while_the_call_is_in_progress(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
) -> None:
    task = new_task(client, tmp_path)

    condensing_in_progress(session_host, condenser, task["id"], held)

    note = read_note(client, task["id"])
    assert (note["text"], note["is_excerpt"]) == ("half way", True)
    looked_again(session_host)
    assert len(condenser.condense_calls) == 1
    assert list(session_host.ended_exchanges())  # kept until the call is over

    held.release.set()
    picked_up(session_host)
    assert note_text(client, task["id"]) == WRITTEN


def test_a_call_in_progress_delays_no_other_exchange(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    slow, quick = make_task(client, pid, "slow"), make_task(client, pid, "quick")
    condensing_in_progress(session_host, condenser, slow["id"], held)
    condenser.condensing = lambda exchange: "the quick one"

    session_host.leave_exchange(quick["id"], "half way")

    wait_until(lambda: note_text(client, quick["id"]) == "the quick one")


@pytest.mark.parametrize("edit", ["mine", ""], ids=["edited", "cleared"])
def test_an_edit_made_during_the_call_is_not_replaced(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
    edit: str,
) -> None:
    task = new_task(client, tmp_path)
    condensing_in_progress(session_host, condenser, task["id"], held)
    edited = noted(client, task["id"], edit)["handoff_note"]  # which needs the write lock

    held.release.set()
    picked_up(session_host)

    assert read_note(client, task["id"]) == edited


@pytest.mark.parametrize("edit", ["mine", ""], ids=["edited", "cleared"])
def test_the_written_note_replaces_an_edit_made_before_its_turn_finished(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
    edit: str,
) -> None:
    task = new_task(client, tmp_path)
    noted(client, task["id"], edit)
    condensing_in_progress(session_host, condenser, task["id"], held, finished_at=datetime.now(UTC))

    held.release.set()
    picked_up(session_host)

    note = read_note(client, task["id"])
    assert (note["text"], note["is_excerpt"], note["by_user"]) == (WRITTEN, False, False)


@pytest.mark.parametrize("newer_call", ["succeeds", "fails"])
def test_an_older_sessions_call_that_finishes_late_leaves_the_newer_note(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
    newer_call: str,
) -> None:
    task = new_task(client, tmp_path)
    condensing_in_progress(
        session_host, condenser, task["id"], held, "older", minutes_from_now(-20)
    )
    if newer_call == "succeeds":
        condenser.condensing = lambda exchange: "newer, written"
        expected = "newer, written"
    else:
        condenser.condensing = fails
        expected = "newer"
    session_host.leave_exchange(task["id"], "newer", minutes_from_now(-10))
    wait_until(lambda: len(session_host.ended_exchanges()) == 1)
    assert note_text(client, task["id"]) == expected

    held.release.set()
    picked_up(session_host)

    assert note_text(client, task["id"]) == expected


@pytest.mark.parametrize("later_task", [False, True], ids=["deleted", "id-given-again"])
def test_the_note_of_a_task_deleted_during_the_call_is_applied_to_no_task(
    client: TestClient,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
    later_task: bool,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    kept, gone = make_task(client, pid, "kept"), make_task(client, pid, "gone")
    condensing_in_progress(session_host, condenser, gone["id"], held)
    assert client.delete(f"/api/tasks/{gone['id']}").status_code == 204
    others = [kept["id"]]
    if later_task:
        forget_the_task_sequence(client)
        later = make_task(client, pid, "later")
        assert later["id"] == gone["id"]
        others.append(later["id"])

    held.release.set()
    picked_up(session_host)

    assert [read_note(client, task_id) for task_id in others] == [None] * len(others)


def test_no_model_is_asked_for_a_note_that_could_not_be_saved(
    client: TestClient, session_host: FakeSessionHost, condenser: FakeCondenser, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)
    noted(client, task["id"], "mine")

    session_host.leave_exchange(task["id"], "before the edit", minutes_from_now(-10))
    session_host.leave_exchange(99, "of no Task")
    picked_up(session_host)

    assert condenser.condense_calls == []


@pytest.mark.parametrize("cut_short", ["by-failing", "unfinished"])
def test_an_exchange_whose_call_cdeck_shut_down_during_is_condensed_at_the_next_start(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    cut_short: str,
) -> None:
    # As a call fails whose `claude` is ended along with cdeck.
    held = HeldCall(error=SessionHostError("Claude Code was ended by signal 15."))
    try:
        with watching_app(tmp_path, github, session_host, condenser) as client:
            task = new_task(client, tmp_path)
            condensing_in_progress(session_host, condenser, task["id"], held)
            began_shutting_down = time.monotonic()
        assert time.monotonic() - began_shutting_down < 5  # it did not wait for the call
        if cut_short == "by-failing":
            held.release.set()
            time.sleep(QUIET_SECONDS)  # for whatever is done about the failure
        assert [e.reply for e in session_host.ended_exchanges()] == ["half way"]

        condenser.condensing = lambda exchange: WRITTEN
        with watching_app(tmp_path, github, session_host, condenser) as client:
            picked_up(session_host)

            note = read_note(client, task["id"])
            assert (note["text"], note["is_excerpt"]) == (WRITTEN, False)
    finally:
        held.release.set()


def test_a_call_cut_short_from_outside_is_left_for_the_next_start(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, condenser: FakeCondenser
) -> None:
    def cut_short(exchange: Exchange) -> str:
        raise CondensingUnfinished("The call to Claude Code was ended, with status -15.")

    condenser.condensing = cut_short
    with watching_app(tmp_path, github, session_host, condenser) as client:
        task = new_task(client, tmp_path)
        session_host.leave_exchange(task["id"], "half way")
        wait_until(lambda: condenser.condense_calls)
        looked_again(session_host)

        assert [e.reply for e in session_host.ended_exchanges()] == ["half way"]
        assert len(condenser.condense_calls) == 1
        assert note_text(client, task["id"]) == "half way"

    condenser.condensing = lambda exchange: WRITTEN
    with watching_app(tmp_path, github, session_host, condenser) as client:
        picked_up(session_host)

        assert note_text(client, task["id"]) == WRITTEN


def test_shutting_down_tells_a_call_to_stop_and_waits_for_it_to_end(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, condenser: FakeCondenser
) -> None:
    ended = Event()

    def until_told_to_stop(exchange: Exchange) -> str:
        assert condenser.condense_stop is not None
        assert condenser.condense_stop.wait(timeout=30)
        time.sleep(0.3)  # ending what it runs takes a moment
        ended.set()
        raise CondensingUnfinished("The call to Claude Code was told to stop.")

    condenser.condensing = until_told_to_stop
    with watching_app(tmp_path, github, session_host, condenser) as client:
        session_host.leave_exchange(new_task(client, tmp_path)["id"], "half way")
        wait_until(lambda: condenser.condense_calls)

    assert ended.is_set()
    assert [e.reply for e in session_host.ended_exchanges()] == ["half way"]


@pytest.mark.heavy
def test_a_call_in_progress_holds_up_neither_requests_nor_the_watch(
    port: int,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    tmp_path: Path,
    held: HeldCall,
) -> None:
    condenser.condensing = held
    with api(port) as client:
        task = served_task(client, tmp_path)
        session_host.leave_exchange(task["id"], "half way")
        assert held.began.wait(timeout=10)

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
        assert not held.release.is_set()


@pytest.mark.heavy
@pytest.mark.parametrize("call", ["succeeds", "fails", "superseded"])
def test_a_saved_written_note_is_announced_and_nothing_else_after_the_excerpt(
    port: int, session_host: FakeSessionHost, condenser: FakeCondenser, tmp_path: Path, call: str
) -> None:
    held = HeldCall(error=SessionHostError("No.") if call == "fails" else None)
    condenser.condensing = held
    try:
        with api(port) as client:
            task = served_task(client, tmp_path)
            with event_stream(port) as events:
                session_host.leave_exchange(task["id"], "half way", minutes_from_now(-1))
                events.expect_message()  # the excerpt
                events.expect_quiet()
                if call == "superseded":
                    edit = {"text": "mine"}
                    response = client.put(f"/tasks/{task['id']}/handoff-note", json=edit)
                    assert response.is_success
                    events.expect_message()  # the edit

                held.release.set()
                picked_up(session_host)

                if call == "succeeds":
                    events.expect_message()
                events.expect_quiet()
    finally:
        held.release.set()
