"""The tmux Session host: the code that runs Sessions of the Agent in tmux, along with its
other parts: `cdeck.exchange_files`, which holds the exchanges that Sessions save, and
`cdeck.saved_files`, which holds the files uploaded into them. How the Agent is run is up to its
adapter, a `cdeck.agents.launcher.Launcher`. What a Session reports, the host reads through
`cdeck.agents.reporting`.

A Session here is a Session of the glossary, one live run of the Agent, not a database session.
Each one is the Agent's own pane, marked with the Task's id, in whichever tmux session of the
server it is. It is launched in a tmux session named `task-<task id>`, which is where it is "home";
the user may move it elsewhere.
"""

import asyncio
import contextlib
import errno
import itertools
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import termios
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property, partial
from threading import Lock
from typing import Protocol
from uuid import uuid4

from cdeck.agents import reporting
from cdeck.agents.launcher import (
    Conversation,
    Launch,
    Launcher,
    NewConversation,
    ResumedConversation,
)
from cdeck.agents.reporting import (
    AGENT_PANE,
    CONVERSATION,
    MAIN_TURN,
    RECORD,
    STATE,
    USAGE,
    ExchangeDestination,
    SessionState,
)
from cdeck.exchange_files import Exchange, ExchangeFiles, Turn, remove_if_there
from cdeck.saved_files import SESSION_DIRECTORY, TASK_DIRECTORY, SavedFiles
from cdeck.session_command import ensure_command_directory
from cdeck.session_errors import SessionHostError
from cdeck.working_dirs import check_working_dir

logger = logging.getLogger(__name__)

__all__ = [
    "Attachment",
    "Conversation",
    "Exchange",
    "LimitUse",
    "LiveSession",
    "NewConversation",
    "ReportedState",
    "ResumedConversation",
    "SHARED_SESSION_MESSAGE",
    "SessionHost",
    "SessionHostError",
    "SessionState",
    "TmuxSessionHost",
    "Turn",
    "Usage",
]


# Why a Session whose tmux session also holds another Task's Agent has no Terminal and no attach
# command.
SHARED_SESSION_MESSAGE = (
    "Another Task's Agent is in the same tmux session. Move one of them out to use its Terminal or "
    "attach command."
)


# What an error of `type_prompt` says that stopped it in Needs input.
ASKS_FIRST = "The Agent asked for your input"
STASHED_DRAFT = " If you had typed something there, it is stashed until your next prompt."


@dataclass(frozen=True)
class ReportedState:
    """The Session state a Session has reported, and when it began."""

    state: SessionState
    since: datetime  # UTC


@dataclass(frozen=True)
class LimitUse:
    """How much of one window of the plan limits is used, as a Session has reported it."""

    used_percentage: int
    resets_at: datetime  # UTC
    reported_at: datetime  # UTC; when the Session first reported these figures


@dataclass(frozen=True)
class Usage:
    """What a Session has reported of its context use and of the plan limits."""

    context_percentage: int | None = None  # of the context window; None while unknown
    five_hour: LimitUse | None = None  # None until the Session reports the window
    seven_day: LimitUse | None = None
    model: str | None = None  # the name of the model in use; None while unknown


@dataclass(frozen=True)
class LiveSession:
    task_id: int
    started_at: datetime  # UTC
    reported: ReportedState | None = None  # None while the Session has reported nothing
    # The id of the conversation the Agent is in, once a prompt has been sent in it.
    conversation_id: str | None = None
    usage: Usage | None = None  # None while the Session has reported none
    # Whether the tmux session it is viewed through also holds another Task's Agent.
    shared: bool = False
    # Where its pane is, as a tmux target, once the user has moved it; None while it has not been.
    moved_to: str | None = None
    # The model it was launched with, as `Launch.model`: None for the Agent's own choice, or for
    # one launched by an earlier version of cdeck.
    model: str | None = None
    # The key that tells this Session from a later one on the same Task (tmux `@cdeck_key`); None
    # for a Session launched by an earlier version of cdeck that has not been given one.
    key: str | None = None
    # Whether the main agent's turn is over, also while its subagents keep the state at Working;
    # None if the Session doesn't report it.
    main_turn_over: bool | None = None
    main_turn_since: datetime | None = None  # UTC; since when that holds; None if it is None


def keys_of(live: Iterable[LiveSession]) -> dict[int, str]:
    """The key of each of these live Sessions, by Task id, leaving out those that have none."""
    return {s.task_id: s.key for s in live if s.key is not None}


class Attachment(Protocol):
    """A viewer joined to a live Session, through a client of its own.

    Used from one event loop, by at most one reader and one writer at a time.
    """

    async def read(self) -> bytes:
        """What the viewer's client prints next, waiting for it; empty once the client has
        ended or the attachment is closed. Nothing more is taken from the client until this is
        asked for, so a viewer that reads slowly holds its client back.
        """
        ...

    async def write(self, data: bytes) -> None:
        """Type into the Session. Dropped if the client has ended or the attachment is closed."""
        ...

    def resize(self, columns: int, rows: int) -> None:
        """Tell the client the new size of the viewer's screen."""
        ...

    async def close(self) -> None:
        """End the viewer's client, never the Session. Closing again is not an error."""
        ...


def typeable(text: str) -> str:
    """The text as `SessionHost.type_prompt` types it."""
    # An escape could end the bracketed paste early, and the rest be typed as keys.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\x1b", "").replace("\x9b", "")


