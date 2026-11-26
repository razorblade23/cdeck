"""Session state, from the hooks a Session is launched with to what the Session host reports.

The stand-in `claude` runs the hook commands it was given through `--settings`, fed with events
like those recorded from Claude Code, in a real tmux on a private socket.
"""

import json
import os
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_session_host import CONVERSATION_ID, Tmux, new, project_dir, tmux
from test_sync_timer import wait_until

from cdeck.session_host import LiveSession

__all__ = ["tmux"]  # the fixture, shared with the Session host's other tests


def event(name: str, **fields: Any) -> dict[str, Any]:
    """An event as Claude Code gives it to a hook."""
    return {
        "session_id": CONVERSATION_ID,
        "transcript_path": f"/home/me/.claude/projects/p/{CONVERSATION_ID}.jsonl",
        "cwd": "/home/me/p",
        "hook_event_name": name,
        **fields,
    }


def session_start(source: str = "startup") -> dict[str, Any]:
    return event("SessionStart", source=source, model="claude-opus-4")


def prompt_submitted(prompt: str = "go on") -> dict[str, Any]:
    return event("UserPromptSubmit", permission_mode="default", prompt=prompt)


def turn_ended(*background: dict[str, str], **fields: Any) -> dict[str, Any]:
    """Claude Code's `Stop` event, listing the background tasks still in flight."""
    return event("Stop", stop_hook_active=False, background_tasks=list(background), **fields)


def background_task(kind: str, id: str, status: str = "running") -> dict[str, str]:
    """A background task as Claude Code lists it. A subagent's id is its `agent_id`."""
    return {"id": id, "type": kind, "status": status, "description": "look around"}


def subagent_task(agent: dict[str, str], status: str = "running") -> dict[str, str]:
    return background_task("subagent", agent["agent_id"], status)


def permission_asked(tool: str = "Bash", **fields: Any) -> dict[str, Any]:
    """Claude Code's `PermissionRequest` event: of a permission prompt, a question or a plan that
    awaits approval.
    """
    return event(
        "PermissionRequest", permission_mode="default", tool_name=tool, tool_input={}, **fields
    )


SUBAGENT = {"agent_id": "a1b2c3", "agent_type": "general-purpose"}
OTHER_SUBAGENT = {"agent_id": "d4e5f6", "agent_type": "Explore"}

TOOL_ENDINGS = pytest.mark.parametrize("ending", ["PostToolUse", "PostToolUseFailure"])


def tool_ended(tool: str = "Bash", ending: str = "PostToolUse", **fields: Any) -> dict[str, Any]:
    """Claude Code's event for a tool call that has run, whether it succeeded or failed."""
    return event(
        ending,
        permission_mode="default",
        tool_name=tool,
        tool_input={},
        tool_use_id=f"toolu_{uuid.uuid4().hex}",
        **fields,
    )


def batch_ended(**fields: Any) -> dict[str, Any]:
    """Claude Code's `PostToolBatch` event: every tool call of a batch is over."""
    return event("PostToolBatch", permission_mode="default", tool_calls=[], **fields)


def input_asked(server: str = "tracker", **fields: Any) -> dict[str, Any]:
    """Claude Code's `Elicitation` event: an MCP server asks the user for input."""
    return event("Elicitation", mcp_server_name=server, message="Which one?", **fields)


def input_given(server: str = "tracker", action: str = "accept", **fields: Any) -> dict[str, Any]:
    """Claude Code's `ElicitationResult` event: the user has answered an MCP server."""
    return event("ElicitationResult", mcp_server_name=server, action=action, **fields)


def subagent_ended(agent: dict[str, str], *background: dict[str, str]) -> dict[str, Any]:
    """Claude Code's `SubagentStop` event."""
    return event(
        "SubagentStop",
        stop_hook_active=False,
        agent_transcript_path="/home/me/.claude/projects/p/agent.jsonl",
        background_tasks=list(background),
        **agent,
    )


# As of an agent Claude Code runs for its own ends, about a second after every turn's end.
HELPER = {"agent_id": "9f8e7d", "agent_type": ""}


