"""The part of the Session host adapter that runs inside a Session: the hook cdeck gives its
`claude`, which records the Session state and the conversation on the Session's own tmux session
(ADR-0005), and saves the exchange of the last finished turn in a file (ADR-0006).

Claude Code runs this file as a program, with cdeck's interpreter, for each event it names, with
the event as JSON on standard input and waits for it. So it imports only the standard library,
and little of it.
"""

import base64
import contextlib
import copy
import fcntl
import json
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import Literal, NamedTuple, TypedDict, get_args

Activity = Literal["working", "ready"]  # what Claude Code does while no prompt or failure waits
SessionState = Literal[Activity, "needs_input"]

# A tmux pane option holding the Task's id, which tells Claude's pane from any the user adds.
CLAUDE_PANE = "@cdeck_claude"
# A tmux session option holding the Session state and when it began, as `encode_state` writes it.
STATE = "@cdeck_state"
# A tmux session option holding the Session's record, from which that state follows: a `Record` as
# JSON, in base64.
RECORD = "@cdeck_record"

# A tmux session option holding the id of Claude Code's current conversation once a prompt has
# been sent in it; empty until then.
CONVERSATION = "@cdeck_conversation"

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
PROMPT_NOTIFICATIONS = ("permission_prompt", "elicitation_dialog")  # its types that tell of one
# The tools that start background work, each with the key of its response that holds the id of the
# task a call started.
STARTED_TASK_KEYS = {
    "Bash": "backgroundTaskId",
    "PowerShell": "backgroundTaskId",
    "Monitor": "taskId",
}

TMUX_TIMEOUT_SECONDS = 2

# The files a Session saves, each named `<the Session's key><one of these>`: the exchange of the
# last finished turn, as a `SavedExchange` in JSON, and the prompt sent last, as a JSON string,
# which waits for its turn to finish.
EXCHANGE_SUFFIX = ".json"
PROMPT_SUFFIX = ".prompt"
DRAFT_SUFFIX = ".tmp"  # of a file being written, after the id of the process writing it


class SavedExchange(TypedDict):
    task_id: int
    launched_at: float  # Unix time; when the Session was launched
    prompt: str
    reply: str
    finished_at: float  # Unix time; when the turn finished


class ExchangeDestination(NamedTuple):
    """Where a Session's hooks save its exchanges, and what they are to say of the Session. The
    hook is given it as arguments, in this order.
    """

    directory: str
    key: str  # the Session's own, which no other Session of any Task has
    task_id: int
    launched_at: float  # Unix time

    def path(self, suffix: str) -> str:
        return os.path.join(self.directory, self.key + suffix)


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


def record_after(before: Record | None, event: dict) -> Record | None:
    """The Session's record once the event has happened; None while there is none."""
    after = copy.deepcopy(before) if before else _empty_record()
    name = event.get("hook_event_name")
    agent = event.get("agent_id")  # None for the main agent
    if name == CONVERSATION_BEGAN:
        # Compaction begins the conversation anew in the middle of whatever Claude is doing.
        if event.get("source") != "compact":
            # A subagent's background work goes on, even through `/clear`.
            subagent_tasks = after["subagent_tasks"]
            after = _empty_record()
            after["subagent_tasks"] = subagent_tasks
            after["activity"] = "ready"
            after["conversation"] = event.get("session_id")
    elif name == PROMPT_SUBMITTED:
        after["conversation"] = event.get("session_id")
        after["prompted"] = True
        after["activity"] = "working"
        after["failed"] = False
        _clear_prompts(after, None)
    elif name == TURN_ENDED and agent is None:  # the main agent's turn
        running = [t for t in event.get("background_tasks", []) if t.get("status") == "running"]
        # Subagents still running are still the Session's work, and so are the shells and monitors
        # they started: one waiting on those is not listed itself. The main agent's are not.
        at_work = any(
            task.get("type") == "subagent" or task.get("id") in after["subagent_tasks"]
            for task in running
        )
        after["activity"] = "working" if at_work else "ready"
        # The main agent's prompts go, and those of agents no longer running: nothing else may
        # ever tell of one that was denied or interrupted.
        listed = {task.get("id") for task in running}
        after["prompts"] = [prompt for prompt in after["prompts"] if prompt["agent"] in listed]
    elif name == TURN_FAILED:
        after["failed"] = True
        _at_work(after)
    elif name == SUBAGENT_BEGAN:
        # One without a type is an agent Claude Code runs for its own ends, as after every turn.
        if event.get("agent_type"):
            after["activity"] = "working"  # even if the main agent's turn has ended
    elif name == SUBAGENT_ENDED:
        if event.get("agent_type"):  # not one of Claude Code's own
            _clear_prompts(after, agent)
    elif name in (COMPACTION_BEGAN, COMPACTION_ENDED):
        # Automatic compaction happens in the middle of whatever Claude is doing.
        if event.get("trigger") == "manual":
            after["activity"] = "working" if name == COMPACTION_BEGAN else "ready"
            if name == COMPACTION_BEGAN:  # the user is back, as with a prompt
                after["failed"] = False
                _clear_prompts(after, None)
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
            after["activity"] = "working"
        else:
            _note_subagent_task(after, event)
    elif name == BATCH_ENDED:
        _clear_prompts(after, agent)
        if agent is None:
            after["activity"] = "working"
    return None if after["activity"] is None else after