class SessionHost(Protocol):
    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
        model: str | None = None,
        agent: str | None = None,
    ) -> None:
        """Open a Session for the Task: the Agent in `working_dir`, holding `conversation`, and
        running with `model`, one of the Launcher's `models`, or with None the Agent's own choice.
        The Session then reports that model. `agent` is the key of the Agent to run, or None for
        the host's own.

        `on_open` is called as soon as the Session is listed as live. This returns once the
        Session has then stayed up for a few seconds. Raises SessionHostError, leaving no
        Session behind, if it can't be launched, or ends in that time because the Agent
        exits or someone stops it. It also raises it, opening none, for a Task that has one.
        """
        ...

    def live_sessions(self) -> Collection[LiveSession]:
        """Every live Session. None at all is an empty answer.

        Raises SessionHostError if the Sessions can't be queried.
        """
        ...

    def stop(self, task_id: int) -> None:
        """End the Task's Session. One that has already ended is not an error.

        Raises SessionHostError if it can't be stopped.
        """
        ...

    def ended_exchanges(self) -> Collection[Exchange]:
        """The saved exchange of every ended Session that has not been discarded, whether the
        Session ended a moment ago or long before this host was made. None at all is an empty
        answer.

        Raises SessionHostError if the Sessions can't be queried, as it then can't tell which
        have ended.
        """
        ...

    def turns(self, key: str) -> Sequence[Turn]:
        """The last turns of the main agent of the live Session with this key, the oldest first:
        only so many are kept, and none of before the Session's hooks began to log them. Reading
        them changes nothing. They are gone once the Session has ended.

        Raises SessionHostError if they can't be read.
        """
        ...

    def discard_exchange(self, exchange: Exchange) -> None:
        """Remove an exchange that has been dealt with. One already gone is not an error.

        Raises SessionHostError if it can't be removed.
        """
        ...

    def attach(self, task_id: int, columns: int, rows: int) -> Attachment:
        """Join a viewer, with a screen of this size, to the Task's live Session. The attachment
        of a Session that isn't there ends at once, and one ends once it no longer shows the
        Task's Session alone.

        Raises SessionHostError if no client can be run for the viewer, or the Session is
        shared.
        """
        ...

    def paste_image(self, task_id: int, name: str, content: bytes) -> None:
        """Save the image for the Task's live Session, under `name`, a plain file name, or one
        made from it that no other image of the Session has. Then paste its path into the
        Session, as one paste, without Enter. The image is kept while the Session is live.

        Raises SessionHostError if there is no live Session, or the image can't be saved or its
        path pasted.
        """
        ...

    def paste_file(self, task_id: int, owner: str, name: str, content: bytes) -> None:
        """Save the file for the Task, under `name`, a plain file name, or one made from it that
        no other file of the Task has. Then paste its absolute path and a space into the Task's
        live Session, as one paste, without Enter. `owner` names the one Task, unlike its id,
        which a later Task can have: a scope of 16 hex digits, `-`, digits, `-` and digits. The
        file is kept until `remove_task_files` is told no longer to.

        Raises SessionHostError if there is no live Session, or the file can't be saved or its
        path pasted.
        """
        ...

    def type_prompt(self, task_id: int, text: str, stash_keys: tuple[str, ...] = ()) -> None:
        """Paste the text into the Task's live Session, as one paste, and submit it as a prompt.

        With `stash_keys`, the tmux keys by which the Agent puts a half-typed draft aside until
        the next prompt, they are pressed first, so that the draft is back once the text is sent.
        The Agent holds one draft only: while it holds one already, nothing is typed. Without
        them, a half-typed draft is sent along with the text.

        In Needs input nothing is pressed or pasted, however far it has come, as an Enter could
        answer what the Agent asks: the error then says what may be left in the prompt.

        Raises SessionHostError if there is no live Session, the Agent already holds a stashed
        draft or needs input, or the text can't be typed.
        """
        ...

    def save_file(self, owner: str, name: str, content: bytes) -> str:
        """Save the file for the Task that `owner` names, as `paste_file` does, and return its
        absolute path. The Task needs no live Session, and nothing is pasted.

        Raises SessionHostError if the file can't be saved.
        """
        ...

    def discard_file(self, path: str) -> None:
        """Remove one file, of which `save_file` returned the path.

        Raises SessionHostError if it can't be removed.
        """
        ...

    def files_directory(self, owner: str) -> str | None:
        """The absolute path of the directory that holds the files of the Task that `owner` names,
        and nothing of any other Task's; None if it has none.
        """
        ...

    def remove_task_files(
        self, scope: str, kept: Callable[[Collection[int]], Collection[str]]
    ) -> None:
        """Remove the files of every owner of this scope that `kept` does not return, given the
        ids of the Tasks with a live Session. It is only called if the scope has files.

        Raises SessionHostError if the Sessions can't be queried, removing nothing, or the files
        can't be removed.
        """
        ...

    def remove_ended_images(self) -> None:
        """Remove the images of every ended Session, whether it ended a moment ago or long before
        this host was made.

        Raises SessionHostError if the Sessions can't be queried, as it then can't tell which
        have ended, or the images can't be removed.
        """
        ...

    def attach_command(self, task_id: int) -> str | None:
        """The shell command that joins the Task's Session from a terminal; None for a shared
        one.
        """
        ...


# Per tmux command: a stopped tmux server would otherwise hang the request. Some are run under the
# database's write lock, where opening a Session may run several of them, one after another. That
# is why db.BUSY_TIMEOUT_SECONDS is well above this.
TIMEOUT_SECONDS = 2
SERVER_EXIT_RETRIES = 3
WATCH_SECONDS = 3.0  # the Agent exiting this soon after its launch makes it a failed one
WATCH_INTERVAL_SECONDS = 0.05
STATUS_WAIT_SECONDS = 2.0  # for tmux to learn how a program that closed its pane ended
MAX_OUTPUT_CHARACTERS = 4000  # of what an exited Agent printed, keeping the end
SETTINGS_KEPT_SECONDS = 60.0  # for which saved settings stay, live Session or not
STASH_SECONDS = 0.2  # for an Agent to have put a draft aside before the paste arrives
SUBMIT_SECONDS = 0.4  # for it to have taken the paste in before the Enter that submits it
REDRAW_SECONDS = 1.0  # for the screen to stop showing a draft that a send has just brought back
# How long the screen must have shown no stashed draft: as the pane is resized, the notice of one is
# off the screen until the Agent has drawn it again, and several viewers can resize it in a row.
NO_STASH_SECONDS = 0.3
NARROWEST_READABLE_COLUMNS = 30  # in a narrower pane the notice of a stashed draft may be cut
READ_BYTES = 65_536  # the most of a viewer's output taken at once
CLOSE_SECONDS = 2.0  # for a viewer's client to end by itself, before it is killed
# Between the looks at whether a viewer's client still shows its Task's Session.
STALE_INTERVAL_SECONDS = 0.5

TASK_ID = re.compile(r"[1-9][0-9]*")  # as the mark of an Agent's pane holds it
# A tmux pane option on the Agent's pane holding the Session's key, under which it saves its
# exchanges and its images are kept. A Session launched by an earlier version of cdeck has none,
# until an image is pasted into it.
SESSION_KEY = "@cdeck_key"
# A tmux session option holding the Task's id, which tells the tmux sessions cdeck made from the
# user's own. One launched by an earlier version of cdeck has none, but has hooks of cdeck's.
OWN_SESSION = "@cdeck_task"
# A tmux pane option on the Agent's pane holding when the Session was launched, in Unix time. One
# launched by an earlier version of cdeck has none, until its records are moved onto its pane.
STARTED = "@cdeck_started"
# A tmux pane option on the Agent's pane holding the id of the model the Session was launched with,
# empty for none. One launched by an earlier version of cdeck has none.
MODEL = "@cdeck_model"
# Whether the Agent of a pane has reported that it needs input, as a tmux format: 1 or 0.
NEEDS_INPUT = f"#{{m:needs_input*,#{{{STATE}}}}}"
# The records the Agent's programs keep on its pane.
RECORDS = (STATE, CONVERSATION, USAGE, RECORD, MAIN_TURN)
# The tmux session options cdeck sets, on its own Sessions only, whatever the user's config says.
# With the mouse on, the wheel scrolls back through what the Agent printed, or reaches it if it
# takes the mouse itself. With `detach-on-destroy` on, a viewer of an ended Session is not moved to
# another tmux session.
SESSION_OPTIONS = (("mouse", "on"), ("detach-on-destroy", "on"))

# What tmux runs in a new Session: it reads the command from a file, deletes the file and becomes
# that command. The command can't be given to tmux itself, which limits a whole command to about
# 16 KiB, reads an argument ending in `;` as a command separator and expands `#` in a directory.
# Python ignores some signals, which the command must not inherit.
#
# First it leaves a helper behind, where the system can tell it of another process ending. tmux 3.4
# as Ubuntu builds it can lose the signal that a pane's program has ended: it then knows no exit
# status and doesn't run the `pane-died` hook until something else of its own ends. Shortly after
# the command ends, the helper sends tmux, its parent, that signal again. It is made by a process
# that ends at once, so the command gets no child it didn't start.
LAUNCH_SCRIPT = """
import json, os, select, signal, sys, time
try:
    command = os.pidfd_open(os.getpid())
except (AttributeError, OSError):
    command = None
if command is not None:
    tmux = os.getppid()
    parent = os.fork()
    if parent == 0:
        os.setsid()  # or it would get the SIGHUP sent as the command ends
        if os.fork() == 0:
            null = os.open(os.devnull, os.O_RDWR)
            for stream in (0, 1, 2):  # it must not hold the pane open
                os.dup2(null, stream)
            select.select([command], [], [])
            for pause in (0.1, 0.9):
                time.sleep(pause)
                try:
                    os.kill(tmux, signal.SIGCHLD)
                except OSError:
                    break  # tmux has gone
        os._exit(0)
    os.waitpid(parent, 0)
    os.close(command)
with open(sys.argv[1], encoding="ascii") as file:
    spec = json.load(file)
os.unlink(sys.argv[1])
for name in ("SIGPIPE", "SIGXFSZ"):
    signal.signal(getattr(signal, name), signal.SIG_DFL)
# Set here, these reach the Agent alone, not the other panes the user adds to the session.
os.environ.update(spec["env"])
encode = lambda text: text.encode("utf-8", "surrogateescape")
os.chdir(encode(spec["cwd"]))
argv = [encode(word) for word in spec["argv"]]
os.execv(argv[0], argv)
"""

