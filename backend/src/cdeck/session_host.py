"""The tmux Session host: the code that runs Sessions of the Agent in tmux, along with its
other parts: `cdeck.exchange_files`, which holds the exchanges that Sessions save, and
`cdeck.image_files`, which holds the images pasted into them. How the Agent is run is up to its
adapter, a `cdeck.agents.launcher.Launcher`. What a Session reports, the host reads through
`cdeck.agents.reporting`.

A Session here is a Session of the glossary, one live run of the Agent, not a database session.
Each one is the tmux session named `task-<task id>`, for as long as the Agent's own pane is in it.
"""

import asyncio
import contextlib
import errno
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import termios
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property, partial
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
    STATE,
    USAGE,
    ExchangeDestination,
    SessionState,
)
from cdeck.exchange_files import Exchange, ExchangeFiles, remove_if_there
from cdeck.image_files import ImageFiles
from cdeck.session_errors import SessionHostError
from cdeck.working_dirs import check_working_dir

__all__ = [
    "Attachment",
    "Conversation",
    "Exchange",
    "LimitUse",
    "LiveSession",
    "NewConversation",
    "ReportedState",
    "ResumedConversation",
    "SessionHost",
    "SessionHostError",
    "SessionState",
    "TmuxSessionHost",
    "Usage",
]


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


class SessionHost(Protocol):
    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
    ) -> None:
        """Open a Session for the Task: the Agent in `working_dir`, holding `conversation`.

        `on_open` is called as soon as the Session is listed as live. This returns once the
        Session has then stayed up for a few seconds. Raises SessionHostError, leaving no
        Session behind, if it can't be launched, or ends in that time because the Agent
        exits or someone stops it.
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

    def discard_exchange(self, exchange: Exchange) -> None:
        """Remove an exchange that has been dealt with. One already gone is not an error.

        Raises SessionHostError if it can't be removed.
        """
        ...

    def attach(self, task_id: int, columns: int, rows: int) -> Attachment:
        """Join a viewer, with a screen of this size, to the Task's live Session. The attachment
        of a Session that isn't there ends at once.

        Raises SessionHostError if no client can be run for the viewer.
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

    def remove_ended_images(self) -> None:
        """Remove the images of every ended Session, whether it ended a moment ago or long before
        this host was made.

        Raises SessionHostError if the Sessions can't be queried, as it then can't tell which
        have ended, or the images can't be removed.
        """
        ...

    def attach_command(self, task_id: int) -> str:
        """The shell command that joins the Task's Session from a terminal."""
        ...


# Per tmux command: a stopped tmux server would otherwise hang the request. Some are run under the
# database's write lock, so even two in a row must give up before SQLite's 5 s busy timeout.
TIMEOUT_SECONDS = 2
SERVER_EXIT_RETRIES = 3
WATCH_SECONDS = 3.0  # the Agent exiting this soon after its launch makes it a failed one
WATCH_INTERVAL_SECONDS = 0.05
STATUS_WAIT_SECONDS = 2.0  # for tmux to learn how a program that closed its pane ended
MAX_OUTPUT_CHARACTERS = 4000  # of what an exited Agent printed, keeping the end
SETTINGS_KEPT_SECONDS = 60.0  # for which saved settings stay, live Session or not
READ_BYTES = 65_536  # the most of a viewer's output taken at once
CLOSE_SECONDS = 2.0  # for a viewer's client to end by itself, before it is killed

SESSION_NAME = re.compile(r"task-([1-9][0-9]*)")
# A tmux pane option on the Agent's pane holding the Session's key, under which it saves its
# exchanges and its images are kept. A Session launched by an earlier version of cdeck has none,
# until an image is pasted into it.
SESSION_KEY = "@cdeck_key"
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


def _session_name(task_id: int) -> str:
    return f"task-{task_id}"


@dataclass(frozen=True)
class _AgentPane:
    """The Agent's pane in a live Session, as tmux lists it."""

    task_id: int
    id: str  # tmux's, such as `%3`
    created: str  # when its tmux session was, in Unix time
    # The values of the options `STATE`, `CONVERSATION`, `SESSION_KEY` and `USAGE`, each empty
    # unless set.
    state: str
    conversation: str
    key: str
    usage: str


