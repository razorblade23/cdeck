"""Continue fresh after the Continuation Note is saved, over HTTP: the clear, the prompt to the
fresh conversation, how each of them fails, and sending the Note again.
"""

import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from test_claims import claim, read, session_of
from test_continuation_notes import (
    HAND_BACK,
    HANDOFF,
    REPORT,
    cancel,
    client,
    continue_fresh,
    done,
    look,
    note_texts,
    press,
    pressed,
    progress,
    quick_looks,
    stand_in,
    state,
    task_id,
    typed,
)
from test_conversation_tracking import watching_app
from test_resume import resumed_id
from test_start import started
from test_start_comments import linked_task
from test_sync import REPO, make_synced_project
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.board import continue_fresh as continue_fresh_module
from cdeck.board import sessions as board_sessions
from cdeck.board.continuation_note import GO_ON, HANDOFF_PROMPT

__all__ = ["client", "quick_looks", "task_id"]  # fixtures

FRESH = f"Task: Answer the bank\n\n{HANDOFF}\n\n{GO_ON}"


def send_note(client: TestClient, task_id: int, **options: object) -> Response:
    return client.post(f"/api/tasks/{task_id}/continue-fresh/send-note", **options)


def sent(client: TestClient, task_id: int) -> None:
    response = send_note(client, task_id)
    assert response.status_code == 204, response.text


def hand_off(client: TestClient, host: FakeSessionHost, task: int) -> None:
    """Press, and have the Agent write the handoff, which cdeck saves."""
    pressed(client, task)
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, HANDOFF)
    look(client)


def reaches(client: TestClient, wanted: str) -> dict:
    wait_until(lambda: state(client) == wanted)
    found = progress(client)
    assert found is not None
    return found


def reason(client: TestClient, task: int, wanted: str) -> tuple[str, str]:
    """The code and message of why it came to this state, with its Note saved."""
    found = reaches(client, wanted)
    [note] = client.get(f"/api/tasks/{task}/notes").json()
    assert found["note_id"] == note["id"]
    return found["reason"]["code"], found["reason"]["message"]


def before_the_look(monkeypatch: pytest.MonkeyPatch, act: Callable[[], object]) -> None:
    """Have this happen once the Note is saved, as the next prompt is put together."""
    build = board_sessions.prompt_of_start

    def built(*args: object) -> str:
        act()
        return build(*args)

    monkeypatch.setattr(board_sessions, "prompt_of_start", built)


