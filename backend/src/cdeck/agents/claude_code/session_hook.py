"""One of the Claude Code adapter's programs that run inside a Session: the hook cdeck gives its
`claude`, which records the Session state and the conversation on the Agent's tmux pane
(ADR-0005), and saves the exchange of the last finished turn (ADR-0006) and a log of the last
turns (ADR-0072) in files, all through `cdeck.agents.reporting`.

Claude Code runs this file as a program, with cdeck's interpreter, for each event it names, with
the event as JSON on standard input and waits for it. So it imports only the standard library and
that module, and little of them.
"""

import base64
import copy
import json
import os
import sys
import time
from typing import Literal, NamedTuple, TypedDict, cast

if __package__:
    from cdeck.agents import reporting
else:  # run by path, as a Session does, with nothing of cdeck's to be found
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import reporting  # ty: ignore[import-not-found]  # the path is added above, at run time

Activity = Literal["working", "ready"]  # what Claude Code does while no prompt or failure waits

# Claude Code's events that say something of the Session, by the names it gives them.
CONVERSATION_BEGAN = "SessionStart"
PROMPT_SUBMITTED = "UserPromptSubmit"
TURN_ENDED = "Stop"  # Claude Code's name for it: nothing to do with Stop, which ends a Session
TURN_FAILED = "StopFailure"  # an API error ended the turn
SUBAGENT_BEGAN = "SubagentStart"  # also when one resumes
SUBAGENT_ENDED = "SubagentStop"
COMPACTION_BEGAN = "PreCompact"
COMPACTION_ENDED = "PostCompact"
PERMISSION_ASKED = "PermissionRequest"  # a permission prompt, a question or a plan to approve
INPUT_ASKED = "Elicitation"  # an MCP server asks the user for input
INPUT_GIVEN = "ElicitationResult"
NOTIFIED = "Notification"
TOOL_ENDED = ("PostToolUse", "PostToolUseFailure")
BATCH_ENDED = "PostToolBatch"  # every tool call of a batch is over
EVENTS = (
    CONVERSATION_BEGAN,
    PROMPT_SUBMITTED,
    TURN_ENDED,
    TURN_FAILED,
    SUBAGENT_BEGAN,
    SUBAGENT_ENDED,
    COMPACTION_BEGAN,
    COMPACTION_ENDED,
    PERMISSION_ASKED,
    INPUT_ASKED,
    INPUT_GIVEN,
    NOTIFIED,
    *TOOL_ENDED,
    BATCH_ENDED,
)
# "elicitation_url_dialog" is left out on purpose: an MCP server's request for input is tracked
# through the Elicitation hook (INPUT_ASKED), so counting that notification would matter only if
# the hook were missed. Do not add it.
PROMPT_NOTIFICATIONS = ("permission_prompt", "elicitation_dialog")  # its types that tell of one
# The tools that start background work, each with the key of its response that holds the id of the
# task a call started.
STARTED_TASK_KEYS = {
    "Bash": "backgroundTaskId",
    "PowerShell": "backgroundTaskId",
    "Monitor": "taskId",
}


class InputRequest(NamedTuple):
    """An MCP server's request for input. A record stores it as a JSON array, in this order."""

    server: str | None  # the server's name
    id: str | None  # the request's id, if it has one


class Prompt(TypedDict):
    """An unanswered prompt."""

    agent: str | None  # the id of the agent it belongs to; None for the main one
    tool: str | None  # the tool whose run answers it, if one does
    request: InputRequest | None  # for an MCP server's request for input


