"""Session state, from the hooks a Session is launched with to what the Session host reports.

The stand-in `claude` runs the hook commands it was given through `--settings`, fed with events
like those recorded from Claude Code, in a real tmux on a private socket.
"""

import base64
import json
import os
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hook_events import (
    HELPER,
    OTHER_SUBAGENT,
    SILENT_SUCCESS,
    SUBAGENT,
    Session,
    StandIn,
    background_task,
    batch_ended,
    event,
    input_asked,
    input_given,
    monitor_started,
    notified,
    permission_asked,
    powershell_started,
    prompt_submitted,
    session_start,
    shell_started,
    subagent_ended,
    subagent_started,
    subagent_task,
    tool_ended,
    turn_ended,
    turn_failed,
)
from test_sync_timer import wait_until
from tmux_server import CONVERSATION_ID, Tmux, new, project_dir

from cdeck.agents.reporting import RECORD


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


def compact(session: Session) -> None:
    """Have a manual `/compact` run from beginning to end."""
    session.report(pre_compact(), session_start("compact"), post_compact())


@pytest.mark.parametrize(
    "going",
    [
        [subagent_started(SUBAGENT)],
        [subagent_started(SUBAGENT), turn_ended(subagent_task(SUBAGENT))],
        # Known from the turn's end alone, as by a record an earlier version of cdeck began.
        [turn_ended(subagent_task(SUBAGENT))],
        [
            subagent_started(SUBAGENT),
            subagent_started(OTHER_SUBAGENT),
            subagent_ended(SUBAGENT, subagent_task(SUBAGENT), subagent_task(OTHER_SUBAGENT)),
        ],
    ],
    ids=["started", "left-running", "listed", "one-of-two-ended"],
)
def test_a_manual_compaction_with_a_subagent_running_ends_working(
    session: Session, going: list[dict[str, Any]]
) -> None:
    session.report(prompt_submitted(), *going)

    compact(session)
    assert session.state() == "working"

    session.report(prompt_submitted("the subagents have finished"), turn_ended())
    compact(session)
    assert session.state() == "ready"


@pytest.mark.parametrize(
    ("kind", "started"),
    [("shell", shell_started), ("shell", powershell_started), ("monitor", monitor_started)],
    ids=["shell", "powershell", "monitor"],
)
@pytest.mark.parametrize("turn_since", [False, True], ids=["no-turns-end", "after-a-turns-end"])
def test_a_manual_compaction_with_a_subagents_background_work_running_ends_working(
    session: Session, kind: str, started: Callable[..., dict[str, Any]], turn_since: bool
) -> None:
    task = background_task(kind, "b7x2")
    session.report(
        prompt_submitted(),
        subagent_started(SUBAGENT),
        started("b7x2", **SUBAGENT),
        subagent_ended(SUBAGENT, task),
    )
    if turn_since:
        session.report(turn_ended(task))

    compact(session)
    assert session.state() == "working"

    session.report(turn_ended())
    assert session.state() == "ready"
    compact(session)
    assert session.state() == "ready"


@pytest.mark.parametrize(
    "meanwhile",
    [
        [subagent_started(SUBAGENT)],
        [subagent_started(SUBAGENT), subagent_ended(SUBAGENT)],
        [shell_started("b7x2", **SUBAGENT)],
    ],
    ids=["subagent", "subagent-that-ended-too", "background-work"],
)
def test_a_manual_compaction_during_which_subagent_work_begins_ends_working(
    session: Session, meanwhile: list[dict[str, Any]]
) -> None:
    session.report(session_start(), pre_compact())

    session.report(*meanwhile, session_start("compact"), post_compact())

    assert session.state() == "working"


def test_a_subagent_that_ends_during_a_manual_compaction_leaves_it_working_until_a_turn_ends(
    session: Session,
) -> None:
    session.report(prompt_submitted(), subagent_started(SUBAGENT), pre_compact())

    session.report(subagent_ended(SUBAGENT), session_start("compact"), post_compact())
    assert session.state() == "working"

    session.report(turn_ended())
    assert session.state() == "ready"