class TmuxSessionHost:
    """Runs each Session as the Agent in a tmux session, which closes when the Agent exits, along
    with any panes and windows the user added to it. `launcher`, the Agent's adapter, says how to
    run it.

    Liveness follows the Agent's pane. While a launch is watched for an early exit, tmux keeps that
    pane once exited, so that its output can be read. Such a pane is not a live Session.

    By default it uses the user's default tmux server, so a plain `tmux attach` works.
    `socket_name` (tmux's `-L`) and `config_file` (`-f`) point it elsewhere.
    `exchange_dir` is the directory, cdeck's own, where Sessions save their exchanges; by default
    one in the user's data directory. The images pasted into Sessions are kept in `images`, next to
    it.
    """

    def __init__(
        self,
        launcher: Launcher,
        *,
        socket_name: str | None = None,
        config_file: str | None = None,
        watch_seconds: float = WATCH_SECONDS,
        exchange_dir: str | os.PathLike[str] | None = None,
    ) -> None:
        self._launcher = launcher
        self._socket = [] if socket_name is None else ["-L", socket_name]
        self._config = [] if config_file is None else ["-f", config_file]
        self._watch_seconds = watch_seconds
        self._exchanges = ExchangeFiles(exchange_dir)
        data_dir = os.path.dirname(self._exchanges.directory)
        self._images = ImageFiles(os.path.join(data_dir, "images"))
        # Where the settings the adapter has saved for Sessions are.
        self._settings_dir = os.path.join(data_dir, "settings")

    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
    ) -> None:
        # tmux and exec report none of these, or not plainly, so they are checked here.
        check_working_dir(working_dir)
        destination = ExchangeDestination(
            self._exchanges.directory, uuid4().hex, task_id, time.time()
        )
        command = self._launcher.command(
            Launch(
                conversation,
                working_dir,
                tmux=os.path.abspath(shutil.which("tmux") or "tmux"),
                destination=destination,
                # Asked of tmux only if the adapter reads it, and so after what it checks first.
                environment=_OnFirstRead(self._agent_environment),
                save_settings=partial(self._save_settings, destination.key),
            )
        )

        environment = dict(command.environment)
        spec = _write_spec({"cwd": working_dir, "argv": command.argv, "env": environment})
        name = _session_name(task_id)
        try:
            try:
                pane = self._open(destination, spec, working_dir)
            except SessionHostError as error:
                # Looked for only now, to ask tmux no more than needed before `on_open`.
                if not (_is_duplicate(error) and self._remove_leftover(name)):
                    raise
                pane = self._open(destination, spec, working_dir)
            on_open()
            self._watch(name, pane)
        except SessionHostError:
            remove_if_there(spec)
            raise

    def live_sessions(self) -> list[LiveSession]:
        return [
            LiveSession(
                pane.task_id,
                datetime.fromtimestamp(int(pane.created), UTC),
                _reported_state(pane.state),
                pane.conversation or None,
                _reported_usage(pane.usage),
            )
            for pane in self._agent_panes()
        ]

    def stop(self, task_id: int) -> None:
        # `=`: without it tmux would also take a session whose name only begins like this.
        self._kill(f"={_session_name(task_id)}")

    def ended_exchanges(self) -> list[Exchange]:
        return self._exchanges.ended(lambda: {pane.key for pane in self._agent_panes()})

    def discard_exchange(self, exchange: Exchange) -> None:
        self._exchanges.discard(exchange)

    def attach(self, task_id: int, columns: int, rows: int) -> Attachment:
        tmux = shutil.which("tmux")
        if tmux is None:
            raise SessionHostError("tmux is not installed or not on cdeck's PATH.")
        self._ensure_session_options(task_id)
        command = [
            *(os.path.abspath(tmux), *self._socket, *self._config),
            # Never a server of cdeck's making. UTF-8 whatever the locale, and what the
            # viewer's terminal can show beyond what its TERM says: 24-bit colour and links.
            *("-N", "-u", "-T", "RGB,hyperlinks"),
            *("attach-session", "-t", f"={_session_name(task_id)}"),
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
        return _TmuxAttachment(ours, client)

    def paste_image(self, task_id: int, name: str, content: bytes) -> None:
        pane = next((p for p in self._agent_panes() if p.task_id == task_id), None)
        if pane is None:
            raise SessionHostError("The Session is no longer live.")
        # The key is on the pane before anything is saved under it, or that would be removed.
        key = pane.key or self._give_key(pane.id)
        self._paste(pane.id, self._images.save(key, name, content))

    def remove_ended_images(self) -> None:
        self._images.remove_ended(lambda: {pane.key for pane in self._agent_panes()})

    def attach_command(self, task_id: int) -> str:
        # `=` makes tmux match the name exactly; unquoted, zsh would expand it.
        socket = "".join(f"{shlex.quote(word)} " for word in self._socket)
        return f"tmux {socket}attach -t '={_session_name(task_id)}'"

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
                live = {f"{pane.key}.json" for pane in self._agent_panes()}
                for entry in old:
                    if entry.name not in live:
                        remove_if_there(entry.path)

    def _agent_panes(self) -> list[_AgentPane]:
        """The Agent's pane in every live Session.

        Raises SessionHostError if tmux can't be queried.
        """
        # The name comes last, as it may hold spaces. A space is the delimiter because tmux
        # prints a tab as `_` in a non-UTF-8 locale.
        names = (AGENT_PANE, STATE, CONVERSATION, SESSION_KEY, USAGE)
        options = " ".join(f"#{{{name}}}" for name in names)
        fields = f"#{{pane_dead}} #{{pane_id}} #{{session_created}} {options} #{{session_name}}"
        result = self._tmux("list-panes", "-a", "-F", fields)
        if result.returncode != 0:
            if _no_server(result.stderr):
                return []
            raise _tmux_failure(result)
        live: dict[int, _AgentPane] = {}
        for line in result.stdout.splitlines():
            dead, pane, created, marked, *values, name = line.split(" ", 3 + len(names))
            match = SESSION_NAME.fullmatch(name)
            if match and marked == match[1] and dead == "0":
                task_id = int(match[1])
                live[task_id] = _AgentPane(task_id, pane, created, *values)
        return list(live.values())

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

    def _paste(self, pane: str, text: str) -> None:
        """Paste the text into the pane, bracketed if the program there asks for that. Nothing
        is added to it. A pane in a mode, as after scrolling back, leaves it.

        Raises SessionHostError if tmux can't.
        """
        buffer = f"cdeck-{uuid4().hex}"  # of its own, as pastes may overlap
        result = self._tmux(
            *("set-buffer", "-b", buffer, "--", text),
            # In a mode, such as copy mode, tmux would not know that the program asks for
            # brackets. In one command with the paste, so that nothing comes between them.
            *(";", "copy-mode", "-q", "-t", pane),
            *(";", "paste-buffer", "-p", "-d", "-b", buffer, "-t", pane),
        )
        if result.returncode != 0:
            with contextlib.suppress(SessionHostError):
                self._tmux("delete-buffer", "-b", buffer)
            raise _tmux_failure(result)

    def _open(self, destination: ExchangeDestination, spec: str, working_dir: str) -> str:
        """Create the tmux session that runs the launch script, and return the id of its pane."""
        task_id = destination.task_id
        name = _session_name(task_id)
        target = ("-t", f"={name}:")  # its one window and pane, as yet
        close = _close_if_agent_is_gone(task_id)
        try:
            result = self._tmux(
                *("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", name, "--"),
                *(sys.executable, "-I", "-c", LAUNCH_SCRIPT, spec),
                # In the same command, so they apply however soon the Agent exits. Its pane is
                # kept once exited, for the watch, without tmux's own "Pane is dead" line, and
                # the user's config must not destroy a detached session. The hooks close the
                # session if the user closes the Agent's pane or its window.
                *(";", "set-option", "-p", *target, AGENT_PANE, str(task_id)),
                *(";", "set-option", "-p", *target, SESSION_KEY, destination.key),
                *(";", "set-option", "-p", *target, "remain-on-exit", "on"),
                *(";", "set-option", "-wq", *target, "remain-on-exit-format", ""),
                *(";", "set-option", *target, "destroy-unattached", "off"),
                *(word for command in _session_option_commands(name) for word in (";", *command)),
                *(";", "set-hook", *target, "after-kill-pane", close),
                *(";", "set-hook", *target, "window-unlinked", close),
                cwd=working_dir,
            )
            if result.returncode != 0 or not result.stdout.strip():
                raise _tmux_failure(result)
        except SessionHostError as error:
            # tmux may have created the session before failing. A duplicate is another's.
            if not _is_duplicate(error):
                self._discard(f"={name}")
            raise
        return result.stdout.strip()

    def _ensure_session_options(self, task_id: int) -> None:
        """Set cdeck's options on the Task's tmux session, which has none of them if it was
        launched before they were set. A session without an Agent's pane is not cdeck's.

        Raises SessionHostError if tmux can't be told.
        """
        name = _session_name(task_id)
        has_agent = f"#{{W:#{{P:{_agent_mark(task_id)}}}}}"  # in any of its windows
        # One string for tmux to parse, which quoting as for a shell suits.
        commands = " ; ".join(map(shlex.join, _session_option_commands(name)))
        result = self._tmux("if-shell", "-F", "-t", f"={name}:", has_agent, commands)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _watch(self, name: str, pane: str) -> None:
        """Wait out the early-exit watch, then have the tmux session close when the Agent exits.

        Raises SessionHostError, leaving no tmux session behind, if the Agent exits first.
        """
        try:
            deadline = time.monotonic() + self._watch_seconds
            while time.monotonic() < deadline:
                self._ensure_running(pane)
                time.sleep(WATCH_INTERVAL_SECONDS)
            # Only now that its output is no longer wanted. The pane goes first, in case the
            # user moved it elsewhere. That takes the session with it, unless it holds other
            # panes.
            close = f"kill-pane -t {pane} ; {_kill_if_there(name)}"
            result = self._tmux("set-hook", "-p", "-t", pane, "pane-died", close)
            # It may have exited before the hook was set, and then its pane is still there.
            self._ensure_running(pane)
            if result.returncode != 0:
                raise _tmux_failure(result)
        except SessionHostError:
            self._discard(pane)
            self._discard(f"={name}")  # still there if the user closed the Agent's pane in it
            raise

    def _ensure_running(self, pane: str) -> None:
        """Raise SessionHostError unless the program in the pane is still running."""
        deadline = time.monotonic() + STATUS_WAIT_SECONDS
        while True:
            dead, status, ended_by = self._pane_state(pane)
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
            f"{self._launcher.display_name} {how} right after starting.",
            output=self._output(pane),
        )

    def _pane_state(self, pane: str) -> list[str]:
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
        name = self._launcher.display_name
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

    def _remove_leftover(self, name: str) -> bool:
        """Remove a tmux session of this name in which nothing runs any more, if there is one.

        One is left if cdeck dies during a watch, or by a user's `remain-on-exit`. It is not a
        live Session, but it would take the name.
        """
        result = self._tmux("list-panes", "-s", "-t", f"={name}:", "-F", "#{pane_dead}")
        if result.returncode != 0 or set(result.stdout.split()) != {"1"}:
            return False
        self._kill(f"={name}")
        return True

    def _kill(self, target: str) -> None:
        """End the tmux session of the target, if it is still there."""
        result = self._tmux("kill-session", "-t", target)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _discard(self, target: str) -> None:
        """End the tmux session of a failed launch, as far as that is possible."""
        # The launch's own failure is the one to report.
        with contextlib.suppress(SessionHostError):
            self._kill(target)

    def _tmux(self, *args: str, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
        command = ["tmux", *self._socket, *self._config, *args]
        env = _tmux_environment()
        for attempt in range(1, SERVER_EXIT_RETRIES + 1):
            try:
                result = subprocess.run(
                    command,
                    cwd=cwd,
                    env=env,
                    stdin=subprocess.DEVNULL,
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

    def __init__(self, pty_fd: int, client: subprocess.Popen[bytes]) -> None:
        self._pty_fd: int | None = pty_fd  # of cdeck's end; None once closed
        self._client = client
        self._waiting: set[asyncio.Future[None]] = set()

    async def read(self) -> bytes:
        loop = asyncio.get_running_loop()
        while self._pty_fd is not None:
            # Waited for even when there is output already, so that a client printing without
            # pause leaves the event loop its turns.
            await self._ready(loop.add_reader, loop.remove_reader)
            if self._pty_fd is None:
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
        loop = asyncio.get_running_loop()
        left = memoryview(data)
        while left and self._pty_fd is not None:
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
        # Carried through even if the caller is cancelled, as when cdeck shuts down.
        await asyncio.shield(asyncio.to_thread(_reap, self._client))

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


def _agent_mark(task_id: int) -> str:
    """The tmux format that is non-empty for the pane of the Task's Agent."""
    return f"#{{?#{{==:#{{{AGENT_PANE}}},{task_id}}},yes,}}"


def _close_if_agent_is_gone(task_id: int) -> str:
    """The tmux command that closes the Task's session once the Agent's pane is nowhere any more."""
    name = _session_name(task_id)
    marked = _agent_mark(task_id)
    anywhere = f"#{{S:#{{W:#{{P:{marked}}}}}}}"  # looked for in every session's windows
    return f"if-shell -F -t ={name}: '{anywhere}' '' 'kill-session -t ={name}'"


def _kill_if_there(name: str) -> str:
    """The tmux command that closes the session, for a hook, if it is still there.

    No client runs a hook's commands, so tmux keeps what they fail with for the next client to
    join, and shows it there in a mode that takes what is typed.
    """
    there = f"#{{S:#{{?#{{==:#{{session_name}},{name}}},yes,}}}}"
    return f"if-shell -F '{there}' 'kill-session -t ={name}'"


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