class Record(TypedDict):
    """What a Session has reported."""

    activity: Activity | None  # None until something is reported
    prompts: list[Prompt]  # the unanswered ones
    failed: bool  # whether the last turn did
    conversation: str | None  # the id of Claude Code's current one; None until it says which
    prompted: bool  # whether a prompt has been sent in that conversation
    subagent_tasks: list[str]  # ids of the background shells and monitors subagents have started
    subagent_work: list[str]  # ids of the subagents, and of those tasks, that are still going
    # Whether any of that has been going since the last manual compaction began.
    subagent_work_in_compaction: bool
    # Whether the main agent's turn is over, which neither `activity` nor the state tells while
    # subagents work. None in a record an earlier version of cdeck began, until an event says.
    main_turn_over: bool | None


def record_after(before: Record | None, event: dict) -> Record | None:
    """The Session's record once the event has happened; None while there is none."""
    after = copy.deepcopy(before) if before else _empty_record()
    name = event.get("hook_event_name")
    agent = event.get("agent_id")  # None for the main agent
    if name == CONVERSATION_BEGAN:
        # Compaction begins the conversation anew in the middle of whatever Claude is doing.
        if event.get("source") != "compact":
            # A subagent's background work goes on, even through `/clear`.
            subagent_tasks, subagent_work = after["subagent_tasks"], after["subagent_work"]
            after = _empty_record()
            after["subagent_tasks"], after["subagent_work"] = subagent_tasks, subagent_work
            after["activity"] = "ready"
            after["main_turn_over"] = True
            after["conversation"] = event.get("session_id")
    elif name == PROMPT_SUBMITTED:
        after["conversation"] = event.get("session_id")
        after["prompted"] = True
        after["activity"] = "working"
        after["main_turn_over"] = False
        after["failed"] = False
        _clear_prompts(after, None)
    elif name == TURN_ENDED and agent is None:  # the main agent's turn
        running = [t for t in event.get("background_tasks", []) if t.get("status") == "running"]
        # Subagents still running are still the Session's work, and so are the shells and monitors
        # they started: one waiting on those is not listed itself. The main agent's are not.
        after["subagent_work"] = [
            task.get("id")
            for task in running
            if task.get("type") == "subagent" or task.get("id") in after["subagent_tasks"]
        ]
        after["activity"] = "working" if after["subagent_work"] else "ready"
        after["main_turn_over"] = True
        # Should it end during a compaction, what it finds is what counts.
        after["subagent_work_in_compaction"] = bool(after["subagent_work"])
        # The main agent's prompts go, and those of agents no longer running: nothing else may
        # ever tell of one that was denied or interrupted.
        listed = {task.get("id") for task in running}
        after["prompts"] = [prompt for prompt in after["prompts"] if prompt["agent"] in listed]
    elif name == TURN_FAILED:
        after["failed"] = True
        _at_work(after)
        if agent is None:
            after["main_turn_over"] = True
    elif name == SUBAGENT_BEGAN:
        # One without a type is an agent Claude Code runs for its own ends, as after every turn.
        if event.get("agent_type"):
            after["activity"] = "working"  # even if the main agent's turn has ended
            _note_subagent_work(after, cast("str", agent))  # a subagent's event has one
    elif name == SUBAGENT_ENDED:
        if event.get("agent_type"):  # not one of Claude Code's own
            _clear_prompts(after, agent)
            _drop_ended_subagent_work(after, agent, event)
    elif name in (COMPACTION_BEGAN, COMPACTION_ENDED):
        # Automatic compaction happens in the middle of whatever Claude is doing.
        if event.get("trigger") == "manual":
            if name == COMPACTION_BEGAN:  # the user is back, as with a prompt
                after["activity"] = "working"
                after["main_turn_over"] = False
                after["failed"] = False
                _clear_prompts(after, None)
                after["subagent_work_in_compaction"] = bool(after["subagent_work"])
            else:
                # What ended meanwhile counts too: a turn's end is what says nothing is left.
                after["activity"] = "working" if after["subagent_work_in_compaction"] else "ready"
                after["main_turn_over"] = True
    elif name == PERMISSION_ASKED:
        _ask(after, _tool_prompt(agent, event))
    elif name == INPUT_ASKED:
        _ask(after, _input_prompt(agent, event))
    elif name == NOTIFIED:
        # It follows a prompt by some seconds, so it adds one only where nothing else told of it,
        # as with a sandboxed command's network request.
        if event.get("notification_type") in PROMPT_NOTIFICATIONS and not after["prompts"]:
            _ask(after, Prompt(agent=None, tool=None, request=None))
    elif name == INPUT_GIVEN:
        _answer(after, _input_prompt(agent, event))
    elif name in TOOL_ENDED:
        _answer(after, _tool_prompt(agent, event))
        if agent is None:
            _main_agent_at_work(after)
        else:
            _note_subagent_task(after, event)
    elif name == BATCH_ENDED:
        _clear_prompts(after, agent)
        if agent is None:
            _main_agent_at_work(after)
    return None if after["activity"] is None else after