def notified(notification_type: str = "permission_prompt") -> dict[str, Any]:
    """Claude Code's `Notification` event."""
    return event(
        "Notification",
        message="Claude needs your permission",
        notification_type=notification_type,
    )


def turn_failed(error: str = "rate_limit") -> dict[str, Any]:
    """Claude Code's `StopFailure` event: an API error ended the turn."""
    return event("StopFailure", error=error, last_assistant_message="API Error")


class StandIn:
    """A running stand-in `claude`, which the test has report events."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory  # its working directory

    def report(self, *events: dict[str, Any], at_once: bool = False) -> None:
        """Have Claude Code report the events, each after the last one's hooks have ended unless
        `at_once`. Every event's hook must run, succeed and print nothing.
        """
        outcomes = self.send(*events, at_once=at_once)
        wait_until(outcomes.exists)
        assert json.loads(outcomes.read_text()) == [SILENT_SUCCESS] * len(events)

    def send(self, *events: dict[str, Any], at_once: bool = False) -> Path:
        """Ask for the events to be reported, and return where the outcomes will appear."""
        request = self.directory / f"{uuid.uuid4().hex}.events"
        draft = request.with_suffix(".draft")
        draft.write_text(json.dumps({"events": events, "at_once": at_once}))
        draft.rename(request)
        return request.with_suffix(".outcomes")


class Session(StandIn):
    """A launched Session."""

    def __init__(self, tmux: Tmux, directory: Path, task_id: int = 1) -> None:
        super().__init__(directory)
        self.task_id = task_id
        self.host = tmux.host()
        self.host.launch(task_id, str(directory), new())

    def listed(self) -> LiveSession:
        [found] = [s for s in self.host.live_sessions() if s.task_id == self.task_id]
        return found

    def state(self) -> str | None:
        reported = self.listed().reported
        return None if reported is None else reported.state


SILENT_SUCCESS = {"status": 0, "stdout": "", "stderr": ""}


@pytest.fixture
def session(tmux: Tmux, tmp_path: Path) -> Session:
    return Session(tmux, project_dir(tmp_path))


def test_a_session_that_has_reported_nothing_has_no_state(session: Session) -> None:
    assert session.listed().reported is None


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_session_that_starts_a_conversation_is_ready(session: Session, source: str) -> None:
    session.report(session_start(source))

    assert session.state() == "ready"


def test_a_sent_prompt_puts_the_session_to_work_until_the_turn_ends(session: Session) -> None:
    session.report(session_start(), prompt_submitted())
    assert session.state() == "working"

    session.report(turn_ended())
    assert session.state() == "ready"

    session.report(prompt_submitted())
    assert session.state() == "working"


def test_a_first_report_of_a_prompt_or_of_a_turns_end_is_enough(tmux: Tmux, tmp_path: Path) -> None:
    prompted = Session(tmux, project_dir(tmp_path, "one"), 1)
    ended = Session(tmux, project_dir(tmp_path, "two"), 2)

    prompted.report(prompt_submitted())
    ended.report(turn_ended())

    assert (prompted.state(), ended.state()) == ("working", "ready")


@pytest.mark.parametrize("before", [[], [prompt_submitted()]], ids=["no-record", "working"])
def test_compaction_says_nothing_of_the_state(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(*before)
    reported = session.listed().reported

    session.report(session_start("compact"))

    assert session.listed().reported == reported


def pre_compact(trigger: str = "manual") -> dict[str, Any]:
    """Claude Code's `PreCompact` event."""
    return event("PreCompact", trigger=trigger, custom_instructions="")


def post_compact(trigger: str = "manual") -> dict[str, Any]:
    """Claude Code's `PostCompact` event."""
    return event("PostCompact", trigger=trigger, compact_summary="So far, so good.")


