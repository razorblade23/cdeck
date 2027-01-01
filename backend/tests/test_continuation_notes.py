"""Continue fresh from the press to the Continuation Note, over HTTP: what is typed into the
Session, what becomes a Note, and how it stops before that. What follows the Note is in
`test_continue_fresh_clear.py`.
"""

import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from threading import Thread
from unittest.mock import ANY

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from test_conversation_tracking import watching_app
from test_events import event_stream, make_settings, served
from test_handoff_notes import read_note
from test_projects import make_project
from test_sessions import listed
from test_start import started
from test_start_concurrency import Meanwhile
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.agents.registry import CODEX, codex_agent
from cdeck.board import continue_fresh as continue_fresh_module
from cdeck.board import notes
from cdeck.board.continuation_note import HANDOFF_PROMPT
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import SessionState

HANDOFF = "# Continuation Note\n\n## Goal\n\nThe parser is half done.\n\n- no background work"
REPORT = "<task-notification>\n<task-id>b7x2</task-id>\n</task-notification>"  # of a shell
# Of a subagent.
HAND_BACK = '<agent-message from="a185a6">\n[Subagent hand-back]\n  Done.\n</agent-message>'
# As Claude Code reports a longer text that was pasted.
AS_REPORTED = f'\n\n<pasted_content id="1f0b">\n{HANDOFF_PROMPT}\n</pasted_content id="1f0b">\n'
WRITING = {
    "state": "writing_handoff",
    "reason": None,
    "note_id": None,
    "can_cancel": True,
    "pressed_at": ANY,
}


def stand_in(host: FakeSessionHost) -> Callable[[int, str], None]:
    """What the Agent does about what follows the handoff: it clears, and takes the next prompt."""
    conversations = count(1)

    def react(task: int, text: str) -> None:
        if text == "/clear":
            host.report_conversation(task, None)
        elif text != HANDOFF_PROMPT:
            host.begin_turn(task, text)
            host.report_conversation(task, f"fresh-{next(conversations)}")
            host.end_turn(task, "Going on.")

    return react


@pytest.fixture(autouse=True)
def quick_looks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(continue_fresh_module, "POLL_SECONDS", 0.005)
    monkeypatch.setattr(continue_fresh_module, "TURN_POLL_SECONDS", 0.005)
    monkeypatch.setattr(continue_fresh_module, "SETTLE_SECONDS", 0)


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    """The app, watching the Session host closely."""
    with watching_app(tmp_path, github, session_host) as client:
        yield client


@pytest.fixture
def task_id(client: TestClient, session_host: FakeSessionHost, tmp_path: Path) -> int:
    """A Task whose Session has finished a turn. Its Project is one of documents only, with no
    code, no repository and nothing set up for an Agent.
    """
    (tmp_path / "letters" / "2026").mkdir(parents=True)
    project = make_project(client, tmp_path / "letters", "Letters")
    task = make_task(client, project["id"], "Answer the bank")["id"]
    started(client, task)
    session_host.begin_turn(task, "go on")
    session_host.report_conversation(task, "first-conversation")
    session_host.end_turn(task, "Done with the first letter.")
    session_host.when_typed = stand_in(session_host)
    return task


def press(client: TestClient, task_id: int, **options: object) -> Response:
    return client.post(f"/api/tasks/{task_id}/continue-fresh", **options)


def cancel(client: TestClient, task_id: int, **options: object) -> Response:
    return client.delete(f"/api/tasks/{task_id}/continue-fresh", **options)


def pressed(client: TestClient, task_id: int) -> None:
    response = press(client, task_id)
    assert response.status_code == 204, response.text


def continue_fresh(client: TestClient) -> dict:
    [session] = listed(client)
    return session["continue_fresh"]


def progress(client: TestClient) -> dict | None:
    return continue_fresh(client)["progress"]


def state(client: TestClient) -> str | None:
    found = progress(client)
    return None if found is None else found["state"]


def done(client: TestClient) -> None:
    look(client)
    wait_until(lambda: state(client) == "done")


def look(client: TestClient, times: int = 3) -> None:
    """Have cdeck look at the Session this often, besides the looks of its watch."""
    for _ in range(times):
        client.app.state.continue_freshes.follow()


def note_texts(client: TestClient, task_id: int) -> list[str]:
    return [note["text"] for note in client.get(f"/api/tasks/{task_id}/notes").json()]