def subagent_ended_listing_nothing(agent: dict[str, str]) -> dict[str, Any]:
    """A `SubagentStop` event without a list of background tasks."""
    ended = subagent_ended(agent)
    del ended["background_tasks"]
    return ended


@pytest.mark.parametrize(
    "over",
    [
        [shell_started("b7x2", **SUBAGENT)],
        [shell_started("b7x2", **SUBAGENT), subagent_ended_listing_nothing(SUBAGENT)],
        [subagent_started(SUBAGENT)],  # killed, with no end of its own reported
    ],
    ids=["shell", "shell-after-its-subagent", "subagent"],
)
@pytest.mark.parametrize(
    "listed",
    [[], [background_task("shell", "b7x2", "completed"), subagent_task(SUBAGENT, "killed")]],
    ids=["not-listed", "listed-not-running"],
)
def test_a_subagents_end_drops_the_work_it_does_not_list_as_running(
    session: Session, over: list[dict[str, Any]], listed: list[dict[str, str]]
) -> None:
    session.report(prompt_submitted(), *over, subagent_started(OTHER_SUBAGENT))

    session.report(subagent_ended(OTHER_SUBAGENT, subagent_task(OTHER_SUBAGENT), *listed))
    compact(session)

    assert session.state() == "ready"


@pytest.mark.parametrize(
    ("going", "listed"),
    [
        (shell_started("b7x2", **SUBAGENT), background_task("shell", "b7x2")),
        (subagent_started(SUBAGENT), subagent_task(SUBAGENT)),
    ],
    ids=["shell", "subagent"],
)
def test_a_subagents_end_keeps_the_work_it_lists_as_running(
    session: Session, going: dict[str, Any], listed: dict[str, str]
) -> None:
    session.report(prompt_submitted(), going, subagent_started(OTHER_SUBAGENT))

    session.report(subagent_ended(OTHER_SUBAGENT, listed))
    compact(session)

    assert session.state() == "working"


def test_a_subagents_end_that_lists_nothing_drops_only_that_subagent(session: Session) -> None:
    session.report(prompt_submitted(), subagent_started(SUBAGENT), subagent_started(OTHER_SUBAGENT))

    session.report(subagent_ended_listing_nothing(SUBAGENT))
    compact(session)
    assert session.state() == "working"

    session.report(subagent_ended_listing_nothing(OTHER_SUBAGENT))
    compact(session)
    assert session.state() == "ready"


