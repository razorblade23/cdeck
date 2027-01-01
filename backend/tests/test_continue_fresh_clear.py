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
from test_start_concurrency import Meanwhile
from test_sync import REPO, make_synced_project
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.board import continue_fresh as continue_fresh_module
from cdeck.board import sessions as board_sessions
from cdeck.board.continuation_note import (
    CAME_IN_SINCE,
    GO_ON,
    HANDOFF_PROMPT,
    MAYBE_MORE,
    UNANSWERED,
)
from cdeck.session_host import SessionHostError, Turn

__all__ = ["client", "quick_looks", "task_id"]  # fixtures

FRESH = f"Task T-1: Answer the bank\n\n{HANDOFF}\n\n{GO_ON}"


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
    assert reaches(client, "clearing")["can_cancel"] is False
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
    found = reaches(client, "done")
    assert (found["reason"], found["note_id"], found["can_cancel"]) == (None, note["id"], False)
    assert (note["category"], note["author"], note["superseded"]) == ("continuation", "agent", None)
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


def a_report(number: int, text: str) -> str:
    return f"## {number}. A report of background work\n\n{text}"


def answered(reply: str) -> str:
    return f"What you had answered by then:\n\n{reply}"


def fresh_prompt_with(*reported: str) -> str:
    since = "\n\n".join([CAME_IN_SINCE, *reported])
    return f"Task T-1: Answer the bank\n\n{HANDOFF}\n\n{since}\n\n{GO_ON}"


