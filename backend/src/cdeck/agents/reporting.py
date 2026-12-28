"""The record format in which an Agent reports on a Session, which an adapter's programs inside the
Session write and the Session host reads: the Session state, the conversation and the usage on the
Agent's tmux pane, so that they travel with it (ADR-0005), and in files the exchange of the last
finished turn (ADR-0006) and a log of the last turns (ADR-0072). Names saying "claude" are stored
already, and so stay as they are (ADR-0009).

Programs inside a Session run without installed packages. So this imports only the standard
library, and little of it.
"""

import contextlib
import fcntl
import json
import os
import shlex
import subprocess
import time
from collections.abc import Generator, Mapping
from typing import Literal, NamedTuple, TypedDict, cast, get_args

SessionState = Literal["working", "ready", "needs_input"]

# A tmux pane option holding the Task's id, which tells the Agent's pane from any the user adds.
AGENT_PANE = "@cdeck_claude"
# The options below are on the Agent's pane. A Session launched by an earlier version of cdeck had
# them on its tmux session, until the Session host moved them.
# A tmux pane option holding the Session state and when it began, as `encode_state` writes it.
STATE = "@cdeck_state"
# A tmux pane option holding the id of the Agent's current conversation once a prompt has been
# sent in it; empty until then.
CONVERSATION = "@cdeck_conversation"
# A tmux pane option holding whether the main agent's turn is over, and since when it is or isn't,
# as `encode_main_turn` writes it; empty while unknown.
MAIN_TURN = "@cdeck_main_turn"
# A tmux pane option holding what the adapter needs for its next report, in its own format, which
# the Session host only moves about.
RECORD = "@cdeck_record"
# A tmux pane option holding what the Session has reported of context use and plan limits: a
# `UsageRecord` as JSON without spaces.
USAGE = "@cdeck_usage"

# The windows of the plan limits, by the names a `UsageRecord` gives them.
WINDOWS: tuple[Literal["five_hour", "seven_day"], ...] = ("five_hour", "seven_day")
MAX_PERCENTAGE = 1000  # past which a figure is nonsense
MAX_TIME = 1e11  # Unix time far enough off to be nonsense
MAX_MODEL_LENGTH = 100  # of a model's name, past which it is nonsense

TMUX_TIMEOUT_SECONDS = 2

# The files a Session saves, each named `<the Session's key><one of these>`: the exchange of the
# last finished turn, as a `SavedExchange` in JSON; the prompt sent last, as a JSON string, which
# waits for its turn to finish; and the log of its last turns, as a JSON array of `SavedTurn`.
EXCHANGE_SUFFIX = ".json"
PROMPT_SUFFIX = ".prompt"
TURNS_SUFFIX = ".turns"
DRAFT_SUFFIX = ".tmp"  # of a file being written, after the id of the process writing it

# What the log of turns keeps at most: the oldest go first, but the newest always stays whole.
MAX_TURNS = 50
MAX_TURNS_LENGTH = 2_000_000  # characters of prompts and replies together


class LimitRecord(TypedDict):
    """The use of one window of the plan limits."""

    used: int  # whole percent
    resets_at: float  # Unix time
    reported_at: float  # Unix time; when the Session first reported these figures


class UsageRecord(TypedDict):
    """What a Session has reported of context use and plan limits."""

    context: int | None  # whole percent used; None while unknown
    five_hour: LimitRecord | None  # None until the Session reports the window
    seven_day: LimitRecord | None
    model: str | None  # the name of the model in use; None while unknown


class SavedExchange(TypedDict):
    task_id: int
    launched_at: float  # Unix time; when the Session was launched
    prompt: str
    reply: str
    finished_at: float  # Unix time; when the turn finished


class SavedTurn(TypedDict):
    """A prompt of the main agent's, in the log of turns. One that came in while a turn was under
    way has an entry of its own, and the reply is then with the last of them.
    """

    prompt: str
    sent_at: float  # Unix time
    conversation: str | None  # the id of the one it was sent in
    reply: str | None  # None until its turn has finished with one
    finished_at: float | None  # Unix time; when it did


class ExchangeDestination(NamedTuple):
    """Where a Session saves its exchanges, and what they are to say of the Session. A program
    inside the Session is given it as arguments, in this order.
    """

    directory: str
    key: str  # the Session's own, which no other Session of any Task has
    task_id: int
    launched_at: float  # Unix time

    def path(self, suffix: str) -> str:
        return os.path.join(self.directory, self.key + suffix)


def encode_state(state: SessionState | None, since: float) -> str:
    """The value of the `STATE` option, for a state that began at `since`, in Unix time.
    `decode_state` reads the value for None as no state.
    """
    return f"{state}:{since:.6f}"