def state_of(record: Record) -> SessionState | None:
    """The Session state the record amounts to."""
    return "needs_input" if record["failed"] or record["prompts"] else record["activity"]


def prompted_conversation(record: Record) -> str | None:
    """The id of the current conversation, if a prompt has been sent in it."""
    return record["conversation"] if record["prompted"] else None


def encode_state(state: SessionState, since: float) -> str:
    """The value of the `STATE` option, for a state that began at `since`, in Unix time."""
    return f"{state}:{since:.6f}"


def decode_state(value: str) -> tuple[SessionState, float] | None:
    """The state a value of the `STATE` option holds, and when it began, in Unix time; None if
    it holds none.
    """
    state, _, since = value.partition(":")
    if state not in get_args(SessionState):
        return None
    return state, float(since)


def _encode_record(record: Record) -> str:
    """The value of the `RECORD` option."""
    # In base64, as tmux would not give back every character of a name as it was.
    return base64.b64encode(json.dumps(record).encode()).decode()


def _decode_record(value: str) -> Record:
    record = json.loads(base64.b64decode(value))
    record.setdefault("subagent_tasks", [])  # an earlier version of cdeck wrote none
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
    )


def _at_work(record: Record) -> None:
    """Note that Claude Code is at work, if nothing has said what it does: only then can it ask
    for something or have a turn fail.
    """
    record["activity"] = record["activity"] or "working"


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
    if task is not None and task not in record["subagent_tasks"]:
        record["subagent_tasks"].append(task)


def _clear_prompts(record: Record, agent: str | None) -> None:
    """Drop every prompt of the agent."""
    record["prompts"] = [prompt for prompt in record["prompts"] if prompt["agent"] != agent]


def save_exchange(destination: ExchangeDestination, event: dict) -> None:
    """Save what the event tells of an exchange of the main agent: a prompt as it is sent, and the
    exchange once its turn has finished with a reply, in place of the one before. Nothing else
    touches what is saved, so a turn that fails or is interrupted leaves the exchange before it.
    """
    if event.get("agent_id") is not None:  # a subagent's
        return
    name = event.get("hook_event_name")
    if name == PROMPT_SUBMITTED:
        _write_private(destination, PROMPT_SUFFIX, event.get("prompt", ""))
    elif name == TURN_ENDED:
        finished_at = time.time()
        reply = event.get("last_assistant_message")
        if not reply or not reply.strip():
            return
        exchange = SavedExchange(
            task_id=destination.task_id,
            launched_at=destination.launched_at,
            prompt=_pending_prompt(destination),
            reply=reply,
            finished_at=finished_at,
        )
        _write_private(destination, EXCHANGE_SUFFIX, exchange)


def _pending_prompt(destination: ExchangeDestination) -> str:
    """The prompt sent last; empty if none has been reported."""
    try:
        with open(destination.path(PROMPT_SUFFIX), encoding="ascii") as file:
            return json.load(file)
    except FileNotFoundError:
        return ""