# What runs a viewer's client: it makes the pseudo-terminal it was given its controlling terminal,
# without which the client would not hear of resizes, and becomes the command. `subprocess` can
# only do that through `preexec_fn`, which is unsafe in a program with threads.
ATTACHER = """
import fcntl, os, signal, sys, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
for name in ("SIGPIPE", "SIGXFSZ"):
    signal.signal(getattr(signal, name), signal.SIG_DFL)
os.execv(sys.argv[1], sys.argv[1:])
"""


def _session_name(task_id: int | str) -> str:
    """The name of the tmux session made for the Task, whose id may be given as a tmux format."""
    return f"task-{task_id}"


@dataclass(frozen=True)
class _AgentPane:
    """A pane marked as an Agent's, as tmux lists it in one of the tmux sessions it is in."""

    task_id: int
    id: str  # tmux's, such as `%3`
    dead: bool
    session_id: str  # of the tmux session, such as `$3`
    window_id: str  # such as `@5`
    created: str  # when its tmux session was, in Unix time
    own_session: str  # the tmux session's `OWN_SESSION`, empty unless set
    # The values of the options `STARTED`, `STATE`, `CONVERSATION`, `SESSION_KEY`, `USAGE`,
    # `MODEL` and `MAIN_TURN`, each empty unless set.
    started: str
    state: str
    conversation: str
    key: str
    usage: str
    model: str
    main_turn: str
    session_name: str

    @property
    def target(self) -> str:
        """The tmux target of this pane in this tmux session."""
        return f"{self.session_id}:{self.window_id}.{self.id}"