@pytest.mark.parametrize("before", [[], [session_start()]], ids=["no-record", "ready"])
def test_a_manual_compaction_is_work_until_it_has_finished(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(*before)

    session.report(pre_compact())
    assert session.state() == "working"

    # The conversation begins anew before Claude Code reports the compaction over.
    session.report(session_start("compact"))
    assert session.state() == "working"

    session.report(post_compact())
    assert session.state() == "ready"


@pytest.mark.parametrize(
    "waiting",
    [[turn_failed()], [permission_asked()], [input_asked()]],
    ids=["failed-turn", "permission-prompt", "request-for-input"],
)
def test_a_manual_compaction_clears_a_failure_and_the_main_agents_prompts(
    session: Session, waiting: list[dict[str, Any]]
) -> None:
    session.report(prompt_submitted(), *waiting)

    session.report(pre_compact())
    assert session.state() == "working"

    session.report(session_start("compact"), post_compact())
    assert session.state() == "ready"


def test_a_manual_compaction_leaves_a_subagents_prompt(session: Session) -> None:
    session.report(prompt_submitted(), permission_asked(**SUBAGENT))

    for step in (pre_compact(), session_start("compact"), post_compact()):
        session.report(step)
        assert session.state() == "needs_input"


@pytest.mark.parametrize(
    "before",
    [[], [prompt_submitted()], [turn_ended()], [prompt_submitted(), permission_asked()]],
    ids=["no-record", "working", "ready", "needs-input"],
)
def test_automatic_compaction_leaves_the_state_alone(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(*before)
    reported = session.listed().reported

    for step in (pre_compact("auto"), session_start("compact"), post_compact("auto")):
        session.report(step)
        assert session.listed().reported == reported


def test_a_turn_that_ends_for_another_agent_leaves_the_session_working(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(turn_ended(agent_id="a1b2c3", agent_type="general-purpose"))

    assert session.state() == "working"


def test_the_session_stays_at_work_while_a_subagent_it_launched_runs(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(turn_ended(subagent_task(SUBAGENT)))
    assert session.state() == "working"

    # As Claude Code reports a background subagent that has finished.
    session.report(prompt_submitted(), turn_ended())
    assert session.state() == "ready"


@pytest.mark.parametrize(
    "background",
    [
        [background_task("shell", "b7x2")],
        [background_task("monitor", "m1")],
        [subagent_task(SUBAGENT, "pending")],
        [subagent_task(SUBAGENT, "completed")],
    ],
    ids=["shell", "monitor", "pending-subagent", "completed-subagent"],
)
def test_a_turn_that_leaves_no_subagent_running_leaves_the_session_ready(
    session: Session, background: list[dict[str, str]]
) -> None:
    session.report(prompt_submitted())

    cron = {"id": "c1", "schedule": "*/5 * * * *", "recurring": True, "prompt": "check"}
    session.report(turn_ended(*background, session_crons=[cron]))

    assert session.state() == "ready"


def test_one_running_subagent_among_other_background_tasks_keeps_the_session_at_work(
    session: Session,
) -> None:
    session.report(prompt_submitted())

    session.report(turn_ended(background_task("shell", "b7x2"), subagent_task(SUBAGENT)))

    assert session.state() == "working"


@pytest.mark.parametrize("tool", ["Bash", "AskUserQuestion", "ExitPlanMode"])
def test_a_permission_prompt_a_question_or_a_plan_to_approve_needs_input(
    session: Session, tool: str
) -> None:
    session.report(session_start(), prompt_submitted())

    session.report(permission_asked(tool))

    assert session.state() == "needs_input"


@TOOL_ENDINGS
@pytest.mark.parametrize("tool", ["Bash", "AskUserQuestion", "ExitPlanMode"])
def test_the_session_is_back_at_work_once_the_tool_asked_about_has_run(
    session: Session, tool: str, ending: str
) -> None:
    session.report(prompt_submitted(), permission_asked(tool))

    session.report(tool_ended(tool, ending))

    assert session.state() == "working"


@TOOL_ENDINGS
def test_another_tool_running_answers_no_prompt(session: Session, ending: str) -> None:
    session.report(prompt_submitted(), permission_asked("Bash"))

    session.report(tool_ended("Read", ending))

    assert session.state() == "needs_input"


def test_each_prompt_for_a_tool_is_answered_by_one_run_of_it(session: Session) -> None:
    session.report(prompt_submitted(), permission_asked("Bash"), permission_asked("Bash"))

    session.report(tool_ended("Bash"))
    assert session.state() == "needs_input"

    session.report(tool_ended("Bash"))
    assert session.state() == "working"


@TOOL_ENDINGS
@pytest.mark.parametrize(
    ("asking", "running"),
    [(SUBAGENT, {}), ({}, SUBAGENT), (SUBAGENT, OTHER_SUBAGENT)],
    ids=["main-for-subagents", "subagent-for-mains", "subagent-for-anothers"],
)
def test_an_agent_running_a_tool_answers_no_other_agents_prompt(
    session: Session, ending: str, asking: dict[str, str], running: dict[str, str]
) -> None:
    session.report(prompt_submitted(), permission_asked("Bash", **asking))

    session.report(tool_ended("Bash", ending, **running))

    assert session.state() == "needs_input"


@TOOL_ENDINGS
def test_a_subagents_tool_running_answers_its_prompt_without_putting_the_session_to_work(
    session: Session, ending: str
) -> None:
    session.report(turn_ended(), permission_asked("Bash", **SUBAGENT))
    assert session.state() == "needs_input"

    session.report(tool_ended("Bash", ending, **SUBAGENT))

    assert session.state() == "ready"


@TOOL_ENDINGS
def test_a_tool_the_main_agent_ran_puts_the_session_to_work(session: Session, ending: str) -> None:
    session.report(session_start())

    session.report(tool_ended("Read", ending))

    assert session.state() == "working"


@pytest.mark.parametrize(
    "silent",
    [tool_ended(**SUBAGENT), session_start("compact")],
    ids=["subagents-tool", "compaction"],
)
def test_an_event_with_nothing_to_report_leaves_a_session_without_a_state(
    session: Session, silent: dict[str, Any]
) -> None:
    session.report(silent)

    assert session.listed().reported is None


def test_a_finished_batch_of_the_main_agents_tools_answers_all_its_prompts(
    session: Session,
) -> None:
    session.report(session_start(), permission_asked("Bash"), permission_asked("Write"))

    session.report(batch_ended())

    assert session.state() == "working"


@pytest.mark.parametrize(
    ("asking", "finished"),
    [(SUBAGENT, {}), ({}, SUBAGENT), (SUBAGENT, OTHER_SUBAGENT)],
    ids=["main-for-subagents", "subagent-for-mains", "subagent-for-anothers"],
)
def test_a_finished_batch_answers_no_other_agents_prompt(
    session: Session, asking: dict[str, str], finished: dict[str, str]
) -> None:
    session.report(prompt_submitted(), permission_asked("Bash", **asking))

    session.report(batch_ended(**finished))

    assert session.state() == "needs_input"


def test_a_finished_batch_of_a_subagents_answers_its_prompts_without_putting_the_session_to_work(
    session: Session,
) -> None:
    session.report(turn_ended())
    session.report(permission_asked("Bash", **SUBAGENT), permission_asked("Write", **SUBAGENT))

    session.report(batch_ended(**SUBAGENT))

    assert session.state() == "ready"


def test_a_finished_batch_of_the_main_agents_puts_the_session_to_work(session: Session) -> None:
    session.report(session_start())

    session.report(batch_ended())

    assert session.state() == "working"


@pytest.mark.parametrize(
    ("clearing", "state"),
    [(prompt_submitted(), "working"), (turn_ended(), "ready")],
    ids=["new-prompt", "turns-end"],
)
def test_a_new_prompt_and_the_turns_end_clear_the_main_agents_prompts(
    session: Session, clearing: dict[str, Any], state: str
) -> None:
    # As after "No" to a prompt, which Claude Code reports nothing of.
    session.report(prompt_submitted(), permission_asked("Bash"), permission_asked("Write"))

    session.report(clearing)

    assert session.state() == state


@pytest.mark.parametrize(
    "leaving",
    [prompt_submitted(), turn_ended(subagent_task(SUBAGENT))],
    ids=["new-prompt", "turns-end"],
)
def test_a_new_prompt_and_the_turns_end_leave_a_running_subagents_prompt(
    session: Session, leaving: dict[str, Any]
) -> None:
    session.report(prompt_submitted(), permission_asked("Bash", **SUBAGENT))

    session.report(leaving)

    assert session.state() == "needs_input"


def test_a_subagents_prompt_followed_at_once_by_the_turns_end_needs_input(
    session: Session,
) -> None:
    session.report(prompt_submitted())

    # As observed of a background subagent: the last event does not win.
    session.report(permission_asked("Bash", **SUBAGENT), turn_ended(subagent_task(SUBAGENT)))

    assert session.state() == "needs_input"

    session.report(tool_ended("Bash", **SUBAGENT))
    assert session.state() == "working"


def test_a_subagents_prompt_needs_input_after_the_turn_has_ended(session: Session) -> None:
    session.report(prompt_submitted(), turn_ended(subagent_task(SUBAGENT)))

    session.report(permission_asked("Bash", **SUBAGENT))

    assert session.state() == "needs_input"


@pytest.mark.parametrize(
    ("background", "state"),
    [
        ([], "ready"),
        ([subagent_task(OTHER_SUBAGENT)], "working"),
        ([subagent_task(SUBAGENT, "completed")], "ready"),
    ],
    ids=["none-listed", "another-listed", "listed-not-running"],
)
def test_the_turns_end_clears_the_prompts_of_subagents_no_longer_running(
    session: Session, background: list[dict[str, str]], state: str
) -> None:
    # As after "No" to a prompt, or an interrupt, which Claude Code reports nothing of.
    session.report(prompt_submitted(), permission_asked("Bash", **SUBAGENT))

    session.report(turn_ended(*background))

    assert session.state() == state


def test_one_unanswered_prompt_needs_input_however_busy_other_agents_are(
    session: Session,
) -> None:
    session.report(prompt_submitted(), permission_asked("Bash", **SUBAGENT))

    session.report(
        tool_ended("Read"),
        batch_ended(),
        permission_asked("Write", **OTHER_SUBAGENT),
        tool_ended("Write", **OTHER_SUBAGENT),
        batch_ended(**OTHER_SUBAGENT),
        prompt_submitted(),
        turn_ended(subagent_task(SUBAGENT)),
    )

    assert session.state() == "needs_input"


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_started_conversation_clears_every_prompt(session: Session, source: str) -> None:
    session.report(prompt_submitted(), permission_asked(), permission_asked(**SUBAGENT))

    session.report(session_start(source))

    assert session.state() == "ready"


def test_compaction_clears_no_prompt(session: Session) -> None:
    session.report(prompt_submitted(), permission_asked())

    session.report(session_start("compact"))

    assert session.state() == "needs_input"


@pytest.mark.parametrize(
    "request_fields",
    [{"mode": "form"}, {"mode": "url", "elicitation_id": "e-1"}, {}],
    ids=["form", "url", "bare"],
)
@pytest.mark.parametrize("action", ["accept", "decline", "cancel"])
def test_an_mcp_servers_request_for_input_needs_input_until_it_is_answered(
    session: Session, request_fields: dict[str, str], action: str
) -> None:
    session.report(prompt_submitted())

    session.report(input_asked(**request_fields))
    assert session.state() == "needs_input"

    session.report(input_given(action=action, **request_fields))
    # Claude Code goes on with the call that asked: the Session never stopped being at work.
    assert session.state() == "working"


@pytest.mark.parametrize(
    "answer",
    [
        input_given("calendar", elicitation_id="e-1"),
        input_given("tracker", elicitation_id="e-2"),
        input_given("tracker", elicitation_id="e-1", **SUBAGENT),
    ],
    ids=["another-server", "another-request", "another-agent"],
)
def test_an_answer_answers_only_the_request_it_is_for(
    session: Session, answer: dict[str, Any]
) -> None:
    session.report(prompt_submitted(), input_asked("tracker", elicitation_id="e-1"))

    session.report(answer)

    assert session.state() == "needs_input"


def test_an_answered_request_for_input_leaves_a_permission_prompt(session: Session) -> None:
    session.report(prompt_submitted(), permission_asked(), input_asked())

    session.report(input_given())

    assert session.state() == "needs_input"


def test_a_tool_running_answers_no_request_for_input(session: Session) -> None:
    session.report(prompt_submitted(), input_asked())

    session.report(tool_ended("mcp__tracker__create"))

    assert session.state() == "needs_input"


@pytest.mark.parametrize("agent", [{}, SUBAGENT], ids=["main-agents", "subagents"])
def test_a_finished_batch_answers_its_agents_requests_for_input(
    session: Session, agent: dict[str, str]
) -> None:
    session.report(prompt_submitted(), input_asked(**agent))

    session.report(batch_ended(**agent))

    assert session.state() == "working"


@pytest.mark.parametrize(
    "server",
    ["my server", "träcker;", 'a "b" \\ c', "#{pid} $HOME %H"],
    ids=["space", "non-ascii", "quoted", "format"],
)
def test_a_server_is_known_again_whatever_its_name(session: Session, server: str) -> None:
    session.report(prompt_submitted(), input_asked(server))
    assert session.state() == "needs_input"

    session.report(input_given(server))

    assert session.state() == "working"


@pytest.mark.parametrize(
    ("before", "state"),
    [
        ([prompt_submitted()], "working"),
        ([turn_ended()], "ready"),
    ],
    ids=["working", "ready"],
)
def test_a_subagents_end_clears_its_prompts_and_leaves_the_activity(
    session: Session, before: list[dict[str, Any]], state: str
) -> None:
    session.report(*before)
    session.report(permission_asked("Bash", **SUBAGENT), input_asked(**SUBAGENT))

    session.report(subagent_ended(SUBAGENT))

    assert session.state() == state


@pytest.mark.parametrize("asking", [{}, OTHER_SUBAGENT], ids=["mains", "anothers"])
def test_a_subagents_end_leaves_other_agents_prompts(
    session: Session, asking: dict[str, str]
) -> None:
    session.report(prompt_submitted(), permission_asked("Bash", **asking))

    session.report(subagent_ended(SUBAGENT))

    assert session.state() == "needs_input"


def test_a_helper_agents_end_leaves_a_ready_session_ready(session: Session) -> None:
    session.report(prompt_submitted(), turn_ended())
    reported = session.listed().reported

    session.report(subagent_ended(HELPER))

    assert session.listed().reported == reported


def test_a_helper_agents_end_is_ignored_entirely(session: Session) -> None:
    # Even were a prompt recorded for it.
    session.report(prompt_submitted(), permission_asked("Bash", **HELPER))

    session.report(subagent_ended(HELPER))

    assert session.state() == "needs_input"


PROMPT_NOTIFICATIONS = pytest.mark.parametrize(
    "notification_type", ["permission_prompt", "elicitation_dialog"]
)


@PROMPT_NOTIFICATIONS
def test_a_notification_of_a_prompt_alone_needs_input(
    session: Session, notification_type: str
) -> None:
    # As for a sandboxed command's network request, which nothing else reports.
    session.report(prompt_submitted())

    session.report(notified(notification_type))

    assert session.state() == "needs_input"


@pytest.mark.parametrize(
    ("answered", "state"),
    [
        (batch_ended(), "working"),
        (prompt_submitted(), "working"),
        (turn_ended(), "ready"),
        (session_start("clear"), "ready"),
    ],
    ids=["batch", "new-prompt", "turns-end", "new-conversation"],
)
def test_a_prompt_known_from_a_notification_is_cleared_like_a_main_agents(
    session: Session, answered: dict[str, Any], state: str
) -> None:
    session.report(prompt_submitted(), notified())

    session.report(answered)

    assert session.state() == state


@PROMPT_NOTIFICATIONS
@pytest.mark.parametrize(
    ("asking", "answering"),
    [
        (permission_asked(), tool_ended()),
        (permission_asked(**SUBAGENT), batch_ended(**SUBAGENT)),
        (input_asked(), input_given()),
    ],
    ids=["mains-prompt", "subagents-prompt", "request-for-input"],
)
def test_a_notification_of_a_prompt_already_recorded_adds_none(
    session: Session,
    notification_type: str,
    asking: dict[str, Any],
    answering: dict[str, Any],
) -> None:
    session.report(prompt_submitted(), asking, notified(notification_type))

    session.report(answering)

    assert session.state() == "working"


@pytest.mark.parametrize("notification_type", ["idle_prompt", "auth_success", "something-new"])
def test_other_notifications_say_nothing_of_the_state(
    session: Session, notification_type: str
) -> None:
    session.report(turn_ended())

    session.report(notified(notification_type))

    assert session.state() == "ready"


@pytest.mark.parametrize("error", ["rate_limit", "billing_error", "server_error", "unknown"])
def test_a_failed_turn_needs_input(session: Session, error: str) -> None:
    session.report(prompt_submitted())

    session.report(turn_failed(error))

    assert session.state() == "needs_input"


def test_a_failed_turn_is_enough_as_a_first_report(session: Session) -> None:
    session.report(turn_failed())

    assert session.state() == "needs_input"


@pytest.mark.parametrize(
    ("clearing", "state"),
    [
        (prompt_submitted(), "working"),
        (session_start("resume"), "ready"),
        (session_start("clear"), "ready"),
    ],
    ids=["new-prompt", "resumed", "cleared"],
)
def test_a_new_prompt_or_conversation_clears_a_failure(
    session: Session, clearing: dict[str, Any], state: str
) -> None:
    session.report(prompt_submitted(), turn_failed())

    session.report(clearing)

    assert session.state() == state


@pytest.mark.parametrize(
    "other",
    [
        turn_ended(),
        tool_ended(),
        batch_ended(),
        batch_ended(**SUBAGENT),
        input_given(),
        session_start("compact"),
    ],
    ids=["turns-end", "tool", "batch", "subagents-batch", "input", "compaction"],
)
def test_nothing_else_clears_a_failure(session: Session, other: dict[str, Any]) -> None:
    session.report(prompt_submitted(), turn_failed())

    session.report(other)

    assert session.state() == "needs_input"


def test_the_time_stays_while_the_session_still_needs_input(session: Session) -> None:
    session.report(prompt_submitted(), permission_asked("Bash"))
    asked = session.listed().reported

    # More to wait for, then less of it.
    session.report(permission_asked("Write", **SUBAGENT), turn_failed(), tool_ended("Bash"))

    assert session.listed().reported == asked

    session.report(prompt_submitted())
    session.report(batch_ended(**SUBAGENT))
    working = session.listed().reported
    assert working.state == "working"
    assert working.since > asked.since


def test_prompts_reported_at_once_are_all_recorded(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(*[permission_asked(f"Tool{n}") for n in range(20)], at_once=True)
    session.report(*[tool_ended(f"Tool{n}") for n in range(19)], at_once=True)
    assert session.state() == "needs_input"

    session.report(tool_ended("Tool19"))
    assert session.state() == "working"


def test_the_time_is_of_when_the_state_began_and_changes_only_with_it(session: Session) -> None:
    def reported(*events: dict[str, Any]) -> tuple[datetime, datetime, datetime]:
        """Report the events. Returns when that began, the state's time after it, and when it
        ended.
        """
        before = datetime.now(UTC)
        session.report(*events)
        return before, session.listed().reported.since, datetime.now(UTC)

    before, ready_since, after = reported(session_start())
    assert before <= ready_since <= after

    # Still ready, whatever says so again.
    _, since, _ = reported(turn_ended(), session_start("resume"))
    assert since == ready_since

    before, working_since, after = reported(prompt_submitted())
    assert before <= working_since <= after

    _, since, _ = reported(prompt_submitted("and another thing"))
    assert since == working_since

    before, since, after = reported(turn_ended())
    assert before <= since <= after


def test_the_state_is_found_again_by_a_new_host(tmux: Tmux, session: Session) -> None:
    session.report(session_start())
    seen = tmux.host().live_sessions()

    # While no cdeck is running, as far as the hooks can tell.
    session.report(prompt_submitted())

    [found] = tmux.host().live_sessions()
    assert found.reported.state == "working"
    assert found.reported.since > seen[0].reported.since


def test_the_state_goes_with_the_session(session: Session) -> None:
    session.report(prompt_submitted())

    session.host.stop(session.task_id)
    assert session.host.live_sessions() == []
    session.host.launch(session.task_id, str(session.directory), new())

    assert session.listed().reported is None


def test_each_session_has_a_state_of_its_own(tmux: Tmux, tmp_path: Path) -> None:
    one = Session(tmux, project_dir(tmp_path, "one"), 1)
    twelve = Session(tmux, project_dir(tmp_path, "twelve"), 12)

    one.report(prompt_submitted())

    assert (one.state(), twelve.state()) == ("working", None)


def test_hooks_running_at_once_leave_one_state_with_one_beginning(session: Session) -> None:
    session.report(session_start())
    seen = {session.listed().reported}

    outcomes = session.send(*[prompt_submitted() for _ in range(40)], at_once=True)

    def look() -> bool:
        seen.add(session.listed().reported)
        return outcomes.exists()

    wait_until(look)
    seen.add(session.listed().reported)
    assert json.loads(outcomes.read_text()) == [SILENT_SUCCESS] * 40
    # Ready until the first hook has had its turn. The others then find the Session at work, and
    # leave the time as it is.
    assert sorted(reported.state for reported in seen) == ["ready", "working"]


def test_the_hooks_are_commands_that_claude_code_gives_5_seconds(
    tmux: Tmux, session: Session
) -> None:
    hooks = [
        hook
        for groups in tmux.settings()["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    ]

    assert hooks
    assert {(hook["type"], hook["timeout"]) for hook in hooks} == {("command", 5)}


def run_stand_in(tmux: Tmux, directory: Path) -> list[str]:
    """The command that runs a stand-in with cdeck's hooks, as another launch of it was given
    them, but outside any launch of cdeck's.
    """
    settings = json.dumps(tmux.settings())
    return ["env", "-C", str(directory), str(tmux.claude), "--settings", settings]


@pytest.mark.parametrize("name", ["mine", "task-7"])
def test_a_hook_writes_nothing_to_a_session_that_is_not_cdecks(
    tmux: Tmux, tmp_path: Path, session: Session, name: str
) -> None:
    outside = StandIn(project_dir(tmp_path, "outside"))
    command = run_stand_in(tmux, outside.directory)
    assert tmux.run("new-session", "-d", "-s", name, "--", *command).returncode == 0
    options = tmux.run("show-options", "-t", f"={name}:").stdout

    outside.report(session_start(), prompt_submitted(), turn_ended())

    assert tmux.run("show-options", "-t", f"={name}:").stdout == options
    assert [(s.task_id, s.reported) for s in session.host.live_sessions()] == [(1, None)]


def test_a_hook_writes_nothing_once_claude_is_in_a_session_of_the_users(
    tmux: Tmux, session: Session
) -> None:
    session.report(prompt_submitted())
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0
    split = tmux.run("split-window", "-d", "-t", "=task-1:", "sleep", "30")
    assert split.returncode == 0
    claude = tmux.run("list-panes", "-t", "=task-1:", "-F", "#{pane_id}").stdout.split()[0]
    assert tmux.run("join-pane", "-d", "-s", claude, "-t", "=mine:").returncode == 0
    options = [tmux.run("show-options", "-t", f"={name}:").stdout for name in ("mine", "task-1")]

    session.report(turn_ended())

    assert options == [
        tmux.run("show-options", "-t", f"={name}:").stdout for name in ("mine", "task-1")
    ]


@pytest.mark.parametrize(
    "environment",
    [{}, {"TMUX": "/nowhere/socket,1,0", "TMUX_PANE": "%0"}],
    ids=["outside-tmux", "tmux-gone"],
)
def test_a_hook_succeeds_silently_where_it_can_record_nothing(
    tmux: Tmux, tmp_path: Path, session: Session, environment: dict[str, str]
) -> None:
    # The user's default server, which a bare `tmux` would find: its pane is not to be touched.
    default = ["tmux", "-f", str(tmux.config)]
    subprocess.run([*default, "new-session", "-d", "-s", "task-1", "sleep", "30"], check=True)
    outside = StandIn(project_dir(tmp_path, "outside"))
    process = subprocess.Popen(
        run_stand_in(tmux, outside.directory), env={**os.environ, **environment}
    )
    try:
        outside.report(session_start(), prompt_submitted(), turn_ended())

        shown = subprocess.run([*default, "show-options", "-t", "=task-1:"], capture_output=True)
        assert shown.returncode == 0 and shown.stdout == b""
        assert session.listed().reported is None
    finally:
        tmux.let_claude_exit()
        process.wait(timeout=10)
        subprocess.run([*default, "kill-server"], check=True)