def _write_private(destination: ExchangeDestination, suffix: str, content: object) -> None:
    """Replace one of the Session's files, all at once, by one only the user can read."""
    os.makedirs(destination.directory, mode=0o700, exist_ok=True)
    os.chmod(destination.directory, 0o700)  # whatever the umask, or if it was there already
    draft = destination.path(f".{os.getpid()}{DRAFT_SUFFIX}")
    handle = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(handle, "w", encoding="ascii") as file:
        os.fchmod(handle, 0o600)
        json.dump(content, file)  # escapes everything that isn't ASCII
    os.replace(draft, destination.path(suffix))


def record_event(tmux: str, event: dict) -> None:
    """Bring the record on the tmux session this runs in up to date with the event, if it is one
    of cdeck's Sessions, and with it the Session state and the conversation. The state's time stays
    unless the state changes.
    """
    with own_session(tmux, STATE, RECORD) as found:
        if found is None:
            return
        session, [state, recorded] = found
        before = _decode_record(recorded) if recorded else None
        after = record_after(before, event)
        if after is None or after == before:
            return
        changes = {RECORD: _encode_record(after)}
        changes[CONVERSATION] = prompted_conversation(after) or ""
        now = state_of(after)
        shown = decode_state(state)
        if shown is None or shown[0] != now:
            changes[STATE] = encode_state(now, time.time())
        # Read by tmux from standard input, as it refuses a command with arguments past about
        # 16 KiB, which a record can outgrow. Each word is quoted as for a shell, which suits
        # tmux too.
        commands = [
            shlex.join(["set-option", "-t", session, option, value])
            for option, value in changes.items()
        ]
        run_tmux(tmux, "source-file", "-", input="\n".join(commands) + "\n")


@contextlib.contextmanager
def own_session(tmux: str, *options: str) -> Iterator[tuple[str, list[str]] | None]:
    """The tmux session this runs in, if it is one of cdeck's: its id and the values of the named
    options, none of which may hold a space. None otherwise. Whatever runs inside a Session takes
    turns to be in here.
    """
    server, pane = os.environ.get("TMUX"), os.environ.get("TMUX_PANE")
    if not server or not pane:  # not in tmux: whatever server tmux would find is not ours
        yield None
        return
    # Hooks of one Session can run in parallel, as can its status line command. They take turns,
    # by locking the directory of the server's socket, which needs no file of its own and is
    # released however one ends.
    socket = server.rsplit(",", 2)[0]
    turn = os.open(os.path.dirname(socket), os.O_RDONLY)
    try:
        fcntl.flock(turn, fcntl.LOCK_EX)
        # The name comes last, as it may hold spaces.
        values = "".join(f"#{{{option}}} " for option in options)
        fields = f"#{{session_id}} #{{{CLAUDE_PANE}}} {values}#{{session_name}}"
        found = run_tmux(tmux, "display-message", "-p", "-t", pane, fields)
        session, task_id, *read = found.rstrip("\n").split(" ", len(options) + 2)
        name = read.pop()
        # cdeck's own: Claude's pane, in the tmux session of its Task.
        yield (session, read) if task_id and name == f"task-{task_id}" else None
    finally:
        os.close(turn)


def run_tmux(tmux: str, *args: str, input: str = "") -> str:
    return subprocess.run(
        [tmux, *args],
        input=input,  # never the event the hook was given
        capture_output=True,
        text=True,
        errors="replace",
        timeout=TMUX_TIMEOUT_SECONDS,
        check=True,
    ).stdout


# The arguments are the path of tmux, then an `ExchangeDestination`. A Session launched by an
# earlier version of cdeck was given only the first, and saves no exchange.
if __name__ == "__main__":
    tmux, *saving = sys.argv[1:]
    event = json.load(sys.stdin)
    try:
        if saving:
            directory, key, task_id, launched_at = saving
            destination = ExchangeDestination(directory, key, int(task_id), float(launched_at))
            save_exchange(destination, event)  # first: it is to be saved even if tmux has gone
    finally:
        record_event(tmux, event)