class TmuxSessionHost:
    """Runs each Session as the Agent in a tmux session, which closes when the Agent exits, along
    with any panes and windows the user added to it. `launcher`, the Agent's adapter, says how to
    run it.

    Liveness follows the Agent's pane, wherever the user moves it on the server. While a launch is
    watched for an early exit, tmux keeps that pane once exited, so that its output can be read.
    Such a pane is not a live Session.

    A tmux session named `task-<task id>` is cdeck's only if cdeck made it. Another of that name is
    the user's, and none of its panes is ended but the Agent's.

    By default it uses the user's default tmux server, so a plain `tmux attach` works.
    `socket_name` (tmux's `-L`) and `config_file` (`-f`) point it elsewhere.
    `exchange_dir` is the directory, cdeck's own, where Sessions save their exchanges; by default
    one in the user's data directory. The images pasted into Sessions are kept in `images`, next to
    it, and the files of Tasks in `files`.
    """

    def __init__(
        self,
        launcher: Launcher,
        *,
        launchers: Mapping[str, Launcher] | None = None,
        socket_name: str | None = None,
        config_file: str | None = None,
        watch_seconds: float = WATCH_SECONDS,
        exchange_dir: str | os.PathLike[str] | None = None,
        cdeck_url: str | None = None,
    ) -> None:
        self._cdeck_url = cdeck_url
        self._launcher = launcher
        self._launchers = dict(launchers or {})
        self._socket = [] if socket_name is None else ["-L", socket_name]
        self._config = [] if config_file is None else ["-f", config_file]
        self._watch_seconds = watch_seconds
        self._exchanges = ExchangeFiles(exchange_dir)
        data_dir = os.path.dirname(self._exchanges.directory)
        self._data_dir = data_dir
        images = os.path.join(data_dir, "images")
        self._images = SavedFiles(images, SESSION_DIRECTORY, "image")
        self._files = SavedFiles(os.path.join(data_dir, "files"), TASK_DIRECTORY, "file")
        # Where the settings the adapter has saved for Sessions are.
        self._settings_dir = os.path.join(data_dir, "settings")
        # By pane id, held while something is put into the pane's prompt.
        self._typing: dict[str, Lock] = {}

    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
        model: str | None = None,
        agent: str | None = None,
    ) -> None:
        # tmux and exec report none of these, or not plainly, so they are checked here.
        check_working_dir(working_dir)
        launcher = self._launcher
        if agent:
            if agent not in self._launchers:
                raise SessionHostError(f"There is no launcher for the Agent {agent!r}.")
            launcher = self._launchers[agent]
        destination = ExchangeDestination(
            self._exchanges.directory, uuid4().hex, task_id, time.time()
        )
        inherited = _OnFirstRead(self._agent_environment)
        command = launcher.command(
            Launch(
                conversation,
                working_dir,
                tmux=os.path.abspath(shutil.which("tmux") or "tmux"),
                destination=destination,
                # Asked of tmux only if the adapter reads it, and so after what it checks first.
                environment=inherited,
                save_settings=partial(self._save_settings, destination.key),
                model=model,
            )
        )

        environment = self._with_cdeck_command(dict(command.environment), inherited, task_id)
        spec = _write_spec({"cwd": working_dir, "argv": command.argv, "env": environment})
        try:
            self._ensure_not_running_elsewhere(task_id)
            try:
                pane = self._open(destination, spec, working_dir, model)
            except SessionHostError as error:
                # Looked for only now, to ask tmux no more than needed before `on_open`.
                if not (_is_duplicate(error) and self._clear_leftover(task_id)):
                    raise
                pane = self._open(destination, spec, working_dir, model)
            on_open()
            self._watch(task_id, pane, launcher.display_name)
        except SessionHostError:
            remove_if_there(spec)
            raise

    def live_sessions(self) -> list[LiveSession]:
        live = self._live_panes()
        found = []
        for task_id in sorted({pane.task_id for pane in live}):
            pane, shared = self._viewed(task_id, live)
            over, since = reporting.decode_main_turn(pane.main_turn) or (None, None)
            found.append(
                LiveSession(
                    task_id,
                    datetime.fromtimestamp(int(pane.started or pane.created), UTC),
                    _reported_state(pane.state),
                    pane.conversation or None,
                    _reported_usage(pane.usage),
                    shared,
                    None if self._is_home(pane) else pane.target,
                    pane.model or None,
                    pane.key or None,
                    over,
                    None if since is None else datetime.fromtimestamp(since, UTC),
                )
            )
        return found

    def stop(self, task_id: int) -> None:
        panes = self._marked_panes()
        own = [pane for pane in panes if pane.task_id == task_id]
        if own:
            self._end(task_id, own, panes)
        elif self._is_cdecks(task_id) and self._nothing_runs(task_id):
            # Only what cdeck left behind: whatever the user still runs stays.
            self._close_leftover(task_id)

    def ended_exchanges(self) -> list[Exchange]:
        return self._exchanges.ended(self._live_keys)

    def turns(self, key: str) -> list[Turn]:
        return self._exchanges.turns(key)

    def discard_exchange(self, exchange: Exchange) -> None:
        self._exchanges.discard(exchange)

    def attach(self, task_id: int, columns: int, rows: int) -> Attachment:
        tmux = shutil.which("tmux")
        if tmux is None:
            raise SessionHostError("tmux is not installed or not on cdeck's PATH.")
        live = self._live_panes()
        if not any(pane.task_id == task_id for pane in live):
            return _EndedAttachment()  # never a leftover, nor a session of the user's
        pane, shared = self._viewed(task_id, live)
        if shared:
            raise SessionHostError(SHARED_SESSION_MESSAGE)
        if self._is_home(pane):
            self._ensure_session_options(task_id)
            target = f"={_session_name(task_id)}"
            window_id = None  # the viewer follows the Agent among the windows of its own
        else:
            target = pane.target  # which selects the window and the pane too
            window_id = pane.window_id
        command = [
            *(os.path.abspath(tmux), *self._socket, *self._config),
            # Never a server of cdeck's making. UTF-8 whatever the locale, and what the
            # viewer's terminal can show beyond what its TERM says: 24-bit colour and links.
            *("-N", "-u", "-T", "RGB,hyperlinks"),
            *("attach-session", "-t", target),
        ]
        try:
            ours, theirs = os.openpty()
            try:
                termios.tcsetwinsize(ours, (rows, columns))
                os.set_blocking(ours, False)
                client = subprocess.Popen(
                    [sys.executable, "-I", "-c", ATTACHER, *command],
                    stdin=theirs,
                    stdout=theirs,
                    stderr=theirs,
                    env={**_tmux_environment(), "TERM": "xterm-256color"},
                    start_new_session=True,  # so that it can have a controlling terminal
                )
            except BaseException:
                os.close(ours)
                raise
            finally:
                os.close(theirs)
        except OSError as error:
            raise SessionHostError(f"Could not run a tmux client: {error}") from error
        is_stale = partial(self._is_stale, task_id, pane.session_id, window_id)
        return _TmuxAttachment(ours, client, is_stale)

    def paste_image(self, task_id: int, name: str, content: bytes) -> None:
        pane = self._pane_to_paste_into(task_id)
        # The key is on the pane before anything is saved under it, or that would be removed.
        key = pane.key or self._give_key(pane.id)
        path = self._images.save(key, name, content)
        with self._typing_into(pane.id):
            self._paste(pane.id, path)

    def paste_file(self, task_id: int, owner: str, name: str, content: bytes) -> None:
        pane = self._pane_to_paste_into(task_id)
        # A space, so that the paths of several files don't run together.
        path = self._files.save(owner, name, content) + " "
        with self._typing_into(pane.id):
            self._paste(pane.id, path)

    def type_prompt(self, task_id: int, text: str, stash_keys: tuple[str, ...] = ()) -> None:
        text = typeable(text)
        pane = self._pane_to_paste_into(task_id)
        with self._typing_into(pane.id):
            try:
                if stash_keys:
                    self._ensure_nothing_stashed(pane.id)
                    if not self._press(pane.id, *stash_keys):
                        raise SessionHostError(f"{ASKS_FIRST}, so cdeck typed nothing.")
                    time.sleep(STASH_SECONDS)
                if not self._paste(pane.id, text, unless_asked=True):
                    left = STASHED_DRAFT if stash_keys else ""
                    raise SessionHostError(f"{ASKS_FIRST}, so cdeck typed nothing.{left}")
                time.sleep(SUBMIT_SECONDS)
                if not self._press(pane.id, "Enter"):
                    left = STASHED_DRAFT if stash_keys else ""
                    raise SessionHostError(
                        f"{ASKS_FIRST}, so cdeck didn't send what it had pasted. That may still "
                        f"stand in the prompt: delete it there.{left}"
                    )
            except SessionHostError:
                self._pane_to_paste_into(task_id)  # says so if it is because the Session ended
                raise

    def save_file(self, owner: str, name: str, content: bytes) -> str:
        return self._files.save(owner, name, content)

    def discard_file(self, path: str) -> None:
        self._files.discard(path)

    def files_directory(self, owner: str) -> str | None:
        return self._files.directory_of(owner)

    def remove_task_files(
        self, scope: str, kept: Callable[[Collection[int]], Collection[str]]
    ) -> None:
        self._files.remove_unkept(
            lambda: kept({pane.task_id for pane in self._live_panes()}), scope
        )

    def remove_ended_images(self) -> None:
        self._images.remove_unkept(self._live_keys)

    def attach_command(self, task_id: int) -> str | None:
        socket = "".join(f"{shlex.quote(word)} " for word in self._socket)
        # `=` makes tmux match the name exactly; unquoted, zsh would expand it.
        home_command = f"tmux {socket}attach -t '={_session_name(task_id)}'"
        try:
            live = self._live_panes()
            if not any(pane.task_id == task_id for pane in live):
                return home_command
            pane, shared = self._viewed(task_id, live)
            if shared:
                return None
            if self._is_home(pane):
                return home_command
        except SessionHostError:
            return home_command  # no caller can do better with the failure
        return f"tmux {socket}attach -t {shlex.quote(pane.target)}"

    def _pane_to_paste_into(self, task_id: int) -> _AgentPane:
        """The Agent's pane of the Task's live Session.

        Raises SessionHostError if there is none, or tmux can't be queried.
        """
        live = self._live_panes()
        if not any(pane.task_id == task_id for pane in live):
            raise SessionHostError("The Session is no longer live.")
        pane, _ = self._viewed(task_id, live)
        return pane

    def _with_cdeck_command(
        self, environment: dict[str, str], inherited: Mapping[str, str], task_id: int
    ) -> dict[str, str]:
        """The environment with `cdeck` found on the PATH, cdeck's address given in `CDECK_URL`
        and the Task the Session is on in `CDECK_SESSION_TASK`, which the command sends to say
        whose Session it runs in. Without the command's directory, the Session still opens.
        """
        environment["CDECK_SESSION_TASK"] = str(task_id)
        try:
            directory = ensure_command_directory(self._data_dir)
        except OSError as error:
            logger.warning("The `cdeck` command is not offered to a Session: %s", error)
            return environment
        path = environment.get("PATH") or inherited.get("PATH") or os.environ.get("PATH", "")
        environment["PATH"] = os.pathsep.join(filter(None, [directory, path]))
        if self._cdeck_url:
            environment["CDECK_URL"] = self._cdeck_url
        return environment

    def _agent_environment(self) -> dict[str, str]:
        """The environment a new Session's Agent inherits, as far as it can be told: that of the
        tmux server, or cdeck's if none answers, as the one then started takes it on.
        """
        try:
            result = self._tmux("show-environment", "-g")
        except SessionHostError:
            return _tmux_environment()  # the launch says what is wrong
        if result.returncode != 0:
            return _tmux_environment()
        lines = result.stdout.splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    def _save_settings(self, key: str, settings: str) -> str:
        """Save the settings of the Session with this key in a file of cdeck's that only the user
        can read, and return its path. Those of ended Sessions are removed first.

        Raises SessionHostError if it can't be saved.
        """
        path = os.path.join(self._settings_dir, f"{key}.json")
        try:
            os.makedirs(self._settings_dir, mode=0o700, exist_ok=True)
            self._remove_ended_settings()
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with open(handle, "w", encoding="ascii") as file:
                file.write(settings)
        except OSError as error:
            raise SessionHostError(f"Could not save the settings: {error}") from error
        return path

    def _remove_ended_settings(self) -> None:
        """Remove the settings of Sessions that have ended, as far as that is possible."""
        # A recent file may be of a Session still being opened, which is not listed yet.
        before = time.time() - SETTINGS_KEPT_SECONDS
        with contextlib.suppress(OSError, SessionHostError):
            old = [e for e in os.scandir(self._settings_dir) if e.stat().st_mtime < before]
            if old:
                live = {f"{key}.json" for key in self._live_keys()}
                for entry in old:
                    if entry.name not in live:
                        remove_if_there(entry.path)

    def _marked_panes(self) -> list[_AgentPane]:
        """Every pane marked as an Agent's, dead ones included, once for each tmux session it is
        in: more than one if its window is linked into several, or the session is grouped.

        Raises SessionHostError if tmux can't be queried.
        """
        # The name comes last, as it may hold spaces. A space is the delimiter because tmux
        # prints a tab as `_` in a non-UTF-8 locale.
        names = (
            *(AGENT_PANE, OWN_SESSION, STARTED, STATE, CONVERSATION, SESSION_KEY, USAGE, MODEL),
            MAIN_TURN,
        )
        options = " ".join(f"#{{{name}}}" for name in names)
        fields = (
            "#{pane_dead} #{pane_id} #{session_id} #{window_id} #{session_created} "
            f"{options} #{{session_name}}"
        )
        result = self._tmux("list-panes", "-a", "-F", fields)
        if result.returncode != 0:
            if _no_server(result.stderr):
                return []
            raise _tmux_failure(result)
        found = []
        for line in result.stdout.splitlines():
            # Five fields come before the options, and the name after them.
            dead, pane, session, window, created, marked, *values = line.split(" ", 5 + len(names))
            if TASK_ID.fullmatch(marked):
                found.append(
                    _AgentPane(int(marked), pane, dead != "0", session, window, created, *values)
                )
        return found

    def _live_panes(self) -> list[_AgentPane]:
        """The Agent's pane of every live Session, once for each tmux session it is in. The records
        of a Session launched by an earlier version of cdeck are moved onto its pane first.

        Raises SessionHostError if tmux can't be queried.
        """
        panes = self._marked_panes()
        old = {pane.id for pane in panes if not pane.dead and not pane.started}
        if old:
            for pane_id in old:
                self._move_records([pane for pane in panes if pane.id == pane_id])
            panes = self._marked_panes()
        return [pane for pane in panes if not pane.dead]

    def _move_records(self, places: list[_AgentPane]) -> None:
        """Move the records of a Session launched by an earlier version of cdeck from its tmux
        session onto its pane, which `places` list, so that they travel with it.
        """
        home = next((pane for pane in places if self._is_home(pane)), None)
        pane = home or places[0]
        # `-o` leaves what the Session has reported meanwhile, and `-q` makes that no error.
        set_once = ("set-option", "-poq", "-t", pane.target)
        if home is not None:
            # While it is where it was launched, the formats give the session's records.
            commands = [
                ("set-option", "-poqF", "-t", pane.target, name, f"#{{{name}}}") for name in RECORDS
            ]
            started = home.created
        else:
            # Where it is now, they would give another's. Its own are still on the tmux session
            # it was launched in, unless that has gone.
            left, created = self._left_behind(pane.task_id)
            commands = [(*set_once, name, left.get(name, "")) for name in RECORDS]
            started = created or pane.created
        commands.append((*set_once, STARTED, started))
        # Read by tmux from standard input, as a record can outgrow what it takes as arguments.
        # A pane gone meanwhile has nothing to move.
        self._tmux("source-file", "-", input="".join(f"{shlex.join(c)}\n" for c in commands))

    def _left_behind(self, task_id: int) -> tuple[dict[str, str], str | None]:
        """The records on the tmux session cdeck made for the Task, and when that was created;
        nothing if it is not there.

        Raises SessionHostError if tmux can't be queried.
        """
        if not self._is_cdecks(task_id):
            return {}, None
        target = f"={_session_name(task_id)}:"
        records = {}
        for name in RECORDS:
            # The session's own option: a format would give that of its active pane, if it has one.
            result = self._tmux("show-options", "-qv", "-t", target, name)
            records[name] = result.stdout.removesuffix("\n")
        result = self._tmux("list-panes", "-t", target, "-F", "#{session_created}")
        return records, next(iter(result.stdout.split()), None)

    def _is_cdecks(self, task_id: int) -> bool:
        """Whether there is a tmux session of the Task's name that cdeck made.

        Raises SessionHostError if tmux can't be queried.
        """
        target = f"={_session_name(task_id)}:"
        result = self._tmux("show-options", "-qv", "-t", target, OWN_SESSION)
        if result.returncode != 0:
            if _gone(result.stderr):
                return False
            raise _tmux_failure(result)
        if result.stdout.strip():
            return result.stdout.strip() == str(task_id)
        # One launched by an earlier version of cdeck is told by its hooks.
        result = self._tmux("show-hooks", "-t", target)
        if result.returncode != 0:
            if _gone(result.stderr):
                return False
            raise _tmux_failure(result)
        return AGENT_PANE in result.stdout

    def _is_home(self, pane: _AgentPane) -> bool:
        """Whether the pane is in the tmux session cdeck made for its Task."""
        if pane.session_name != _session_name(pane.task_id):
            return False
        if pane.own_session:
            return pane.own_session == str(pane.task_id)
        return self._is_cdecks(pane.task_id)

    def _viewed(self, task_id: int, live: list[_AgentPane]) -> tuple[_AgentPane, bool]:
        """Where the Task's live Session is viewed, of the places `live` lists it in, and whether
        another Task's Agent is there too. The Task's own tmux session is preferred, and else one
        with no other's.
        """

        def shared(pane: _AgentPane) -> bool:
            return any(
                other.session_id == pane.session_id and other.task_id != task_id for other in live
            )

        places = [pane for pane in live if pane.task_id == task_id]
        if len(places) > 1:
            places.sort(key=lambda pane: (not self._is_home(pane), shared(pane)))
        return places[0], shared(places[0])

    def _live_keys(self) -> set[str]:
        """The keys of every live Session.

        Raises SessionHostError if tmux can't be queried.
        """
        return {pane.key for pane in self._live_panes()}

    def _is_stale(self, task_id: int, session_id: str, window_id: str | None) -> bool:
        """Whether a viewer of this tmux session no longer sees the Task's Session alone; with
        `window_id`, also whether the Agent's pane has left that window of it.

        Raises SessionHostError if tmux can't be queried.
        """
        there = [
            pane for pane in self._marked_panes() if pane.session_id == session_id and not pane.dead
        ]
        if {pane.task_id for pane in there} != {task_id}:
            return True
        return window_id is not None and all(pane.window_id != window_id for pane in there)

    def _give_key(self, pane: str) -> str:
        """Give the pane of a Session without a key one, and return the key it then has.

        Raises SessionHostError if tmux can't be told.
        """
        result = self._tmux(
            # `-o` leaves a key set meanwhile, and `-q` keeps that from being an error.
            *("set-option", "-poq", "-t", pane, SESSION_KEY, uuid4().hex),
            *(";", "display-message", "-p", "-t", pane, f"#{{{SESSION_KEY}}}"),
        )
        key = result.stdout.strip()
        if result.returncode != 0 or not key:
            raise _tmux_failure(result)
        return key

    def _typing_into(self, pane: str) -> Lock:
        """What keeps two that put something into this pane's prompt from interleaving."""
        return self._typing.setdefault(pane, Lock())

    def _ensure_nothing_stashed(self, pane: str) -> None:
        """Raise SessionHostError unless the pane's screen shows that the Agent holds no stashed
        draft. With one, the stash keys would bring it back into an empty prompt, to be sent with
        the text, or replace it with the draft that is there. The screen is read again for a
        moment, whether it shows one or not, as it may not yet be redrawn after a send or a resize.
        """
        launchers = (self._launcher, *self._launchers.values())
        last_shown = time.monotonic()  # as far as can be told: it may have been until now
        deadline = last_shown + REDRAW_SECONDS
        while True:
            result = self._tmux(
                *("display-message", "-p", "-t", pane, "#{pane_width}"),
                *(";", "capture-pane", "-p", "-t", pane),  # the Agent's screen, even in copy mode
            )
            if result.returncode != 0:
                raise _tmux_failure(result)
            width, _, screen = result.stdout.partition("\n")
            if int(width) < NARROWEST_READABLE_COLUMNS:
                raise SessionHostError(
                    "The Session's pane is too narrow to see whether a draft is stashed. Widen "
                    "it, then try again."
                )
            now = time.monotonic()
            if not any(launcher.shows_stashed_draft(screen) for launcher in launchers):
                if now - last_shown >= NO_STASH_SECONDS:
                    return
                time.sleep(WATCH_INTERVAL_SECONDS)
                continue
            last_shown = now
            if now >= deadline:
                raise SessionHostError(
                    "A draft is stashed in the Session's prompt, and typing now could lose it. "
                    "Send it or bring it back into the prompt, then try again."
                )
            time.sleep(WATCH_INTERVAL_SECONDS)

    def _press(self, pane: str, *keys: str) -> bool:
        """Press these keys, named as tmux names them, in the pane, which leaves any mode first.
        Returns whether it did: not if the Agent needs input.

        Raises SessionHostError if tmux can't.
        """
        return self._unless_asked(pane, [["send-keys", "-t", pane, *keys]])

    def _paste(self, pane: str, text: str, unless_asked: bool = False) -> bool:
        """Paste the text into the pane, bracketed if the program there asks for that. Nothing
        is added to it. A pane in a mode, as after scrolling back, leaves it. Returns whether it
        did: with `unless_asked`, not if the Agent needs input.

        Raises SessionHostError if tmux can't.
        """
        buffer = f"cdeck-{uuid4().hex}"  # of its own, as pastes may overlap
        # By standard input, as the text may be longer than an argument may be.
        load = ("load-buffer", "-b", buffer, "-")
        paste = ["paste-buffer", "-p", "-d", "-b", buffer, "-t", pane]
        pasted = False
        try:
            if unless_asked:
                pasted = self._unless_asked(pane, [paste], first=load, input=text)
            else:
                # In a mode, such as copy mode, tmux would not know that the program asks for
                # brackets. In one command with the paste, so that nothing comes between them.
                leave = ("copy-mode", "-q", "-t", pane)
                result = self._tmux(*load, ";", *leave, ";", *paste, input=text)
                if result.returncode != 0:
                    raise _tmux_failure(result)
                pasted = True
        finally:
            if not pasted:
                with contextlib.suppress(SessionHostError):
                    self._tmux("delete-buffer", "-b", buffer)
        return pasted

    def _unless_asked(
        self,
        pane: str,
        commands: list[list[str]],
        first: tuple[str, ...] = (),
        input: str = "",
    ) -> bool:
        """Have the pane leave any mode and run these tmux commands, unless its Agent needs input
        by then. Returns whether they were run. `first` is run in any case, with this input.

        tmux looks at the state and runs them in one go, so nothing reported comes in between.

        Raises SessionHostError if tmux can't.
        """
        run = " ; ".join(map(shlex.join, [["copy-mode", "-q", "-t", pane], *commands]))
        result = self._tmux(
            *((*first, ";") if first else ()),
            *("if-shell", "-F", "-t", pane, NEEDS_INPUT, "display-message -p asked", run),
            input=input,
        )
        if result.returncode != 0:
            raise _tmux_failure(result)
        return result.stdout.strip() != "asked"

    def _open(
        self, destination: ExchangeDestination, spec: str, working_dir: str, model: str | None
    ) -> str:
        """Create the tmux session that runs the launch script, and return the id of its pane."""
        task_id = destination.task_id
        name = _session_name(task_id)
        target = ("-t", f"={name}:")  # its one window and pane, as yet
        close = _close_leftover_command(task_id, only_if_gone=True)
        # Empty, a record is still the pane's own: it can't take the value of a tmux session the
        # pane is moved into.
        pane_options = [(name, "") for name in RECORDS]
        pane_options.append((STARTED, str(int(destination.launched_at))))
        pane_options.append((MODEL, model or ""))
        try:
            result = self._tmux(
                *("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", name, "--"),
                *(sys.executable, "-I", "-c", LAUNCH_SCRIPT, spec),
                # In the same command, so they apply however soon the Agent exits. Its pane is
                # kept once exited, for the watch, without tmux's own "Pane is dead" line, and
                # the user's config must not destroy a detached session. The hooks close the
                # session if the user closes the Agent's pane or its window.
                *(";", "set-option", *target, OWN_SESSION, str(task_id)),
                *(";", "set-option", "-p", *target, AGENT_PANE, str(task_id)),
                *(
                    word
                    for option in pane_options
                    for word in (";", "set-option", "-p", *target, *option)
                ),
                *(";", "set-option", "-p", *target, SESSION_KEY, destination.key),
                *(";", "set-option", "-p", *target, "remain-on-exit", "on"),
                *(";", "set-option", "-wq", *target, "remain-on-exit-format", ""),
                *(";", "set-option", *target, "destroy-unattached", "off"),
                *(word for command in _session_option_commands(name) for word in (";", *command)),
                *(";", "set-hook", *target, "after-kill-pane", close),
                # tmux runs this one as if for the newest session, so it closes any of cdeck's.
                *(";", "set-hook", *target, "window-unlinked", _close_leftovers_command()),
                cwd=working_dir,
            )
            if result.returncode != 0 or not result.stdout.strip():
                raise _tmux_failure(result)
        except SessionHostError as error:
            # tmux may have created the session before failing. A duplicate is another's.
            if not _is_duplicate(error):
                with contextlib.suppress(SessionHostError):  # the launch's failure is reported
                    self._kill(f"={name}")
            raise
        return result.stdout.strip()

    def _ensure_session_options(self, task_id: int) -> None:
        """Set cdeck's options on the Task's tmux session, which is cdeck's and has none of them
        if it was launched before they were set. Nothing is set once the Agent's pane has gone
        from it.

        Raises SessionHostError if tmux can't be told.
        """
        name = _session_name(task_id)
        has_agent = f"#{{W:#{{P:{_agent_mark(task_id)}}}}}"  # in any of its windows
        # One string for tmux to parse, which quoting as for a shell suits.
        commands = " ; ".join(map(shlex.join, _session_option_commands(name)))
        result = self._tmux("if-shell", "-F", "-t", f"={name}:", has_agent, commands)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _watch(self, task_id: int, pane: str, name: str) -> None:
        """Wait out the early-exit watch, then have the tmux session close when the Agent exits.

        Raises SessionHostError, leaving no tmux session behind, if the Agent exits first.
        """
        try:
            deadline = time.monotonic() + self._watch_seconds
            while time.monotonic() < deadline:
                self._ensure_running(pane, name)
                time.sleep(WATCH_INTERVAL_SECONDS)
            # Only now that its output is no longer wanted. The pane goes first, in case the
            # user moved it elsewhere. That takes the session with it, unless it holds other
            # panes.
            close = f"kill-pane -t {pane} ; {_close_leftover_command(task_id)}"
            result = self._tmux("set-hook", "-p", "-t", pane, "pane-died", close)
            # It may have exited before the hook was set, and then its pane is still there.
            self._ensure_running(pane, name)
            if result.returncode != 0:
                raise _tmux_failure(result)
        except SessionHostError:
            self._discard(task_id, pane)
            raise

    def _ensure_running(self, pane: str, name: str) -> None:
        """Raise SessionHostError unless the program in the pane is still running."""
        deadline = time.monotonic() + STATUS_WAIT_SECONDS
        while True:
            dead, status, ended_by = self._pane_state(pane, name)
            if dead == "0":
                return
            # A pane can be dead before tmux knows how its program ended.
            if status or ended_by or time.monotonic() >= deadline:
                break
            time.sleep(WATCH_INTERVAL_SECONDS)
        how = "exited"
        if status:
            how = f"exited with status {status}"
        elif ended_by:
            how = f"was ended by signal {ended_by}"
        raise SessionHostError(
            f"{name} {how} right after starting.",
            output=self._output(pane),
        )

    def _pane_state(self, pane: str, name: str) -> list[str]:
        """Whether the pane is dead, and its program's exit status and ending signal, each empty
        unless known.

        Raises SessionHostError if the pane is gone.
        """
        fields = "#{pane_id} #{pane_dead} #{pane_dead_status} #{pane_dead_signal}"
        result = self._tmux("list-panes", "-t", pane, "-F", fields)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)
        for line in result.stdout.splitlines():  # every pane of the window, if the user split it
            found, *state = line.split(" ")
            if found == pane:
                return state
        # An exited pane is kept during the watch, so someone ended the tmux session itself.
        raise SessionHostError(f"The Session was stopped while {name} was starting.")

    def _output(self, pane: str) -> str | None:
        """What the pane shows and has scrolled away; None if nothing can be read."""
        # A program that exits without leaving the alternate screen shows nothing there. `-a`
        # then reads what was printed before it entered that screen.
        for screen in ((), ("-a", "-q")):
            try:
                result = self._tmux("capture-pane", "-p", "-J", "-S", "-", *screen, "-t", pane)
            except SessionHostError:
                return None  # the exit is still worth reporting
            lines = [line.rstrip() for line in result.stdout.splitlines()]
            text = "\n".join(lines).strip("\n")
            if text:
                return text[-MAX_OUTPUT_CHARACTERS:]
        return None

    def _ensure_not_running_elsewhere(self, task_id: int) -> None:
        """Raise SessionHostError if the Task has a live Session that a new tmux session would not
        collide with: one whose pane was moved.
        """
        places = [pane for pane in self._live_panes() if pane.task_id == task_id]
        name = _session_name(task_id)
        if places and all(pane.session_name != name for pane in places):
            raise SessionHostError("The Task already has a live Session.")

    def _clear_leftover(self, task_id: int) -> bool:
        """Get the tmux session that has the Task's name out of the way of a launch, if it can be,
        and return whether it was.

        One in which nothing runs is removed: one is left if cdeck dies during a watch, or by a
        user's `remain-on-exit`. One of cdeck's that doesn't hold the Task's Agent is renamed, and
        what runs in it goes on.
        """
        if self._nothing_runs(task_id):
            self._kill(f"={_session_name(task_id)}")
            return True
        name = _session_name(task_id)
        holds = any(
            pane.task_id == task_id and pane.session_name == name for pane in self._live_panes()
        )
        if holds or not self._is_cdecks(task_id):
            return False
        self._rename_leftover(name)
        return True

    def _rename_leftover(self, name: str) -> None:
        """Rename cdeck's tmux session to `<name>-left`, numbered if taken, and unset its hooks,
        which name it.
        """
        for number in itertools.count(1):
            new = f"{name}-left" if number == 1 else f"{name}-left-{number}"
            target = ("-t", f"={new}:")
            result = self._tmux(
                # What follows is not run if the name is taken.
                *("rename-session", "-t", f"={name}", new),
                *(";", "set-hook", "-u", *target, "after-kill-pane"),
                *(";", "set-hook", "-u", *target, "window-unlinked"),
            )
            if result.returncode == 0:
                return
            if "duplicate session" not in result.stderr:
                raise _tmux_failure(result)

    def _nothing_runs(self, task_id: int) -> bool:
        """Whether there is a tmux session of the Task's name with only exited programs in it."""
        target = f"={_session_name(task_id)}:"
        result = self._tmux("list-panes", "-s", "-t", target, "-F", "#{pane_dead}")
        return result.returncode == 0 and set(result.stdout.split()) == {"1"}

    def _end(self, task_id: int, own: list[_AgentPane], panes: list[_AgentPane]) -> None:
        """End these panes of the Task's Agent, given every marked pane. The Task's tmux session
        goes too, with whatever the user added to it, unless it holds another Task's Agent.

        Raises SessionHostError if tmux can't.
        """
        ids = {pane.id for pane in own}
        sessions = {pane_id: set() for pane_id in ids}
        for pane in own:
            sessions[pane.id].add(pane.session_id)
        at_home = all(len(found) == 1 for found in sessions.values()) and all(
            self._is_home(pane) for pane in own
        )
        alone = not any(
            pane.session_name == _session_name(task_id) and pane.task_id != task_id
            for pane in panes
        )
        if at_home and alone:
            # `=`: without it tmux would also take a session whose name only begins like this.
            self._kill(f"={_session_name(task_id)}")
            return
        for pane_id in ids:
            result = self._tmux("kill-pane", "-t", pane_id)
            if result.returncode != 0 and not _gone(result.stderr):
                raise _tmux_failure(result)
        if self._is_cdecks(task_id):
            self._close_leftover(task_id)

    def _close_leftover(self, task_id: int) -> None:
        """Close the tmux session of the Task's name, which the caller knows to be cdeck's, if it
        holds no Agent's pane.
        """
        name = _session_name(task_id)
        result = self._tmux("if-shell", "-F", _leftover(name), f"kill-session -t ={name}")
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _kill(self, target: str) -> None:
        """End the tmux session of the target, if it is still there."""
        result = self._tmux("kill-session", "-t", target)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _discard(self, task_id: int, pane_id: str) -> None:
        """End what a failed launch left of its Session, as far as that is possible."""
        # The launch's own failure is the one to report.
        with contextlib.suppress(SessionHostError):
            panes = self._marked_panes()
            own = [pane for pane in panes if pane.id == pane_id]
            if own:
                self._end(task_id, own, panes)
            # Still there if the user closed the Agent's pane in it.
            if self._is_cdecks(task_id):
                self._close_leftover(task_id)

    def _tmux(
        self, *args: str, cwd: str | None = None, input: str = ""
    ) -> subprocess.CompletedProcess[str]:
        command = ["tmux", *self._socket, *self._config, *args]
        env = _tmux_environment()
        for attempt in range(1, SERVER_EXIT_RETRIES + 1):
            try:
                result = subprocess.run(
                    command,
                    cwd=cwd,
                    env=env,
                    input=input,  # never what cdeck was given
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=TIMEOUT_SECONDS,
                )
            except FileNotFoundError as error:
                if cwd is not None and error.filename == cwd:
                    raise SessionHostError(
                        f"The working directory {cwd} does not exist."
                    ) from error
                raise SessionHostError("tmux is not installed or not on cdeck's PATH.") from error
            except subprocess.TimeoutExpired as error:
                raise SessionHostError(
                    f"tmux did not answer within {TIMEOUT_SECONDS} s."
                ) from error
            except OSError as error:
                raise SessionHostError(f"Could not run tmux: {error}") from error
            # A server that was just shutting down, as it does when its last session closes.
            if "server exited unexpectedly" not in result.stderr:
                break
            time.sleep(0.05 * attempt)
        return result