def decode_state(value: str) -> tuple[SessionState, float] | None:
    """The state a value of the `STATE` option holds, and when it began, in Unix time; None if
    it holds none.
    """
    state, _, since = value.partition(":")
    if state not in get_args(SessionState):
        return None
    return cast("SessionState", state), float(since)


def encode_main_turn(over: bool | None, since: float) -> str:
    """The value of the `MAIN_TURN` option, for what has held since `since`, in Unix time; empty
    for None, as when nothing says.
    """
    if over is None:
        return ""
    return f"{'over' if over else 'under_way'}:{since:.6f}"


def decode_main_turn(value: str) -> tuple[bool, float] | None:
    """Whether the value of a `MAIN_TURN` option says the turn is over, and since when that holds,
    in Unix time; None if it says nothing.
    """
    word, _, since = value.partition(":")
    over = {"over": True, "under_way": False}.get(word)
    return None if over is None or not since else (over, float(since))


def encode_usage(record: UsageRecord) -> str:
    """The value of the `USAGE` option. It holds no space, as the Session host reads it among
    others in a line split at spaces; a model's name may have some, which are escaped.
    """
    return json.dumps(record, separators=(",", ":")).replace(" ", "\\u0020")


def decode_usage(value: str) -> UsageRecord | None:
    """The record a value of the `USAGE` option holds; None if it holds none. A figure in it that
    cannot be what cdeck wrote is left out.
    """
    try:
        found = json.loads(value)
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict):
        return None
    context = number_up_to(found.get("context"), MAX_PERCENTAGE)
    record = UsageRecord(
        context=None if context is None else whole_percentage(context),
        five_hour=None,
        seven_day=None,
        model=model_name(found.get("model")),  # absent from records of older versions
    )
    for window in WINDOWS:
        record[window] = _recorded_limit(found.get(window))
    return record


def _recorded_limit(recorded: object) -> LimitRecord | None:
    if not isinstance(recorded, dict):
        return None
    used = number_up_to(recorded.get("used"), MAX_PERCENTAGE)
    resets_at = number_up_to(recorded.get("resets_at"), MAX_TIME)
    reported_at = number_up_to(recorded.get("reported_at"), MAX_TIME)
    if used is None or resets_at is None or reported_at is None:
        return None
    return LimitRecord(used=whole_percentage(used), resets_at=resets_at, reported_at=reported_at)


def model_name(value: object) -> str | None:
    """The value, if it is a sensible name for a model: a short string with something in it."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_MODEL_LENGTH:
        return None
    return value.strip() if value.isprintable() else None


def number_up_to(value: object, most: float) -> float | None:
    """The value, if it is a number from 0 to `most`."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= most:
        return None
    return value


def whole_percentage(percentage: float) -> int:
    """The percentage as a whole one, as a `UsageRecord` holds it."""
    return int(percentage + 0.5)  # half up, where `round` would go to the even one


def save_prompt(destination: ExchangeDestination, prompt: str) -> None:
    """Save the prompt just sent, to wait for its turn to finish."""
    _write_private(destination, PROMPT_SUFFIX, prompt)


def save_exchange(destination: ExchangeDestination, reply: str | None) -> None:
    """Save the exchange of the turn that has just finished with this reply, and the prompt sent
    last, in place of the one before. With no reply, what is saved stays.
    """
    finished_at = time.time()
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


def log_prompt(destination: ExchangeDestination, prompt: str, conversation: str | None) -> None:
    """Add the prompt just sent to the log of turns."""
    with _logged_turns(destination) as turns:
        turns.append(
            SavedTurn(
                prompt=prompt,
                sent_at=time.time(),
                conversation=conversation,
                reply=None,
                finished_at=None,
            )
        )


def log_reply(destination: ExchangeDestination, reply: str | None) -> None:
    """Add the reply of the turn that has just finished to the prompt logged last. Without a reply
    or such a prompt, the log stays as it is.

    A prompt sent during a turn is logged as it is typed. If the turn didn't take it in, the reply
    to that turn is logged with it, and then its own: the first goes to the turn it was of.
    """
    if not reply or not reply.strip():
        return
    with _logged_turns(destination) as turns:
        if turns:
            last = turns[-1]
            if last["reply"] is not None:
                _give_back_reply(turns)
            last["reply"] = reply
            last["finished_at"] = time.time()


def _give_back_reply(turns: list[SavedTurn]) -> None:
    """Move the reply logged with the last prompt to the first of those just before it that have
    none, if there are any.
    """
    last = turns[-1]
    first = None
    for turn in reversed(turns[:-1]):
        if turn["reply"] is not None or turn["conversation"] != last["conversation"]:
            break
        first = turn
    if first is not None:
        first["reply"], first["finished_at"] = last["reply"], last["finished_at"]