def test_a_subagents_end_adds_no_work(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(subagent_ended(SUBAGENT, subagent_task(OTHER_SUBAGENT)))
    compact(session)

    assert session.state() == "ready"


def test_a_turn_that_ends_during_a_manual_compaction_with_nothing_left_ends_it_ready(
    session: Session,
) -> None:
    session.report(prompt_submitted(), subagent_started(SUBAGENT), pre_compact())

    session.report(turn_ended(), session_start("compact"), post_compact())

    assert session.state() == "ready"


@pytest.mark.parametrize(
    "before",
    [
        [turn_ended()],
        # Interrupted turns, which Claude Code reports nothing of.
        [],
        [subagent_started(SUBAGENT), subagent_ended(SUBAGENT)],
        [shell_started("m4in"), monitor_started("m1")],
        [turn_ended(background_task("shell", "m4in"), background_task("monitor", "m1"))],
        [subagent_started(HELPER)],
    ],
    ids=[
        "turn-ended",
        "interrupted",
        "interrupted-after-a-subagent",
        "main-agents-work-started",
        "main-agents-work-listed",
        "claude-codes-own-agent",
    ],
)
def test_a_manual_compaction_with_no_subagent_work_going_ends_ready(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(prompt_submitted(), *before)

    compact(session)

    assert session.state() == "ready"


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_manual_compaction_knows_of_subagent_work_from_an_earlier_conversation(
    session: Session, source: str
) -> None:
    session.report(prompt_submitted(), shell_started("b7x2", **SUBAGENT), session_start(source))

    compact(session)

    assert session.state() == "working"


def test_a_record_written_by_an_earlier_version_still_loads(tmux: Tmux, session: Session) -> None:
    earlier = {
        "activity": "working",
        "prompts": [],
        "failed": False,
        "conversation": CONVERSATION_ID,
        "prompted": True,
        "subagent_tasks": ["b7x2"],
    }
    encoded = base64.b64encode(json.dumps(earlier).encode()).decode()
    assert tmux.run("set-option", "-p", "-t", "=task-1:", RECORD, encoded).returncode == 0

    session.report(post_compact())

    assert session.state() == "ready"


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


# The kinds of background task a subagent can wait on, with the event of a call that starts one.
BACKGROUND_WORK = pytest.mark.parametrize(
    ("kind", "started"),
    [("shell", shell_started), ("shell", powershell_started), ("monitor", monitor_started)],
    ids=["shell", "powershell", "monitor"],
)
Started = Callable[..., dict[str, Any]]


@BACKGROUND_WORK
def test_the_session_stays_at_work_while_a_subagent_waits_on_background_work_and_resumes(
    session: Session, kind: str, started: Started
) -> None:
    subagent = subagent_task(SUBAGENT)
    task = background_task(kind, "b7x2")
    # As recorded from Claude Code 2.1.332, but for PowerShell: see `powershell_started`.
    steps = [
        prompt_submitted(),
        subagent_started(SUBAGENT),
        turn_ended(subagent),
        started("b7x2", **SUBAGENT),
        batch_ended(**SUBAGENT),
        prompt_submitted("a message from the subagent"),
        subagent_ended(SUBAGENT, subagent, task),
        turn_ended(task),  # the idle subagent is not listed
        subagent_ended(HELPER, task),
        subagent_started(SUBAGENT),
        tool_ended("Read", **SUBAGENT),
        batch_ended(**SUBAGENT),
        prompt_submitted("another message from the subagent"),
        turn_ended(subagent),
        subagent_ended(SUBAGENT, subagent),
    ]

    for step in steps:
        session.report(step)
        assert session.state() == "working", step

    session.report(prompt_submitted("the subagent has finished"), turn_ended())
    assert session.state() == "ready"


@BACKGROUND_WORK
@pytest.mark.parametrize("status", ["pending", "completed", "failed", "killed"])
def test_a_subagents_background_work_that_is_not_running_leaves_the_session_ready(
    session: Session, kind: str, started: Started, status: str
) -> None:
    session.report(prompt_submitted(), started("b7x2", **SUBAGENT))

    session.report(turn_ended(background_task(kind, "b7x2", status)))

    assert session.state() == "ready"


@BACKGROUND_WORK
def test_the_main_agents_background_work_leaves_the_session_ready(
    session: Session, kind: str, started: Started
) -> None:
    mine = background_task(kind, "main1")
    session.report(prompt_submitted(), started("main1"))

    session.report(turn_ended(mine))
    assert session.state() == "ready"

    # Nor while a subagent's, no longer listed, is remembered.
    session.report(prompt_submitted(), started("sub1", **SUBAGENT))
    session.report(turn_ended(mine, background_task(kind, "sub1")))
    assert session.state() == "working"

    session.report(turn_ended(mine))
    assert session.state() == "ready"


def test_a_subagents_background_work_is_known_across_prompts_turns_and_compaction(
    session: Session,
) -> None:
    task = background_task("shell", "b7x2")
    session.report(prompt_submitted(), shell_started("b7x2", **SUBAGENT))
    session.report(shell_started("m4in"), monitor_started("m1", **OTHER_SUBAGENT))

    session.report(prompt_submitted(), turn_ended(), prompt_submitted(), turn_ended(task))
    assert session.state() == "working"

    for trigger in ("auto", "manual"):
        session.report(pre_compact(trigger), session_start("compact"), post_compact(trigger))
        session.report(prompt_submitted(), turn_ended(task))
        assert session.state() == "working"


@BACKGROUND_WORK
@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_subagents_background_work_is_still_known_in_a_conversation_begun_since(
    session: Session, kind: str, started: Started, source: str
) -> None:
    task = background_task(kind, "b7x2")
    session.report(prompt_submitted(), started("b7x2", **SUBAGENT), turn_ended(task))

    session.report(session_start(source))
    assert session.state() == "ready"

    session.report(prompt_submitted(), turn_ended(task))
    assert session.state() == "working"

    session.report(turn_ended())
    assert session.state() == "ready"


@pytest.mark.parametrize(
    "call",
    [
        tool_ended("Bash", tool_response={"stdout": "done", "stderr": ""}, **SUBAGENT),
        tool_ended("PowerShell", tool_response={"stdout": "done", "stderr": ""}, **SUBAGENT),
        tool_ended("TaskUpdate", tool_response={"taskId": "b7x2"}, **SUBAGENT),
        tool_ended("mcp__tracker__create", tool_response="b7x2", **SUBAGENT),
        tool_ended("Bash", "PostToolUseFailure", error="Exit code 1", **SUBAGENT),
    ],
    ids=[
        "foreground-command",
        "foreground-powershell-command",
        "another-tools-task-id",
        "text-response",
        "failed-call",
    ],
)
def test_a_subagents_call_that_starts_no_background_work_counts_for_nothing(
    session: Session, call: dict[str, Any]
) -> None:
    session.report(prompt_submitted(), call)

    session.report(turn_ended(background_task("shell", "b7x2")))

    assert session.state() == "ready"


def test_background_work_reported_at_once_is_all_known(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(*[shell_started(f"b{n}", **SUBAGENT) for n in range(20)], at_once=True)

    for n in range(20):
        session.report(prompt_submitted())
        session.report(turn_ended(background_task("shell", f"b{n}")))
        assert session.state() == "working"


@pytest.mark.parametrize(
    "before", [[], [prompt_submitted(), turn_ended()]], ids=["no-record", "ready"]
)
def test_a_subagent_starting_or_resuming_puts_the_session_to_work(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(*before)

    session.report(subagent_started(SUBAGENT))

    assert session.state() == "working"


@pytest.mark.parametrize("before", [[], [turn_ended()]], ids=["no-record", "ready"])
def test_a_helper_agents_start_is_ignored(session: Session, before: list[dict[str, Any]]) -> None:
    session.report(*before)
    reported = session.listed().reported

    session.report(subagent_started(HELPER))

    assert session.listed().reported == reported


@pytest.mark.parametrize(
    ("waiting", "clearing"),
    [
        (permission_asked(), batch_ended()),
        (permission_asked(**OTHER_SUBAGENT), batch_ended(**OTHER_SUBAGENT)),
        (permission_asked(**SUBAGENT), batch_ended(**SUBAGENT)),
        (turn_failed(), None),
    ],
    ids=["mains-prompt", "anothers-prompt", "own-prompt", "failed-turn"],
)
def test_a_subagent_starting_leaves_the_session_needing_input(
    session: Session, waiting: dict[str, Any], clearing: dict[str, Any] | None
) -> None:
    session.report(turn_ended(), waiting)
    asked = session.listed().reported

    session.report(subagent_started(SUBAGENT))

    assert session.listed().reported == asked
    assert session.state() == "needs_input"
    if clearing:
        session.report(clearing)
        assert session.state() == "working"


def test_a_session_with_a_record_from_an_earlier_version_of_cdeck_goes_on(
    tmux: Tmux, session: Session
) -> None:
    # As such a version left it, knowing nothing of subagents' background work.
    earlier = {
        "activity": "working",
        "prompts": [],
        "failed": False,
        "conversation": CONVERSATION_ID,
        "prompted": True,
    }
    encoded = base64.b64encode(json.dumps(earlier).encode()).decode()
    assert tmux.run("set-option", "-p", "-t", "=task-1:", RECORD, encoded).returncode == 0
    task = background_task("shell", "b7x2")

    session.report(turn_ended(task))
    assert session.state() == "ready"

    session.report(prompt_submitted(), shell_started("b7x2", **SUBAGENT), turn_ended(task))
    assert session.state() == "working"


def test_a_record_too_long_for_a_tmux_command_argument_is_still_brought_up_to_date(
    tmux: Tmux, session: Session
) -> None:
    # As after far more background work than tmux takes in a command, which is about 16 KiB.
    tasks = [f"task{number:05}" for number in range(3000)]
    long = {
        "activity": "ready",
        "prompts": [],
        "failed": False,
        "conversation": CONVERSATION_ID,
        "prompted": False,
        "subagent_tasks": tasks,
        "subagent_work": [],
        "subagent_work_in_compaction": False,
    }
    encoded = base64.b64encode(json.dumps(long).encode()).decode()
    # Given on standard input, as it is too long to be an argument.
    given = f"set-option -p -t =task-1: {RECORD} {encoded}\n"
    assert tmux.run("source-file", "-", input=given).returncode == 0

    session.report(prompt_submitted())

    assert session.state() == "working"
    assert session.listed().conversation_id == CONVERSATION_ID
    stored = tmux.run("show-options", "-pv", "-t", "=task-1:", RECORD).stdout
    assert json.loads(base64.b64decode(stored)) == {
        **long,
        "activity": "working",
        "prompted": True,
        "main_turn_over": False,
    }

    # The conversation is emptied too, until a prompt is sent in the one just begun.
    session.report(session_start("clear"))

    assert session.state() == "ready"
    assert session.listed().conversation_id is None


@pytest.mark.parametrize("tool", ["Bash", "AskUserQuestion", "ExitPlanMode"])
def test_a_permission_prompt_a_question_or_a_plan_to_approve_needs_input(
    session: Session, tool: str
) -> None:
    session.report(session_start(), prompt_submitted())

    session.report(permission_asked(tool))

    assert session.state() == "needs_input"


TOOL_ENDINGS = pytest.mark.parametrize("ending", ["PostToolUse", "PostToolUseFailure"])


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


def test_a_hook_writes_nothing_on_a_tmux_session_that_claude_is_moved_into(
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


def main_turn_over(session: Session) -> bool | None:
    return session.listed().main_turn_over


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_conversation_just_begun_has_no_turn_under_way(session: Session, source: str) -> None:
    session.report(prompt_submitted())

    session.report(session_start(source))

    assert main_turn_over(session) is True


def test_the_main_turn_is_under_way_from_a_prompt_until_it_ends(session: Session) -> None:
    assert main_turn_over(session) is None

    session.report(session_start(), prompt_submitted())
    assert main_turn_over(session) is False

    session.report(turn_ended())
    assert main_turn_over(session) is True

    session.report(prompt_submitted())
    assert main_turn_over(session) is False


@pytest.mark.parametrize(
    "of_a_subagent",
    [
        [subagent_started(SUBAGENT)],
        [tool_ended(**SUBAGENT)],
        [tool_ended(ending="PostToolUseFailure", **SUBAGENT)],
        [shell_started("b7x2", **SUBAGENT)],
        [batch_ended(**SUBAGENT)],
        [permission_asked(**SUBAGENT)],
        [turn_ended(**SUBAGENT)],
        [event("StopFailure", error="rate_limit", **SUBAGENT)],
        [subagent_ended(SUBAGENT)],
        [subagent_started(HELPER), subagent_ended(HELPER)],
    ],
    ids=[
        "start",
        "tool",
        "failed-tool",
        "background-shell",
        "batch",
        "prompt",
        "turn-end",
        "failed-turn",
        "end",
        "helper",
    ],
)
@pytest.mark.parametrize("over", [True, False], ids=["over", "under-way"])
def test_a_subagents_events_say_nothing_of_the_main_turn(
    session: Session, of_a_subagent: list[dict[str, Any]], over: bool
) -> None:
    running = subagent_task(SUBAGENT)
    session.report(prompt_submitted(), subagent_started(SUBAGENT))
    if over:
        session.report(turn_ended(running))
        assert session.state() == "working"  # while the main turn is over

    session.report(*of_a_subagent)

    assert main_turn_over(session) is over


def test_the_prompt_sent_when_background_work_finishes_begins_a_main_turn(
    session: Session,
) -> None:
    running = subagent_task(SUBAGENT)
    session.report(prompt_submitted(), subagent_started(SUBAGENT), turn_ended(running))
    session.report(subagent_ended(SUBAGENT))

    session.report(prompt_submitted("<task-notification>done</task-notification>"))
    assert main_turn_over(session) is False

    session.report(turn_ended())
    assert (main_turn_over(session), session.state()) == (True, "ready")


@pytest.mark.parametrize(
    "of_the_main_agent",
    [tool_ended(), tool_ended(ending="PostToolUseFailure"), batch_ended()],
    ids=["tool", "failed-tool", "batch"],
)
def test_a_tool_the_main_agent_ran_shows_its_turn_under_way(
    session: Session, of_the_main_agent: dict[str, Any]
) -> None:
    session.report(session_start())

    session.report(of_the_main_agent)

    assert main_turn_over(session) is False


def test_a_failed_turn_is_over(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(turn_failed())

    assert (main_turn_over(session), session.state()) == (True, "needs_input")


def test_clearing_with_a_subagent_running_leaves_no_turn_under_way(session: Session) -> None:
    session.report(prompt_submitted(), subagent_started(SUBAGENT))

    session.report(session_start("clear"))

    assert main_turn_over(session) is True


def test_a_manual_compaction_is_a_main_turn_until_it_has_finished(session: Session) -> None:
    session.report(prompt_submitted(), subagent_started(SUBAGENT))
    session.report(turn_ended(subagent_task(SUBAGENT)))

    session.report(pre_compact())
    assert main_turn_over(session) is False
    session.report(session_start("compact"))
    assert main_turn_over(session) is False

    session.report(post_compact())
    assert (main_turn_over(session), session.state()) == (True, "working")


@pytest.mark.parametrize("over", [True, False], ids=["over", "under-way"])
def test_automatic_compaction_says_nothing_of_the_main_turn(session: Session, over: bool) -> None:
    session.report(prompt_submitted(), *([turn_ended()] if over else []))

    for step in (pre_compact("auto"), session_start("compact"), post_compact("auto")):
        session.report(step)
        assert main_turn_over(session) is over


def test_a_record_from_an_earlier_version_says_nothing_of_the_main_turn_until_an_event_does(
    tmux: Tmux, session: Session
) -> None:
    earlier = {
        "activity": "working",
        "prompts": [],
        "failed": False,
        "conversation": CONVERSATION_ID,
        "prompted": True,
        "subagent_tasks": [],
        "subagent_work": [],
        "subagent_work_in_compaction": False,
    }
    encoded = base64.b64encode(json.dumps(earlier).encode()).decode()
    assert tmux.run("set-option", "-p", "-t", "=task-1:", RECORD, encoded).returncode == 0

    session.report(subagent_started(SUBAGENT))
    assert main_turn_over(session) is None

    session.report(turn_ended(subagent_task(SUBAGENT)))
    assert main_turn_over(session) is True