class _OnFirstRead(Mapping[str, str]):
    """What `look_up` returns, which is called only once this is first read."""

    def __init__(self, look_up: Callable[[], dict[str, str]]) -> None:
        self._look_up = look_up

    @cached_property
    def _found(self) -> dict[str, str]:
        return self._look_up()

    def __getitem__(self, name: str) -> str:
        return self._found[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._found)

    def __len__(self) -> int:
        return len(self._found)


class _TmuxAttachment:
    """A `tmux attach` client in a pseudo-terminal of its own, spoken to through its other end.

    Nothing is held here: output stays in the kernel's small buffer until it is read, and while
    that is full, it is tmux that has to wait.
    """

    def __init__(
        self, pty_fd: int, client: subprocess.Popen[bytes], is_stale: Callable[[], bool]
    ) -> None:
        """`is_stale` says whether the client no longer shows its Task's Session alone, and raises
        SessionHostError if that can't be told. It blocks.
        """
        self._pty_fd: int | None = pty_fd  # of cdeck's end; None once closed
        self._client = client
        self._waiting: set[asyncio.Future[None]] = set()
        self._is_stale = is_stale
        self._stale = False  # once it has been found to be, and the client ended
        self._closing = asyncio.Event()
        self._watch: asyncio.Task[None] | None = None  # from the first read on

    async def read(self) -> bytes:
        loop = asyncio.get_running_loop()
        if self._watch is None and self._pty_fd is not None:
            self._watch = loop.create_task(self._watch_staleness())
        while self._pty_fd is not None and not self._stale:
            # Waited for even when there is output already, so that a client printing without
            # pause leaves the event loop its turns.
            await self._ready(loop.add_reader, loop.remove_reader)
            if self._pty_fd is None or self._stale:
                break
            try:
                return os.read(self._pty_fd, READ_BYTES)
            except BlockingIOError:
                continue
            except OSError as error:
                if error.errno != errno.EIO:  # what Linux says once the client has gone
                    raise
                break
        return b""

    async def write(self, data: bytes) -> None:
        if not data or self._pty_fd is None or self._stale:
            return
        # Looked at first, so that nothing typed reaches what the client has come to show.
        try:
            stale = await asyncio.to_thread(self._is_stale)
        except SessionHostError:
            return  # it can't be told where this would go
        if stale:
            self._end()
        loop = asyncio.get_running_loop()
        left = memoryview(data)
        while left and self._pty_fd is not None and not self._stale:
            try:
                left = left[os.write(self._pty_fd, left) :]
            except BlockingIOError:
                await self._ready(loop.add_writer, loop.remove_writer)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                break

    def resize(self, columns: int, rows: int) -> None:
        if self._pty_fd is not None:
            termios.tcsetwinsize(self._pty_fd, (rows, columns))

    async def close(self) -> None:
        pty_fd, self._pty_fd = self._pty_fd, None
        if pty_fd is None:
            return
        loop = asyncio.get_running_loop()
        loop.remove_reader(pty_fd)
        loop.remove_writer(pty_fd)
        for waiting in self._waiting:
            _wake(waiting)
        os.close(pty_fd)
        self._client.terminate()
        self._closing.set()
        # Carried through even if the caller is cancelled, as when cdeck shuts down.
        await asyncio.shield(self._finish())

    async def _finish(self) -> None:
        await asyncio.to_thread(_reap, self._client)
        if self._watch is not None:
            await asyncio.wait((self._watch,))  # which ends once a look it is taking has

    async def _watch_staleness(self) -> None:
        """End the client once it is stale, looking until then or until closed."""
        while not self._stale:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._closing.wait(), STALE_INTERVAL_SECONDS)
                return
            with contextlib.suppress(SessionHostError):  # looked at again in a moment
                if await asyncio.to_thread(self._is_stale):
                    self._end()

    def _end(self) -> None:
        """End the client, and have the reader and the writer finish."""
        if self._pty_fd is None or self._stale:
            return
        self._stale = True
        self._client.terminate()
        for waiting in self._waiting:
            _wake(waiting)

    async def _ready(self, watch: Callable[..., object], unwatch: Callable[[int], object]) -> None:
        """Wait until the pty can be read from or written to, or is closed."""
        pty_fd = self._pty_fd
        assert pty_fd is not None
        waiting: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        watch(pty_fd, _wake, waiting)
        self._waiting.add(waiting)
        try:
            await waiting
        finally:
            self._waiting.discard(waiting)
            if self._pty_fd is not None:  # closing has unwatched it already
                unwatch(pty_fd)