def state_of(record: Record) -> reporting.SessionState | None:
    """The Session state the record amounts to."""
    return "needs_input" if record["failed"] or record["prompts"] else record["activity"]


def prompted_conversation(record: Record) -> str | None:
    """The id of the current conversation, if a prompt has been sent in it."""
    return record["conversation"] if record["prompted"] else None


def _encode_record(record: Record) -> str:
    """The value of the `reporting.RECORD` option, from which the Session state follows: the
    record as JSON, in base64.
    """
    # In base64, as tmux would not give back every character of a name as it was.
    return base64.b64encode(json.dumps(record).encode()).decode()


def _decode_record(value: str) -> Record:
    record = json.loads(base64.b64decode(value))
    # An earlier version of cdeck may have written none of these.
    record.setdefault("subagent_tasks", [])
    record.setdefault("subagent_work", [])
    record.setdefault("subagent_work_in_compaction", False)
    record.setdefault("main_turn_over", None)
    for prompt in record["prompts"]:
        if prompt["request"] is not None:  # an array in JSON
            prompt["request"] = InputRequest(*prompt["request"])
    return record


def _empty_record() -> Record:
    return Record(
        activity=None,
        prompts=[],
        failed=False,
        conversation=None,
        prompted=False,
        subagent_tasks=[],
        subagent_work=[],
        subagent_work_in_compaction=False,
        main_turn_over=None,
    )


def _at_work(record: Record) -> None:
    """Note that Claude Code is at work, if nothing has said what it does: only then can it ask
    for something or have a turn fail.
    """
    record["activity"] = record["activity"] or "working"


def _main_agent_at_work(record: Record) -> None:
    """Note that a tool of the main agent's has run, so its turn is under way."""
    record["activity"] = "working"
    record["main_turn_over"] = False


def _tool_prompt(agent: str | None, event: dict) -> Prompt:
    return Prompt(agent=agent, tool=event.get("tool_name"), request=None)


def _input_prompt(agent: str | None, event: dict) -> Prompt:
    request = InputRequest(event.get("mcp_server_name"), event.get("elicitation_id"))
    return Prompt(agent=agent, tool=None, request=request)


def _ask(record: Record, prompt: Prompt) -> None:
    record["prompts"].append(prompt)
    _at_work(record)


def _answer(record: Record, prompt: Prompt) -> None:
    if prompt in record["prompts"]:
        record["prompts"].remove(prompt)  # only one, should several be alike


def _note_subagent_task(record: Record, event: dict) -> None:
    """Note the background shell or monitor a subagent's tool call started, if it did. Nothing
    else tells whose it is. It is kept for as long as the record, as the task may be listed long
    after, even in another conversation.
    """
    key = STARTED_TASK_KEYS.get(event.get("tool_name"))
    response = event.get("tool_response")
    if key is None or not isinstance(response, dict):
        return
    task = response.get(key)  # absent for a command run in the foreground
    if task is None:
        return
    if task not in record["subagent_tasks"]:
        record["subagent_tasks"].append(task)
    _note_subagent_work(record, task)