def test_reports_after_the_handoff_are_passed_on_once_each_with_what_the_agent_answered(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    session_host.begin_turn(task_id, HAND_BACK)
    session_host.end_turn(task_id, "Noted: done.")
    session_host.begin_turn(task_id, REPORT)
    session_host.save_prompt(task_id, HAND_BACK)  # which the turn under way takes in
    session_host.end_turn(task_id, "Both noted.")

    done(client)

    assert typed(session_host, task_id) == [
        HANDOFF_PROMPT,
        "/clear",
        fresh_prompt_with(
            a_report(1, HAND_BACK),
            answered("Noted: done."),
            a_report(2, REPORT),
            a_report(3, HAND_BACK),
            answered("Both noted."),
        ),
    ]
    assert note_texts(client, task_id) == [HANDOFF]


def test_a_report_taken_into_the_turn_of_the_handoff_is_passed_on_without_the_handoff_again(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.save_prompt(task_id, REPORT)
    session_host.end_turn(task_id, HANDOFF)

    done(client)

    assert typed(session_host, task_id)[-1] == fresh_prompt_with(a_report(1, REPORT))


def test_a_report_from_before_the_handoff_prompt_is_not_passed_on(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, REPORT)
    session_host.end_turn(task_id, "Got it.")
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)

    done(client)

    assert typed(session_host, task_id)[-1] == FRESH


def waiting_for_the_turn(
    client: TestClient, host: FakeSessionHost, task: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Have background work report once the Note is saved, and its turn be under way."""
    before_the_look(monkeypatch, lambda: host.begin_turn(task, REPORT))
    hand_off(client, host, task)
    reaches(client, "ending_turn")


def test_it_waits_for_the_turn_of_a_report_to_end_and_then_goes_on(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting_for_the_turn(client, session_host, task_id, monkeypatch)
    found = progress(client)
    assert found is not None and found["reason"] is None and found["note_id"] is not None
    assert found["can_cancel"] is True
    assert continue_fresh(client)["refusal"]["code"] == "under_way"
    time.sleep(0.05)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]

    session_host.end_turn(task_id, "Got it.")

    done(client)
    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, REPORT),
        answered("Got it."),
    )


def test_it_clears_only_once_the_turn_has_been_over_for_a_moment(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As Claude Code reports what ended meanwhile a moment after the turn.
    monkeypatch.setattr(continue_fresh_module, "SETTLE_SECONDS", 0.5)
    hand_off(client, session_host, task_id)
    time.sleep(0.1)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]

    session_host.begin_turn(task_id, REPORT)
    reaches(client, "ending_turn")
    session_host.end_turn(task_id, "Got it.")
    time.sleep(0.1)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]

    done(client)


def cancels(client: TestClient, host: FakeSessionHost, task: int) -> None:
    assert cancel(client, task).status_code == 204


def sends_a_prompt(client: TestClient, host: FakeSessionHost, task: int) -> None:
    host.save_prompt(task, "wait, one more thing")


def is_asked(client: TestClient, host: FakeSessionHost, task: int) -> None:
    host.report(task, "needs_input")


def begins_another_conversation(client: TestClient, host: FakeSessionHost, task: int) -> None:
    host.end_turn(task, "Got it.")
    host.report_conversation(task, None)


def loses_its_log(client: TestClient, host: FakeSessionHost, task: int) -> None:
    host.forget_turns(task)


def has_an_unreadable_log(client: TestClient, host: FakeSessionHost, task: int) -> None:
    host.turns_failure = SessionHostError("The Session's saved turns are damaged.")


@pytest.mark.parametrize(
    ("meanwhile", "code"),
    [
        (cancels, "cancelled"),
        (sends_a_prompt, "other_prompt"),
        (is_asked, "needs_input"),
        (begins_another_conversation, "other_conversation"),
        (loses_its_log, "cdeck_failed"),
        (has_an_unreadable_log, "cdeck_failed"),
    ],
)
def test_it_can_still_be_stopped_while_it_waits_for_the_turn_to_end(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    meanwhile: Callable[[TestClient, FakeSessionHost, int], None],
    code: str,
) -> None:
    # Long enough for the last of what happens to be there before anything is typed.
    monkeypatch.setattr(continue_fresh_module, "SETTLE_SECONDS", 0.1)
    waiting_for_the_turn(client, session_host, task_id, monkeypatch)

    meanwhile(client, session_host, task_id)

    assert reason(client, task_id, "stopped")[0] == code
    time.sleep(0.05)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


def test_sessions_that_cannot_be_listed_for_a_moment_do_not_stop_the_wait(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting_for_the_turn(client, session_host, task_id, monkeypatch)
    session_host.listing_failure = "tmux is busy"
    time.sleep(0.05)
    session_host.listing_failure = None

    session_host.end_turn(task_id, "Got it.")

    done(client)


def reporting_as_it_clears(
    host: FakeSessionHost, report: Callable[[int], object], before_the_note: Callable[[int], object]
) -> None:
    """Background work reports as `/clear` is typed, which the Agent queues until that turn is
    over: `report` is what comes of that turn, and `before_the_note` what the fresh conversation
    begins with.
    """
    react = stand_in(host)

    def typed_into(task: int, text: str) -> None:
        if text == "/clear":
            host.begin_turn(task, HAND_BACK)
            report(task)
        react(task, text)
        if text == "/clear":
            before_the_note(task)

    host.when_typed = typed_into


def test_a_report_as_the_clear_is_typed_is_passed_on_and_one_after_it_is_not_repeated(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    def in_the_fresh_one(task: int) -> None:
        session_host.begin_turn(task, REPORT)
        session_host.end_turn(task, "I know nothing of this.")

    reporting_as_it_clears(
        session_host, lambda task: session_host.end_turn(task, "Got it."), in_the_fresh_one
    )

    hand_off(client, session_host, task_id)
    done(client)

    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, HAND_BACK),
        answered("Got it."),
    )


MINE = "Also thank them."


def own_prompt_as_it_clears(
    host: FakeSessionHost, answers: list[str | None], repeated: bool = False
) -> None:
    """You send a prompt as `/clear` is typed, during the turn of a report. `answers` are the
    replies to the two, and with `repeated` yours comes behind the clear, so that the Agent logs it
    again as its turn begins in the fresh conversation.
    """
    react = stand_in(host)

    def typed_into(task: int, text: str) -> None:
        if text != "/clear":
            react(task, text)
            return
        host.begin_turn(task, REPORT)
        if not repeated:
            host.end_turn(task, answers[0])
        host.begin_turn(task, MINE)
        host.end_turn(task, answers[0] if repeated else answers[1])
        react(task, text)
        if repeated:
            host.begin_turn(task, MINE)
            host.end_turn(task, answers[1])

    host.when_typed = typed_into


@pytest.mark.parametrize("answer", ["Thanked them.", None])
def test_a_prompt_of_yours_as_the_clear_is_typed_is_passed_on(
    client: TestClient, session_host: FakeSessionHost, task_id: int, answer: str | None
) -> None:
    own_prompt_as_it_clears(session_host, ["Got it.", answer])

    hand_off(client, session_host, task_id)
    done(client)

    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, REPORT),
        answered("Got it."),
        f"## 2. A prompt of mine\n\n{MINE}",
        UNANSWERED if answer is None else answered(answer),
    )


def test_a_prompt_of_yours_queued_behind_the_clear_is_not_repeated(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    own_prompt_as_it_clears(session_host, ["Got it.", "Thanked them."], repeated=True)

    hand_off(client, session_host, task_id)
    done(client)

    # The reply logged with it was to the report, whose turn it was typed into.
    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, REPORT),
        answered("Got it."),
    )


def test_the_note_is_not_typed_into_a_turn_under_way(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
) -> None:
    failing_after_the_clear(session_host, lambda task: session_host.begin_turn(task, REPORT))
    hand_off(client, session_host, task_id)
    reaches(client, "sending_note")
    time.sleep(0.1)
    assert typed(session_host, task_id) == [HANDOFF_PROMPT, "/clear"]

    session_host.when_typed = stand_in(session_host)
    session_host.end_turn(task_id, "I know nothing of this.")

    done(client)
    assert typed(session_host, task_id)[-1] == FRESH


def test_an_agent_that_needs_you_in_a_turn_before_the_note_keeps_it_from_being_sent(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    failing_after_the_clear(session_host, lambda task: session_host.begin_turn(task, MINE))
    hand_off(client, session_host, task_id)
    reaches(client, "sending_note")

    session_host.report(task_id, "needs_input")

    assert reason(client, task_id, "note_not_sent")[0] == "needs_input"
    look(client)  # the prompt of yours came before that, so the offer stays
    assert state(client) == "note_not_sent"
    assert typed(session_host, task_id) == [HANDOFF_PROMPT, "/clear"]


@pytest.mark.parametrize("prompt", [MINE, REPORT])
def test_a_prompt_of_yours_while_the_note_is_put_together_again_is_not_typed_over(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    session_host.when_typed = stand_in(session_host)

    def turn() -> None:
        session_host.begin_turn(task_id, prompt)
        session_host.end_turn(task_id, "All right.")

    before_the_look(monkeypatch, turn)
    sent(client, task_id)

    if prompt == REPORT:  # which is no reason not to send it
        done(client)
        assert len(typed(session_host, task_id)) == 4
    else:
        wait_until(lambda: progress(client) is None)
        time.sleep(0.05)
        assert len(typed(session_host, task_id)) == 3


@pytest.mark.parametrize("at", ["/clear", "the Note"])
def test_an_agent_that_asks_for_input_as_cdeck_types_is_not_answered(
    client: TestClient, session_host: FakeSessionHost, task_id: int, at: str
) -> None:
    def ask() -> None:
        session_host.report(task_id, "needs_input")

    react = stand_in(session_host)

    def typed_into(task: int, text: str) -> None:
        react(task, text)
        if at == "the Note" and text == "/clear":
            session_host.during_typing = ask

    session_host.when_typed = typed_into
    pressed(client, task_id)
    if at == "/clear":
        session_host.during_typing = ask
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)

    if at == "/clear":
        code, message = reason(client, task_id, "stopped")
        assert code == "clear_not_typed"
        assert "was not cleared" in message
    else:
        code, message = reason(client, task_id, "note_not_sent")
        assert code == "prompt_not_typed"
    assert "asked for your input" in message
    assert typed(session_host, task_id) == [HANDOFF_PROMPT, "/clear"][: 1 if at == "/clear" else 2]


def test_the_time_for_the_clear_does_not_run_while_a_turn_is_under_way(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(continue_fresh_module, "CLEAR_SECONDS", 0.1)
    react = stand_in(session_host)
    session_host.when_typed = lambda task, _: session_host.begin_turn(task, REPORT)
    hand_off(client, session_host, task_id)
    wait_until(lambda: typed(session_host, task_id)[1:] == ["/clear"])

    time.sleep(0.3)  # several times what it has
    assert state(client) == "clearing"

    session_host.when_typed = react
    session_host.end_turn(task_id, "Got it.")
    react(task_id, "/clear")
    done(client)
    assert "Got it." in typed(session_host, task_id)[-1]


@pytest.mark.parametrize("lost", ["begun_anew", "unreadable"])
def test_a_log_lost_as_the_conversation_clears_is_told_to_the_fresh_one(
    client: TestClient, session_host: FakeSessionHost, task_id: int, lost: str
) -> None:
    def lose(task: int) -> None:
        if lost == "begun_anew":
            session_host.forget_turns(task)
        else:
            session_host.turns_failure = SessionHostError("The saved turns are damaged.")

    react = stand_in(session_host)

    def typed_into(task: int, text: str) -> None:
        if text not in ("/clear", HANDOFF_PROMPT):
            session_host.turns_failure = None
        react(task, text)
        if text == "/clear":
            lose(task)

    session_host.when_typed = typed_into
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    session_host.begin_turn(task_id, REPORT)
    session_host.end_turn(task_id, "Got it.")

    done(client)

    # What was seen before is passed on all the same.
    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, REPORT),
        answered("Got it."),
        MAYBE_MORE,
    )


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


@pytest.mark.parametrize("at", ["before_the_clear", "ending_turn", "clearing", "sending_note"])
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
    if at == "ending_turn":
        waiting_for_the_turn(client, session_host, task_id, monkeypatch)
        session_host.end(task_id)
    else:
        hand_off(client, session_host, task_id)
    if at in ("clearing", "sending_note"):
        wait_until(lambda: len(typed(session_host, task_id)) == 2)
        if at == "sending_note":
            session_host.report_conversation(task_id, None)
            wait_until(lambda: len(typed(session_host, task_id)) == 3)
        session_host.end(task_id)

    pressed_ones = client.app.state.continue_freshes
    wait_until(lambda: not any(thread.is_alive() for thread in pressed_ones._threads))
    session_host.open(task_id)
    assert continue_fresh(client)["progress"] is None
    expected = {"before_the_clear": 1, "ending_turn": 1, "clearing": 2, "sending_note": 3}[at]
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
    react = stand_in(session_host)

    def typed_into(task: int, text: str) -> None:
        if text == "/clear":
            react(task, text)
        elif text != HANDOFF_PROMPT:  # it comes just before the Note, which the Agent then queues
            session_host.begin_turn(task, REPORT)

    session_host.when_typed = typed_into
    hand_off(client, session_host, task_id)
    wait_until(lambda: len(typed(session_host, task_id)) == 3)

    time.sleep(0.3)  # several times what it has
    assert state(client) == "sending_note"

    session_host.end_turn(task_id, "The subagent is done.")
    session_host.begin_turn(task_id, typed(session_host, task_id)[-1])
    reaches(client, "done")


def test_sending_the_note_again_finds_it_by_its_category_not_its_text(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    monkeypatch.setattr(continue_fresh_module, "SENT_SECONDS", 10)
    agent = {"X-Cdeck-Author": "agent", "X-Cdeck-Session": str(task_id)}
    notes = f"/api/tasks/{task_id}/notes"
    # Newer, and opening with the heading, but a plain Note.
    client.post(notes, json={"text": "# Continuation Note\n\nBy hand."}, headers=agent)
    session_host.when_typed = stand_in(session_host)
    pressed_at = progress(client)["pressed_at"]

    sent(client, task_id)

    done(client)
    assert progress(client)["pressed_at"] == pressed_at  # sending again is the same one
    [fresh] = typed(session_host, task_id)[3:]
    assert "1 current (1 plain), 0 superseded" in fresh
    assert fresh.endswith(f"\n\n{HANDOFF}\n\n{GO_ON}")
    assert "By hand." not in fresh
    assert send_note(client, task_id).json()["reason"] == "nothing_to_send"


def test_sending_the_note_again_passes_the_reports_on_too(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    def stashed(_: int) -> None:
        session_host.typing_failure = "You have a stashed draft."

    reporting_as_it_clears(
        session_host, lambda task: session_host.end_turn(task, "Got it."), stashed
    )
    hand_off(client, session_host, task_id)
    reaches(client, "note_not_sent")
    session_host.typing_failure = None

    sent(client, task_id)

    done(client)
    assert typed(session_host, task_id)[-1] == fresh_prompt_with(
        a_report(1, HAND_BACK),
        answered("Got it."),
    )


def test_the_app_is_not_held_up_while_the_log_is_read_to_send_the_note_again(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    turns = session_host.turns
    # cdeck's own threads read the log too, also after the request is over.
    begun, others = [], []

    def slow(key: str) -> list[Turn]:
        begun.append(key)
        other = Meanwhile(lambda: cancel(client, task_id), held_back=True)
        other()
        others.append(other)
        return turns(key)

    monkeypatch.setattr(session_host, "turns", slow)
    sent(client, task_id)
    monkeypatch.setattr(session_host, "turns", turns)

    wait_until(lambda: len(others) == len(begun))
    for other in others:
        other.response()
    assert others and False not in [other.got_through for other in others]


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


def test_a_report_of_background_work_keeps_the_offer(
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

    session_host.begin_turn(task_id, HAND_BACK)  # and so does one that comes later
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
        else:
            stopping.set()  # as the signal that stops the server does, while the app still runs
            time.sleep(0.5)

    with watching_app(tmp_path, github, session_host) as client:
        session_host.report_conversation(task, None)
        look(client)
        time.sleep(0.05)

        assert continue_fresh(client)["progress"] is None
        assert len(typed(session_host, task)) == (1 if at == "before_the_clear" else 2)
        assert note_texts(client, task) == [HANDOFF]


def test_the_fresh_conversation_is_told_of_the_other_notes(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    spec = client.post(
        f"/api/tasks/{task_id}/notes", json={"text": "The spec", "category": "spec"}
    ).json()["id"]
    session_host.when_typed = stand_in(session_host)

    hand_off(client, session_host, task_id)
    done(client)

    fresh = session_host.typed_prompts[task_id][-1].text
    head = (
        "Notes on this Task besides the Continuation Note below: 1 current (1 spec), "
        "0 superseded. Their text is not here: read one with "
        "`cdeck task show T-1 --note <number>`, with the number after `Note`. In quotes is the "
        "first line of each, as its author wrote it."
    )
    line = f'- Note {spec}, spec, the user, 8 characters: "The spec"'
    assert fresh.startswith(f"Task T-1: Answer the bank\n\n{head}\n{line}\n\n{HANDOFF}\n\n")


def test_sending_is_refused_once_the_continuation_note_is_superseded_or_deleted(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_delivered(client, session_host, task_id, monkeypatch)
    [note] = client.get(f"/api/tasks/{task_id}/notes").json()
    other = client.post(f"/api/tasks/{task_id}/notes", json={"text": "Instead"}).json()["id"]
    typed_before = len(session_host.typed_prompts[task_id])
    client.patch(f"/api/notes/{note['id']}/mark", json={"superseded_by_note_id": other})

    superseded = send_note(client, task_id)
    assert client.delete(f"/api/notes/{note['id']}").status_code == 204
    deleted = send_note(client, task_id)

    for refused in (superseded, deleted):
        assert refused.status_code == 409, refused.text
        assert refused.json()["reason"] == "no_note"
        assert "marked as Superseded or deleted" in refused.json()["message"]
    assert len(session_host.typed_prompts[task_id]) == typed_before