class _EndedAttachment:
    """The attachment of a Session that isn't there, which has no client."""

    async def read(self) -> bytes:
        return b""

    async def write(self, data: bytes) -> None:
        pass

    def resize(self, columns: int, rows: int) -> None:
        pass

    async def close(self) -> None:
        pass


def _wake(waiting: asyncio.Future[None]) -> None:
    if not waiting.done():
        waiting.set_result(None)


def _reap(client: subprocess.Popen[bytes]) -> None:
    """Wait for a client that was told to end, killing one that doesn't."""
    try:
        client.wait(CLOSE_SECONDS)
    except subprocess.TimeoutExpired:
        client.kill()
        client.wait()


def _tmux_environment() -> dict[str, str]:
    """cdeck's environment, as tmux is to get it."""
    # With TMUX set, as when cdeck runs inside tmux, tmux would use that server.
    return {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}


def _session_option_commands(name: str) -> list[list[str]]:
    """The tmux commands that set cdeck's options on the session."""
    target = f"={name}:"
    return [["set-option", "-t", target, option, value] for option, value in SESSION_OPTIONS]


def _agent_mark(task_id: int | str) -> str:
    """The tmux format that is non-empty for the pane of the Task's Agent."""
    return f"#{{?#{{==:#{{{AGENT_PANE}}},{task_id}}},yes,}}"