def stopped(client: TestClient, task_id: int) -> str:
    """The code of why it stopped, which comes with words to show, and leaves no Note."""
    look(client)
    found = progress(client)
    assert found is not None and found["state"] == "stopped", found
    assert found["reason"]["message"]
    assert found["note_id"] is None
    assert note_texts(client, task_id) == []
    return found["reason"]["code"]


def typed(host: FakeSessionHost, task_id: int) -> list[str]:
    return [prompt.text for prompt in host.typed_prompts.get(task_id, [])]


def test_one_press_asks_for_a_handoff_and_saves_it_whole_as_a_note_by_the_agent(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)

    [prompt] = session_host.typed_prompts[task_id]
    assert (prompt.text, prompt.stash_keys) == (HANDOFF_PROMPT, ("C-s",))
    look(client)  # the turn still reads as over from before the press
    assert progress(client) == WRITING
    pressed_at = progress(client)["pressed_at"]

    session_host.begin_turn(task_id, AS_REPORTED)
    look(client)
    assert progress(client) == WRITING

    session_host.end_turn(task_id, HANDOFF)
    look(client)

    [note] = client.get(f"/api/tasks/{task_id}/notes").json()
    assert (note["text"], note["author"]) == (HANDOFF, "agent")
    done(client)
    assert progress(client) == {
        "state": "done",
        "reason": None,
        "note_id": note["id"],
        "can_cancel": False,
        "pressed_at": pressed_at,  # the same through every step of one
    }
    assert len(session_host.live_sessions()) == 1


def test_the_watch_follows_it_by_itself(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)

    wait_until(lambda: note_texts(client, task_id) == [HANDOFF])


def test_the_handoff_prompt_is_the_same_for_every_project() -> None:
    assert "\n# Continuation Note\n" in HANDOFF_PROMPT
    assert "background" in HANDOFF_PROMPT.lower()
    named = r"backend|frontend|npm|uv\b|pytest|git\b|github|worktree|CLAUDE\.md|\.claude|docs/"
    assert re.findall(named, HANDOFF_PROMPT, re.IGNORECASE) == []


def test_a_handoff_written_with_subagents_running_is_saved(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.report(task_id, "working")  # and stays so throughout, as subagents run
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF, state="working")
    look(client)

    assert note_texts(client, task_id) == [HANDOFF]