def _note_subagent_work(record: Record, id: str) -> None:
    """Note that the subagent, or the background task of one, is going."""
    if id not in record["subagent_work"]:
        record["subagent_work"].append(id)
    record["subagent_work_in_compaction"] = True


def _drop_ended_subagent_work(record: Record, agent: str | None, event: dict) -> None:
    """Drop the subagent that has ended, and whatever else its event shows to be over: it lists
    every background task of the Session, if it lists any. What it has left running stays.
    """
    work = [id for id in record["subagent_work"] if id != agent]  # listed as running even so
    if "background_tasks" in event:
        running = {t.get("id") for t in event["background_tasks"] if t.get("status") == "running"}
        work = [id for id in work if id in running]
    record["subagent_work"] = work


def _clear_prompts(record: Record, agent: str | None) -> None:
    """Drop every prompt of the agent."""
    record["prompts"] = [prompt for prompt in record["prompts"] if prompt["agent"] != agent]


def save_exchange(destination: reporting.ExchangeDestination, event: dict) -> None:
    """Save what the event tells of an exchange of the main agent: a prompt as it is sent, and the
    exchange once its turn has finished with a reply, in place of the one before. Nothing else
    touches what is saved, so a turn that fails or is interrupted leaves the exchange before it.
    Both go into the log of turns too, whatever the prompt is: cdeck tells what sent it.
    """
    if event.get("agent_id") is not None:  # a subagent's
        return
    name = event.get("hook_event_name")
    if name == PROMPT_SUBMITTED:
        reporting.save_prompt(destination, event.get("prompt", ""))
        reporting.log_prompt(destination, event.get("prompt", ""), event.get("session_id"))
    elif name == TURN_ENDED:
        reporting.save_exchange(destination, event.get("last_assistant_message"))
        reporting.log_reply(destination, event.get("last_assistant_message"))


def record_event(tmux: str, event: dict) -> None:
    """Bring the record on the tmux pane this runs in up to date with the event, if it is the
    Agent's pane of one of cdeck's Sessions, and with it the Session state and the conversation.
    The state's time stays unless the state changes, and so does the main turn's.
    """
    options = (reporting.STATE, reporting.RECORD, reporting.MAIN_TURN)
    with reporting.own_pane(tmux, *options) as found:
        if found is None:
            return
        pane, [state, recorded, main_turn] = found
        before = _decode_record(recorded) if recorded else None
        after = record_after(before, event)
        if after is None or after == before:
            return
        changes = {reporting.RECORD: _encode_record(after)}
        changes[reporting.CONVERSATION] = prompted_conversation(after) or ""
        shown_turn = reporting.decode_main_turn(main_turn)
        if shown_turn is None or shown_turn[0] != after["main_turn_over"]:
            main_turn = reporting.encode_main_turn(after["main_turn_over"], time.time())
        changes[reporting.MAIN_TURN] = main_turn
        now = state_of(after)
        shown = reporting.decode_state(state)
        # Written even when it stays, with its time: what was read may still be on the tmux
        # session of a Session launched by an earlier version of cdeck, where a move leaves it.
        if shown is None or shown[0] != now:
            state = reporting.encode_state(now, time.time())
        changes[reporting.STATE] = state
        reporting.set_options(tmux, pane, changes)


def main(tmux: str, *saving: str) -> None:
    """Report the event on standard input. `saving` is a `reporting.ExchangeDestination`, as
    text. A Session launched by an earlier version of cdeck was given none, and saves no exchange.
    """
    event = json.load(sys.stdin)
    try:
        if saving:
            directory, key, task_id, launched_at = saving
            destination = reporting.ExchangeDestination(
                directory, key, int(task_id), float(launched_at)
            )
            save_exchange(destination, event)  # first: it is to be saved even if tmux has gone
    finally:
        record_event(tmux, event)


# The arguments are the path of tmux, then a `reporting.ExchangeDestination`.
if __name__ == "__main__":
    main(*sys.argv[1:])