def _anywhere(marked: str) -> str:
    """The tmux format that is non-empty if any pane of the server gives one for `marked`."""
    return f"#{{S:#{{W:#{{P:{marked}}}}}}}"


def _leftover(name: str, owner: int | str | None = None) -> str:
    """The tmux format that is non-empty if the tmux session of this name is there and holds no
    Agent's pane; with `owner`, only if it is also cdeck's, made for that Task.
    """
    empty = f"#{{?#{{W:#{{P:#{{{AGENT_PANE}}}}}}},,yes}}"
    if owner is not None:
        empty = f"#{{?#{{==:#{{{OWN_SESSION}}},{owner}}},{empty},}}"
    return f"#{{S:#{{?#{{==:#{{session_name}},{name}}},{empty},}}}}"


def _close_leftover_command(task_id: int, only_if_gone: bool = False) -> str:
    """The tmux command, for a hook, that closes the tmux session cdeck made for the Task if it
    holds no Agent's pane; with `only_if_gone`, only once the Task's Agent is nowhere either.

    No client runs a hook's commands, so tmux keeps what they fail with for the next client to
    join, and shows it there in a mode that takes what is typed. So it names no target that may
    be gone.
    """
    return _close_command(str(task_id), only_if_gone)


def _close_command(task: str, only_if_gone: bool) -> str:
    """`_close_leftover_command` for the Task given as text, which may be a tmux format."""
    name = _session_name(task)
    condition = _leftover(name, task)
    if only_if_gone:
        condition = f"#{{?{_anywhere(_agent_mark(task))},,{condition}}}"
    return f"if-shell -F '{condition}' 'kill-session -t ={name}'"