@contextlib.contextmanager
def _logged_turns(destination: ExchangeDestination) -> Generator[list[SavedTurn]]:
    """The turns in the Session's log, which are saved as they are on leaving, within the bounds.
    Programs that log at the same time take turns to be in here, so that neither loses the other's.
    """
    _make_directory(destination)
    # Locked by the directory, which needs no file of its own and is let go of however one ends.
    lock = os.open(destination.directory, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        turns = _read_turns(destination)
        yield turns
        length = sum(len(turn["prompt"]) + len(turn["reply"] or "") for turn in turns)
        while len(turns) > MAX_TURNS or (len(turns) > 1 and length > MAX_TURNS_LENGTH):
            oldest = turns.pop(0)
            length -= len(oldest["prompt"]) + len(oldest["reply"] or "")
        _write_private(destination, TURNS_SUFFIX, turns)
    finally:
        os.close(lock)


def _read_turns(destination: ExchangeDestination) -> list[SavedTurn]:
    """The turns logged so far. A damaged log is begun anew, as nothing would be logged else."""
    try:
        with open(destination.path(TURNS_SUFFIX), encoding="ascii") as file:
            return [
                SavedTurn(
                    prompt=turn["prompt"],
                    sent_at=turn["sent_at"],
                    conversation=turn["conversation"],
                    reply=turn["reply"],
                    finished_at=turn["finished_at"],
                )
                for turn in json.load(file)
            ]
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return []


def _pending_prompt(destination: ExchangeDestination) -> str:
    """The prompt sent last; empty if none has been reported."""
    try:
        with open(destination.path(PROMPT_SUFFIX), encoding="ascii") as file:
            return json.load(file)
    except FileNotFoundError:
        return ""


def _write_private(destination: ExchangeDestination, suffix: str, content: object) -> None:
    """Replace one of the Session's files, all at once, by one only the user can read."""
    _make_directory(destination)
    draft = destination.path(f".{os.getpid()}{DRAFT_SUFFIX}")
    handle = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(handle, "w", encoding="ascii") as file:
        os.fchmod(handle, 0o600)
        json.dump(content, file)  # escapes everything that isn't ASCII
    os.replace(draft, destination.path(suffix))


def _make_directory(destination: ExchangeDestination) -> None:
    os.makedirs(destination.directory, mode=0o700, exist_ok=True)
    os.chmod(destination.directory, 0o700)  # whatever the umask, or if it was there already


@contextlib.contextmanager
def own_pane(tmux: str, *options: str) -> Generator[tuple[str, list[str]] | None]:
    """The tmux pane this runs in, if it is the Agent's pane of a Session of cdeck's, in whichever
    tmux session it is: its id and the values of the named options, none of which may hold a space.
    None otherwise. Whatever runs inside a Session takes turns to be in here.
    """
    server, pane = os.environ.get("TMUX"), os.environ.get("TMUX_PANE")
    if not server or not pane:  # not in tmux: whatever server tmux would find is not ours
        yield None
        return
    # Programs reporting from one Session can run in parallel. They take turns, by locking the
    # directory of the server's socket, which needs no file of its own and is released however
    # one ends.
    socket = server.rsplit(",", 2)[0]
    turn = os.open(os.path.dirname(socket), os.O_RDONLY)
    try:
        fcntl.flock(turn, fcntl.LOCK_EX)
        # The end mark keeps the values whole, however many of the last are empty.
        values = "".join(f"#{{{option}}} " for option in options)
        fields = f"#{{pane_id}} #{{{AGENT_PANE}}} {values}."
        found = run_tmux(tmux, "display-message", "-p", "-t", pane, fields)
        shown, task_id, *read, _ = found.rstrip("\n").split(" ")
        # cdeck's own: the pane is marked as an Agent's.
        yield (shown, read) if task_id and shown == pane else None
    finally:
        os.close(turn)


def set_options(tmux: str, pane: str, values: Mapping[str, str]) -> None:
    """Set these options on the tmux pane, all in one command."""
    # Read by tmux from standard input, as it refuses a command with arguments past about
    # 16 KiB, which a record can outgrow. Each word is quoted as for a shell, which suits
    # tmux too.
    commands = [
        shlex.join(["set-option", "-p", "-t", pane, option, value])
        for option, value in values.items()
    ]
    run_tmux(tmux, "source-file", "-", input="\n".join(commands) + "\n")


def run_tmux(tmux: str, *args: str, input: str = "") -> str:
    return subprocess.run(
        [tmux, *args],
        input=input,  # never what the reporting program was given
        capture_output=True,
        text=True,
        errors="replace",
        timeout=TMUX_TIMEOUT_SECONDS,
        check=True,
    ).stdout