def test_each_press_adds_a_note_and_never_saves_an_earlier_reply_again(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    done(client)

    # A second press finds the exchange that the first one's handoff left, too.
    session_host.finish_turn(task_id, HANDOFF, HANDOFF_PROMPT)
    pressed(client, task_id)
    look(client)  # which looks just like the reply to the second
    session_host.save_prompt(task_id, HANDOFF_PROMPT)
    look(client)  # the hook has saved the prompt, but not yet reported the turn
    session_host.report(task_id, "working")
    session_host.report_main_turn(task_id, False)
    look(client)
    assert progress(client) == WRITING
    assert note_texts(client, task_id) == [HANDOFF]

    session_host.end_turn(task_id, HANDOFF + "\n- more")
    look(client)
    assert note_texts(client, task_id) == [HANDOFF, HANDOFF + "\n- more"]


def test_a_second_press_that_fails_does_not_save_the_first_reply_again(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    done(client)

    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, None, state="needs_input")
    look(client)

    assert progress(client)["reason"]["code"] == "turn_ended"
    assert note_texts(client, task_id) == [HANDOFF]


def test_the_exchange_is_still_there_for_the_handoff_note_once_the_session_ends(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    look(client)
    assert read_note(client, task_id) is None

    session_host.end(task_id)

    wait_until(lambda: not session_host.ended_exchanges())
    assert read_note(client, task_id) is not None
    assert note_texts(client, task_id) == [HANDOFF]


def test_cancel_stops_the_waiting_and_types_nothing(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)

    assert cancel(client, task_id).status_code == 204
    assert stopped(client, task_id) == "cancelled"

    session_host.end_turn(task_id, HANDOFF)
    assert stopped(client, task_id) == "cancelled"
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]
    assert len(session_host.live_sessions()) == 1


def test_one_cancelled_can_be_told_from_the_one_cancelled_before_it(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    """A page that saw neither under way is to know that a later one ran."""
    pressed(client, task_id)
    cancel(client, task_id)
    first = progress(client)
    session_host.end_turn(task_id, "No handoff.")
    assert progress(client) == first

    pressed(client, task_id)
    cancel(client, task_id)

    assert state(client) == "stopped"
    assert progress(client) != first


def test_a_cancel_with_none_under_way_changes_nothing(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    assert cancel(client, task_id).status_code == 204
    assert progress(client) is None

    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    done(client)
    assert cancel(client, task_id).status_code == 204
    assert state(client) == "done"


def test_a_cancel_while_the_prompt_is_being_typed_counts(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    meanwhile = Meanwhile(lambda: cancel(client, task_id))
    session_host.during_typing = meanwhile

    pressed(client, task_id)

    assert meanwhile.response().status_code == 204
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    assert stopped(client, task_id) == "cancelled"


Turns = Callable[[FakeSessionHost, int], object]


def own_prompt_after(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, HANDOFF)
    host.begin_turn(task, "wait, one more thing")


def own_turn_after(host: FakeSessionHost, task: int) -> None:
    own_prompt_after(host, task)
    host.end_turn(task, "Did it.")


def own_prompt_meanwhile(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.save_prompt(task, "wait, one more thing")
    host.end_turn(task, HANDOFF)


def own_prompt_first(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, "wait, one more thing")


def own_prompt_after_an_interrupt(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)  # Claude Code reports no interrupt
    host.begin_turn(task, "go on")


def failed_turn(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, None, state="needs_input")


def turn_without_a_reply(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, None)


def prompt_that_needs_you(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.report(task, "needs_input")


def subagent_that_needs_you_first(host: FakeSessionHost, task: int) -> None:
    host.report(task, "needs_input")


def question_instead(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, "Which branch do you mean?")


def heading_not_first(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, f"Here it is:\n\n{HANDOFF}")


def heading_only(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, "# Continuation Note\n")


def heading_that_goes_on(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, "# Continuation Notes, and why I can't write one\n\nWell.")


def background_turn_and_question(host: FakeSessionHost, task: int) -> None:
    question_instead(host, task)
    host.begin_turn(task, REPORT)
    host.end_turn(task, "Got it.")


def turns_not_logged(host: FakeSessionHost, task: int) -> None:
    host.report_main_turn(task, False)
    host.report_main_turn(task, True)


def log_begun_anew(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.forget_turns(task)
    host.report_main_turn(task, True)


def note_too_long(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, HANDOFF_PROMPT)
    host.end_turn(task, HANDOFF + "x" * notes.NOTE_MAX_LENGTH)


@pytest.mark.parametrize(
    ("turns", "code"),
    [
        (own_prompt_after, "other_prompt"),
        (own_turn_after, "other_prompt"),
        (own_prompt_meanwhile, "other_prompt"),
        (own_prompt_first, "other_prompt"),
        (own_prompt_after_an_interrupt, "other_prompt"),
        (failed_turn, "turn_ended"),
        (turn_without_a_reply, "turn_ended"),
        (prompt_that_needs_you, "needs_input"),
        (subagent_that_needs_you_first, "needs_input"),
        (question_instead, "not_a_handoff"),
        (heading_not_first, "not_a_handoff"),
        (heading_only, "not_a_handoff"),
        (heading_that_goes_on, "not_a_handoff"),
        (background_turn_and_question, "not_a_handoff"),
        (turns_not_logged, "cdeck_failed"),
        (log_begun_anew, "cdeck_failed"),
        (note_too_long, "note_not_saved"),
    ],
)
def test_it_stops_with_the_reason_and_leaves_the_session_alone(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, turns: Turns, code: str
) -> None:
    # The watch looks so rarely that all of it has happened by the first look.
    with watching_app(
        tmp_path, github, session_host, session_watch_interval_seconds=3600
    ) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])["id"]
        started(client, task)
        session_host.begin_turn(task, "go on")
        session_host.end_turn(task, "Done.")
        pressed(client, task)

        turns(session_host, task)

        assert stopped(client, task) == code
        assert typed(session_host, task) == [HANDOFF_PROMPT]
        assert len(session_host.live_sessions()) == 1


def test_it_can_be_pressed_again_after_it_stopped(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    question_instead(session_host, task_id)
    assert stopped(client, task_id) == "not_a_handoff"

    pressed(client, task_id)
    assert progress(client) == WRITING
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    look(client)

    assert note_texts(client, task_id) == [HANDOFF]


def report_under_way(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, REPORT)


def report_answered(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, REPORT)
    host.end_turn(task, "Got it.")


def report_unanswered(host: FakeSessionHost, task: int) -> None:
    host.begin_turn(task, REPORT)
    host.end_turn(task, None)


@pytest.mark.parametrize("after", [report_under_way, report_answered, report_unanswered])
def test_a_handoff_that_is_no_longer_the_last_exchange_at_the_first_look_is_saved_whole(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, after: Turns
) -> None:
    with watching_app(
        tmp_path, github, session_host, session_watch_interval_seconds=3600
    ) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])["id"]
        started(client, task)
        session_host.begin_turn(task, "go on")
        session_host.end_turn(task, "Done.")
        pressed(client, task)
        session_host.begin_turn(task, HANDOFF_PROMPT)
        session_host.end_turn(task, HANDOFF)
        after(session_host, task)

        look(client)

        assert note_texts(client, task) == [HANDOFF]
        assert progress(client)["state"] != "stopped"


def test_background_work_that_reports_before_the_handoff_is_asked_for_does_not_stop_it(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, REPORT)
    look(client)
    assert progress(client) == WRITING
    session_host.end_turn(task_id, "The subagent is done.")

    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    look(client)
    assert progress(client) == WRITING
    session_host.end_turn(task_id, HANDOFF)
    look(client)

    assert note_texts(client, task_id) == [HANDOFF]


def test_the_reply_to_the_turn_the_handoff_prompt_was_typed_into_is_not_taken_for_the_handoff(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, REPORT)
    session_host.save_prompt(task_id, HANDOFF_PROMPT)  # queued until that turn is over
    session_host.end_turn(task_id, "Got it.")
    look(client)
    assert progress(client) == WRITING

    session_host.end_turn(task_id, HANDOFF)
    look(client)

    assert note_texts(client, task_id) == [HANDOFF]


def test_background_work_that_reports_while_the_handoff_is_written_becomes_part_of_it(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    look(client)
    session_host.save_prompt(task_id, REPORT)  # the turn goes on, and takes it in
    look(client)
    assert progress(client) == WRITING

    session_host.end_turn(task_id, HANDOFF)
    look(client)

    assert note_texts(client, task_id) == [HANDOFF]


def test_an_interrupted_reply_reads_as_being_written_until_you_cancel(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)  # and Claude Code reports no interrupt
    look(client, times=10)

    assert progress(client) == WRITING
    cancel(client, task_id)
    assert stopped(client, task_id) == "cancelled"


def test_it_ends_with_its_session_and_a_new_one_on_the_task_starts_clean(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)

    session_host.open(task_id)
    assert progress(client) is None
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)
    look(client)

    assert continue_fresh(client) == {"available": True, "refusal": None, "progress": None}
    assert note_texts(client, task_id) == []


def test_after_a_restart_nothing_goes_on_by_itself(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    with watching_app(tmp_path, github, session_host) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])["id"]
        started(client, task)
        session_host.report(task, "ready")
        pressed(client, task)
        session_host.begin_turn(task, HANDOFF_PROMPT)

    with watching_app(tmp_path, github, session_host) as client:
        session_host.end_turn(task, HANDOFF)
        look(client)

        assert continue_fresh(client) == {"available": True, "refusal": None, "progress": None}
        assert note_texts(client, task) == []
        assert typed(session_host, task) == [HANDOFF_PROMPT]


def test_a_second_press_is_refused_while_one_is_under_way(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    meanwhile = Meanwhile(lambda: press(client, task_id))
    session_host.during_typing = meanwhile
    pressed(client, task_id)
    second = press(client, task_id)

    for refused in (meanwhile.response(), second):
        assert (refused.status_code, refused.json()["reason"]) == (409, "under_way")
    assert continue_fresh(client)["available"] is False
    assert continue_fresh(client)["refusal"]["code"] == "under_way"
    assert typed(session_host, task_id) == [HANDOFF_PROMPT]


@pytest.mark.parametrize(
    ("state", "code"), [("needs_input", "needs_input"), ("working", "mid_turn")]
)
def test_a_press_is_refused_with_the_reason_while_it_cannot_be_pressed(
    client: TestClient, session_host: FakeSessionHost, task_id: int, state: SessionState, code: str
) -> None:
    session_host.begin_turn(task_id, "go on")
    session_host.report(task_id, state)

    response = press(client, task_id)

    assert (response.status_code, response.json()["reason"]) == (409, code)
    assert response.json()["message"] == continue_fresh(client)["refusal"]["message"]
    assert typed(session_host, task_id) == []


def test_a_codex_session_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    claude = client.app.state.agents["claude-code"]
    codex = codex_agent(Settings(), installed=True, launcher=claude.launcher)
    client.app.state.agents[CODEX] = codex
    session_host.stop(task_id)
    started(client, task_id, agent=CODEX)
    session_host.report(task_id, "ready")

    response = press(client, task_id)

    assert (response.status_code, response.json()["reason"]) == (409, "agent_unsupported")
    assert typed(session_host, task_id) == []


def test_a_task_without_a_session_or_that_does_not_exist_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.end(task_id)
    refused = press(client, task_id)
    assert (refused.status_code, refused.json()["reason"]) == (409, "no_session")

    for act in (press, cancel):
        missing = act(client, 999)
        assert (missing.status_code, missing.json()["reason"]) == (404, "task_not_found")


def test_an_agent_may_neither_press_nor_cancel(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    agent = {"X-Cdeck-Author": "agent", "X-Cdeck-Session": str(task_id)}

    for act in (press, cancel):
        refused = act(client, task_id, headers=agent)
        assert (refused.status_code, refused.json()["reason"]) == (403, "agent_forbidden")
    assert typed(session_host, task_id) == []


def test_a_prompt_that_cannot_be_typed_refuses_the_press_with_the_reason(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.typing_failure = "You have a stashed draft. Send it first."

    refused = press(client, task_id)

    assert (refused.status_code, refused.json()["reason"]) == (409, "prompt_not_typed")
    assert refused.json()["message"] == "You have a stashed draft. Send it first."
    assert continue_fresh(client) == {"available": True, "refusal": None, "progress": None}


@pytest.mark.parametrize("fails", ["reading", "saving"])
def test_a_failure_of_cdecks_own_stops_it_with_a_reason(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    monkeypatch: pytest.MonkeyPatch,
    fails: str,
) -> None:
    pressed(client, task_id)
    if fails == "reading":
        session_host.turns_failure = RuntimeError("boom")
    else:

        def fail(*args: object) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(notes, "add_continuation_note", fail)
    session_host.begin_turn(task_id, HANDOFF_PROMPT)
    session_host.end_turn(task_id, HANDOFF)

    code = {"reading": "cdeck_failed", "saving": "note_not_saved"}[fails]
    assert stopped(client, task_id) == code


def test_one_that_cdeck_fails_to_go_on_with_does_not_keep_others_from_being_followed(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with watching_app(
        tmp_path, github, session_host, session_watch_interval_seconds=3600
    ) as client:
        tasks = []
        for name in ("One", "Two"):
            (tmp_path / name).mkdir()
            project = make_project(client, tmp_path / name, name)
            tasks.append(make_task(client, project["id"])["id"])
            started(client, tasks[-1])
            session_host.begin_turn(tasks[-1], "go on")
            session_host.end_turn(tasks[-1], "Done.")
            pressed(client, tasks[-1])
            session_host.begin_turn(tasks[-1], HANDOFF_PROMPT)
            session_host.end_turn(tasks[-1], HANDOFF)

        failed = []

        def start(thread: Thread) -> None:
            if thread.name == "continue-fresh" and not failed:
                failed.append(thread)
                raise RuntimeError("can't start new thread")
            begin(thread)

        begin = Thread.start
        monkeypatch.setattr(Thread, "start", start)
        look(client, times=1)

        found = {s["task_id"]: s["continue_fresh"]["progress"] for s in listed(client)}
        assert found[tasks[0]]["reason"]["code"] == "cdeck_failed"
        assert "was not cleared" in found[tasks[0]]["reason"]["message"]
        assert found[tasks[1]]["note_id"] is not None
        assert found[tasks[1]]["state"] != "stopped"


def test_sessions_that_cannot_be_listed_for_a_moment_do_not_stop_it(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    pressed(client, task_id)
    session_host.listing_failure = "tmux is busy"
    look(client)
    session_host.listing_failure = None

    assert progress(client) == WRITING


@pytest.mark.heavy
def test_open_pages_are_told_of_each_step(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    # The watch announces nothing by itself, as it looks once an hour.
    settings = make_settings(
        tmp_path, session_watch_interval_seconds=3600, allowed_hosts="testserver"
    )
    app = create_app(settings, github=github, session_host=session_host)
    with TestClient(app) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])["id"]
    session_host.open(task, datetime.now(UTC))
    session_host.report(task, "ready")
    with served(app) as (_, port), event_stream(port) as events:
        continue_freshes = app.state.continue_freshes
        session_host.during_typing = events.expect_message  # while the prompt is being typed
        continue_freshes.start(task)

        session_host.begin_turn(task, HANDOFF_PROMPT)
        session_host.end_turn(task, HANDOFF)
        continue_freshes.follow()
        events.expect_message()