def _close_leftovers_command() -> str:
    """The tmux command, for a hook, that closes every tmux session cdeck made for a Task once
    it holds no Agent's pane and the Task's Agent is nowhere either.

    tmux runs the hook for a window leaving a session as if for the newest session, not the one
    the window left, so the hook can't know which Task's session that was. This command makes
    `_close_leftover_command` for each session named for the Task it was made for, and runs them.
    """
    placeholder = "<task>"
    # Escaped, so that one expansion, for each session, leaves the command for its Task.
    close = _close_command(placeholder, only_if_gone=True)
    for character, literal in (("#", "##"), (",", "#,"), ("}", "#}")):
        close = close.replace(character, literal)
    task = f"#{{{OWN_SESSION}}}"
    close_its_own = close.replace(placeholder, task) + " ;"
    made_for_its_task = f"#{{==:#{{session_name}},{_session_name(task)}}}"
    return f'run-shell -C "#{{S:#{{?{made_for_its_task},{close_its_own},}}}}"'


def _no_server(stderr: str) -> bool:
    """Whether tmux failed only because there is no server, or one without sessions."""
    message = stderr.strip()
    if message == "no current target":  # a server kept up without sessions (`exit-empty off`)
        return True
    return message.startswith("no server running on ") or (
        message.startswith("error connecting to ")
        and message.endswith("(No such file or directory)")
    )


def _gone(stderr: str) -> bool:
    """Whether tmux failed only because what it was asked about is not there."""
    return _no_server(stderr) or stderr.startswith(("can't find ", "no such "))


def _is_duplicate(error: SessionHostError) -> bool:
    """Whether tmux refused a new session because the name is taken."""
    return "duplicate session" in str(error)


def _tmux_failure(result: subprocess.CompletedProcess[str]) -> SessionHostError:
    why = " ".join(result.stderr.split()) or f"it exited with status {result.returncode}"
    return SessionHostError(f"tmux failed: {why}")


def _reported_usage(recorded: str) -> Usage | None:
    """The usage a Session recorded; None if it has recorded none."""
    found = reporting.decode_usage(recorded)
    if found is None:
        return None
    return Usage(
        context_percentage=found["context"],
        five_hour=_limit_use(found["five_hour"]),
        seven_day=_limit_use(found["seven_day"]),
        model=found["model"],
    )


def _limit_use(found: reporting.LimitRecord | None) -> LimitUse | None:
    if found is None:
        return None
    return LimitUse(
        found["used"],
        datetime.fromtimestamp(found["resets_at"], UTC),
        datetime.fromtimestamp(found["reported_at"], UTC),
    )


def _reported_state(recorded: str) -> ReportedState | None:
    """The Session state a Session recorded; None if it has recorded none."""
    found = reporting.decode_state(recorded)
    if found is None:
        return None
    state, since = found
    return ReportedState(state, datetime.fromtimestamp(since, UTC))


def _write_spec(spec: dict[str, object]) -> str:
    """Save the command for the launch script in a file only this user can read."""
    try:
        handle, path = tempfile.mkstemp(prefix="cdeck-launch-", suffix=".json")
        with os.fdopen(handle, "w", encoding="ascii") as file:
            json.dump(spec, file)  # escapes everything that isn't ASCII
    except OSError as error:
        raise SessionHostError(f"Could not prepare the launch: {error}") from error
    return path