def test_it_clears_and_sends_the_task_and_the_note_to_the_fresh_conversation(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.when_typed = None
    hand_off(client, session_host, task_id)

    wait_until(lambda: len(typed(session_host, task_id)) == 2)
    assert state(client) == "clearing"
    assert continue_fresh(client)["refusal"] == {
        "code": "under_way",
        "message": "cdeck is continuing this Session fresh already.",
    }
    assert press(client, task_id).json()["reason"] == "under_way"
    assert cancel(client, task_id).status_code == 204  # too late to change anything
    time.sleep(0.05)  # and nothing is sent to the conversation that was there
    assert state(client) == "clearing"
    assert len(typed(session_host, task_id)) == 2

    session_host.report_conversation(task_id, None)
    wait_until(lambda: len(typed(session_host, task_id)) == 3)
    assert state(client) == "sending_note"
    assert [(p.text, p.stash_keys) for p in session_host.typed_prompts[task_id]] == [
        (HANDOFF_PROMPT, ("C-s",)),
        ("/clear", ("C-s",)),
        (FRESH, ("C-s",)),
    ]

    pasted = f'\n\n<pasted_content id="9a">\n{FRESH}\n</pasted_content id="9a">\n'
    session_host.begin_turn(task_id, pasted)
    session_host.report_conversation(task_id, "fresh")
    [note] = client.get(f"/api/tasks/{task_id}/notes").json()
    assert reaches(client, "done") == {"state": "done", "reason": None, "note_id": note["id"]}
    assert len(typed(session_host, task_id)) == 3


def test_the_fresh_prompt_says_what_is_to_be_done_with_the_note() -> None:
    assert "cleared" in GO_ON
    assert "background" in GO_ON
    assert "results will arrive here" in GO_ON


def test_a_linked_tasks_issue_and_comments_are_sent_as_a_start_sends_them(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    task = linked_task(client, github, project, body="Stack\r\ntrace.")["id"]
    github.comment(REPO, 7, "Seen on Windows too.\r\nTwice.")
    started(client, task)
    start_prompt = session_host.launches[-1].conversation.prompt
    session_host.report_conversation(task, "first")
    session_host.report(task, "ready")
    session_host.when_typed = stand_in(session_host)

    hand_off(client, session_host, task)
    done(client)

    fresh = typed(session_host, task)[-1]
    assert fresh == f"{start_prompt}\n\n{HANDOFF}\n\n{GO_ON}".replace("\r\n", "\n")
    assert "> Seen on Windows too.\n> Twice." in fresh


def test_the_session_keeps_its_claims_and_resume_continues_the_fresh_conversation(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    other = make_task(client, client.get(f"/api/tasks/{task_id}").json()["project_id"])["id"]
    assert claim(client, other, task_id).status_code == 200

    hand_off(client, session_host, task_id)
    done(client)

    assert read(client, other)["claim"]["holder_task_id"] == task_id
    assert claim(client, other, task_id).status_code == 200  # which it holds already
    wait_until(lambda: client.get(f"/api/tasks/{task_id}").json()["has_conversation"])
    assert client.post(f"/api/tasks/{task_id}/stop").status_code == 200
    assert resumed_id(client, session_host, task_id) == "fresh-1"


def own_prompt(host: FakeSessionHost, task: int) -> None:
    host.save_prompt(task, "wait, one more thing")


def turn_again(host: FakeSessionHost, task: int) -> None:
    host.report_main_turn(task, False)


def needs_you(host: FakeSessionHost, task: int) -> None:
    host.report(task, "needs_input")


@pytest.mark.parametrize(
    ("meanwhile", "code"),
    [(own_prompt, "other_prompt"), (turn_again, "mid_turn"), (needs_you, "needs_input")],
)
def test_it_looks_again_before_it_clears(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    meanwhile: Callable[[FakeSessionHost, int], None],
    code: str,
) -> None:
    before_the_look(monkeypatch, lambda: meanwhile(session_host, task_id))

    hand_off(client, session_host, task_id)

    found, message = reason(client, task_id, "stopped")
    assert found == code
    assert message.startswith(
        "The Continuation Note is saved, but the conversation was not cleared"
    )
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


@pytest.mark.parametrize("report", [REPORT, HAND_BACK])
def test_background_work_that_ended_during_the_handoff_and_reports_after_it_keeps_the_conversation(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    report: str,
) -> None:
    # Claude Code sends the report a moment after the turn, when the Note may be saved already.
    monkeypatch.setattr(continue_fresh_module, "SETTLE_SECONDS", 30)

    hand_off(client, session_host, task_id)
    assert (progress(client) or {})["note_id"] is not None
    session_host.begin_turn(task_id, report)

    found, message = reason(client, task_id, "stopped")
    assert found == "out_of_date"
    assert "Press again" in message
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_a_cancel_while_the_session_settles_keeps_the_conversation(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(continue_fresh_module, "SETTLE_SECONDS", 0.1)

    hand_off(client, session_host, task_id)
    cancel(client, task_id)

    assert reason(client, task_id, "stopped")[0] == "cancelled"
    time.sleep(0.2)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_a_cancel_after_the_note_and_before_the_clear_keeps_the_conversation(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before_the_look(monkeypatch, lambda: cancel(client, task_id))

    hand_off(client, session_host, task_id)

    assert reason(client, task_id, "stopped") == (
        "cancelled",
        "Cancelled. The Continuation Note is saved, but the conversation was not cleared.",
    )
    time.sleep(0.05)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_a_prompt_that_cannot_be_put_together_leaves_the_conversation_alone(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail() -> None:
        raise RuntimeError("boom")

    before_the_look(monkeypatch, fail)

    hand_off(client, session_host, task_id)

    assert reason(client, task_id, "stopped")[0] == "cdeck_failed"
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_a_clear_that_cannot_be_typed_stops_it_with_the_reason(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def stashed() -> None:
        session_host.typing_failure = "You have a stashed draft."

    before_the_look(monkeypatch, stashed)

    hand_off(client, session_host, task_id)

    assert reason(client, task_id, "stopped") == (
        "clear_not_typed",
        "The Continuation Note is saved, but the conversation was not cleared. "
        "You have a stashed draft.",
    )
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_a_conversation_that_does_not_clear_in_time_is_a_failure(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(continue_fresh_module, "CLEAR_SECONDS", 0.05)
    session_host.when_typed = None

    hand_off(client, session_host, task_id)

    code, message = reason(client, task_id, "stopped")
    assert code == "not_cleared"
    assert "didn't clear in time" in message and "Terminal" in message
    assert typed(session_host, task_id) == [HANDOFF_PROMPT, "/clear"]


@pytest.mark.parametrize("at", ["before_the_clear", "clearing", "sending_note"])
def test_it_ends_with_its_session(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
) -> None:
    session_host.when_typed = None
    if at == "before_the_clear":
        before_the_look(monkeypatch, lambda: session_host.end(task_id))
    hand_off(client, session_host, task_id)
    if at != "before_the_clear":
        wait_until(lambda: len(typed(session_host, task_id)) == 2)
        if at == "sending_note":
            session_host.report_conversation(task_id, None)
            wait_until(lambda: len(typed(session_host, task_id)) == 3)
        session_host.end(task_id)

    pressed_ones = client.app.state.continue_freshes
    wait_until(lambda: not any(thread.is_alive() for thread in pressed_ones._threads))
    session_host.open(task_id)
    assert continue_fresh(client)["progress"] is None
    expected = {"before_the_clear": 1, "clearing": 2, "sending_note": 3}[at]
    assert len(typed(session_host, task_id)) == expected


def failing_after_the_clear(host: FakeSessionHost, then: Callable[[int], object]) -> None:
    """The conversation clears, and then this happens before the next prompt is typed."""

    def react(task: int, text: str) -> None:
        if text == "/clear":
            host.report_conversation(task, None)
            then(task)

    host.when_typed = react


def not_delivered(
    client: TestClient, host: FakeSessionHost, task: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Have the prompt with the Note typed, but never reported as sent."""
    monkeypatch.setattr(continue_fresh_module, "SENT_SECONDS", 0.05)
    failing_after_the_clear(host, lambda _: None)
    hand_off(client, host, task)
    assert reason(client, task, "note_not_sent")[0] == "not_confirmed"


def test_a_prompt_that_cannot_be_typed_after_the_clear_is_not_sent(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    def stashed(_: int) -> None:
        session_host.typing_failure = "You have a stashed draft."

    failing_after_the_clear(session_host, stashed)

    hand_off(client, session_host, task_id)

    assert reason(client, task_id, "note_not_sent") == (
        "prompt_not_typed",
        "The conversation was cleared, but the Continuation Note wasn't sent. "
        "You have a stashed draft.",
    )
    assert continue_fresh(client)["available"] is False
    assert continue_fresh(client)["refusal"]["code"] == "note_not_sent"
    assert press(client, task_id).json()["reason"] == "note_not_sent"


def test_nothing_is_typed_after_the_clear_while_the_agent_needs_you(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    failing_after_the_clear(session_host, lambda task: session_host.report(task, "needs_input"))

    hand_off(client, session_host, task_id)

    assert reason(client, task_id, "note_not_sent")[0] == "needs_input"
    assert typed(session_host, task_id) == [HANDOFF_PROMPT, "/clear"]
    refused = send_note(client, task_id)
    assert (refused.status_code, refused.json()["reason"]) == (409, "needs_input")


def test_the_time_does_not_run_while_a_report_of_background_work_has_its_turn(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(continue_fresh_module, "SENT_SECONDS", 0.1)
    failing_after_the_clear(session_host, lambda task: session_host.begin_turn(task, REPORT))
    hand_off(client, session_host, task_id)
    wait_until(lambda: len(typed(session_host, task_id)) == 3)  # where the Agent queues it

    time.sleep(0.3)  # several times what it has
    assert state(client) == "sending_note"

    session_host.end_turn(task_id, "The subagent is done.")
    session_host.begin_turn(task_id, typed(session_host, task_id)[-1])
    reaches(client, "done")


def test_sending_the_note_again_sends_the_newest_one_alone(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    monkeypatch.setattr(continue_fresh_module, "SENT_SECONDS", 10)
    newer = "# Continuation Note\n\nWritten since."
    agent = {"X-Cdeck-Author": "agent", "X-Cdeck-Session": str(task_id)}
    notes = f"/api/tasks/{task_id}/notes"
    client.post(notes, json={"text": newer}, headers=agent)
    client.post(notes, json={"text": "Just a Note."}, headers=agent)
    client.post(notes, json={"text": "# Continuation Note\n\nMy own."})
    session_host.when_typed = stand_in(session_host)

    sent(client, task_id)

    done(client)
    assert typed(session_host, task_id)[3:] == [f"Task: Answer the bank\n\n{newer}\n\n{GO_ON}"]
    assert send_note(client, task_id).json()["reason"] == "nothing_to_send"


def test_a_note_is_not_sent_again_while_the_agent_is_at_work(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    session_host.report_main_turn(task_id, False)

    refused = send_note(client, task_id)

    assert (refused.status_code, refused.json()["reason"]) == (409, "mid_turn")
    assert continue_fresh(client)["refusal"]["code"] == "mid_turn"
    assert state(client) == "note_not_sent"
    assert len(typed(session_host, task_id)) == 3


def test_a_prompt_of_your_own_takes_the_offer_away(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    look(client)
    assert state(client) == "note_not_sent"

    session_host.begin_turn(task_id, "never mind, do this")
    look(client)

    assert progress(client) is None
    assert send_note(client, task_id).json()["reason"] == "nothing_to_send"


def test_a_note_that_turns_out_to_have_been_sent_is_done(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)

    session_host.begin_turn(task_id, typed(session_host, task_id)[-1])
    look(client)

    assert state(client) == "done"


def test_a_report_of_background_work_that_came_first_keeps_the_offer(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    def report_then_stash(task: int) -> None:
        session_host.begin_turn(task, REPORT)
        session_host.end_turn(task, "The subagent is done.")
        session_host.typing_failure = "You have a stashed draft."

    failing_after_the_clear(session_host, report_then_stash)
    hand_off(client, session_host, task_id)
    reaches(client, "note_not_sent")
    # The report came after the clear and before the prompt could be typed.
    look(client)

    assert state(client) == "note_not_sent"


def test_a_task_without_a_continuation_note_left_has_nothing_to_send(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    [note] = client.get(f"/api/tasks/{task_id}/notes").json()
    assert client.delete(f"/api/notes/{note['id']}").status_code == 204

    refused = send_note(client, task_id)

    assert (refused.status_code, refused.json()["reason"]) == (409, "no_note")
    assert state(client) == "note_not_sent"


def test_an_agent_may_not_send_the_note(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)

    refused = send_note(client, task_id, headers=session_of(task_id))

    assert (refused.status_code, refused.json()["reason"]) == (403, "agent_forbidden")
    assert len(typed(session_host, task_id)) == 3


@pytest.mark.parametrize("at", ["before_the_clear", "clearing"])
def test_after_a_restart_nothing_more_is_typed(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
) -> None:
    with watching_app(tmp_path, github, session_host) as client:
        (tmp_path / "work").mkdir()
        body = {"name": "Work", "working_dir": str(tmp_path / "work")}
        task = make_task(client, client.post("/api/projects", json=body).json()["id"])["id"]
        started(client, task)
        session_host.report_conversation(task, "first")
        session_host.report(task, "ready")
        if at == "before_the_clear":
            stopping = client.app.state.stopping
            before_the_look(monkeypatch, lambda: stopping.wait(5))
        hand_off(client, session_host, task)
        if at == "clearing":
            wait_until(lambda: len(typed(session_host, task)) == 2)

    with watching_app(tmp_path, github, session_host) as client:
        session_host.report_conversation(task, None)
        look(client)
        time.sleep(0.05)

        assert continue_fresh(client)["progress"] is None
        assert len(typed(session_host, task)) == (1 if at == "before_the_clear" else 2)
        assert note_texts(client, task) == [HANDOFF]
