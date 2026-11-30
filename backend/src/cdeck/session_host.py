"""The Session host adapter: the only code that talks to tmux and `claude`, along with its other
parts: `cdeck.session_hook` and `cdeck.session_status_line`, which run inside a Session,
`cdeck.exchange_files`, which holds the exchanges that Sessions save, `cdeck.image_files`, which
holds the images pasted into them, `cdeck.condensing`, which has `claude` condense an exchange, and
`cdeck.skill_listing`, which has `claude` list its skills.

A Session here is a Session of the glossary, one live run of Claude Code, not a database session.
Each one is the tmux session named `task-<task id>`, for as long as Claude Code's own pane is in it.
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
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event
from typing import Protocol
from uuid import uuid4

from cdeck import condensing, session_hook, session_status_line, skill_listing
from cdeck.exchange_files import Exchange, ExchangeFiles, remove_if_there
from cdeck.image_files import ImageFiles
from cdeck.session_errors import CondensingUnfinished, SessionHostError
from cdeck.session_hook import (
    CLAUDE_PANE,
    CONVERSATION,
    STATE,
    ExchangeDestination,
    SessionState,
)
from cdeck.session_status_line import SETTING_SOURCES, USAGE
from cdeck.skill_listing import Skill

__all__ = [
    "MAX_ARGUMENT_BYTES",
    "Attachment",
    "CondensingUnfinished",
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
    "Skill",
    "TmuxSessionHost",
    "Usage",
]


@dataclass(frozen=True)
class NewConversation:
    """A conversation that a launch begins, under an id cdeck chose, by sending `prompt`."""

    id: str  # a UUID
    prompt: str


@dataclass(frozen=True)
class ResumedConversation:
    """An earlier conversation that a launch continues, sending it nothing."""

    id: str


Conversation = NewConversation | ResumedConversation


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


@dataclass(frozen=True)
class LiveSession:
    task_id: int
    started_at: datetime  # UTC
    reported: ReportedState | None = None  # None while the Session has reported nothing
    # The id of the conversation Claude Code is in, once a prompt has been sent in it.
    conversation_id: str | None = None
    usage: Usage | None = None  # None while the Session's status line command has not run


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
        """Open a Session for the Task: `claude` in `working_dir`, holding `conversation`.

        `on_open` is called as soon as the Session is listed as live. This returns once the
        Session has then stayed up for a few seconds. Raises SessionHostError, leaving no
        Session behind, if it can't be launched, or ends in that time because Claude Code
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

    def condense(self, exchange: Exchange, model: str, stop: Event | None = None) -> str:
        """Condense the exchange, with the model of this name, into the text of a Handoff note
        of at most two short lines: where the work stands, then the next step. This takes a
        while. Setting `stop` cuts it short, ending whatever it runs.

        Raises SessionHostError if no note comes of it, as CondensingUnfinished if that is
        because it was cut short, by `stop` or from outside.
        """
        ...

    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        """The skills Claude Code lists in `working_dir`, custom slash commands included and
        those it marks as built-in left out, each name once. With no directory, those it lists
        regardless of Project. Listing sends no prompt, saves no conversation, runs no hooks and
        starts no MCP servers. This takes a moment. Setting `stop` cuts it short, ending whatever
        it runs.

        Raises SessionHostError if they can't be listed, as when cut short.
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
WATCH_SECONDS = 3.0  # Claude Code exiting this soon after its launch makes it a failed one
WATCH_INTERVAL_SECONDS = 0.05
STATUS_WAIT_SECONDS = 2.0  # for tmux to learn how a program that closed its pane ended
MAX_OUTPUT_CHARACTERS = 4000  # of what an exited Claude Code printed, keeping the end
SETTINGS_KEPT_SECONDS = 60.0  # for which combined settings stay, live Session or not
# Linux refuses to run a program with a longer argument.
MAX_ARGUMENT_BYTES = 131_071
READ_BYTES = 65_536  # the most of a viewer's output taken at once
CLOSE_SECONDS = 2.0  # for a viewer's client to end by itself, before it is killed

SESSION_NAME = re.compile(r"task-([1-9][0-9]*)")
# A tmux pane option on Claude's pane holding the Session's key, under which its hooks save its
# exchanges and its images are kept. A Session launched by an earlier version of cdeck has none,
# until an image is pasted into it.
SESSION_KEY = "@cdeck_key"
# How long Claude Code lets a hook run.
HOOK_TIMEOUT_SECONDS = 5
# The tmux session options cdeck sets, on its own Sessions only, whatever the user's config says.
# With the mouse on, the wheel scrolls back through what Claude Code printed, or reaches it if it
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
LAUNCHER = """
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
# For 24-bit colour, Claude Code has to be told that the terminal has it, which tmux does not
# say, and that it is not to keep to 256 colours under tmux. Set here, these reach Claude Code
# alone, not the other panes the user adds to the session.
os.environ["COLORTERM"] = "truecolor"
os.environ["CLAUDE_CODE_TMUX_TRUECOLOR"] = "1"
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
class _ClaudePane:
    """Claude's pane in a live Session, as tmux lists it."""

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
    """Runs each Session as `claude` in a tmux session, which closes when `claude` exits, along
    with any panes and windows the user added to it.

    Liveness follows Claude's pane. While a launch is watched for an early exit, tmux keeps that
    pane once exited, so that its output can be read. Such a pane is not a live Session.

    By default it uses the user's default tmux server, so a plain `tmux attach` works.
    `socket_name` (tmux's `-L`) and `config_file` (`-f`) point it elsewhere. `claude_args` is
    a string of extra `claude` arguments, split as a shell would split it but run by none. A
    `--settings` among them is combined with cdeck's own.
    `exchange_dir` is the directory, cdeck's own, where Sessions save their exchanges; by default
    one in the user's data directory. The images pasted into Sessions are kept in `images`, next to
    it. An exchange is condensed by a `claude` of its own, run
    there, which gets none of `claude_args` and is ended after `condense_timeout_seconds`.
    Skills are listed by another, which gets none of `claude_args` either and is ended after
    `listing_timeout_seconds`; the global ones in an empty directory next to `exchange_dir`.
    """

    def __init__(
        self,
        *,
        claude_args: str = "",
        claude_command: str = "claude",
        socket_name: str | None = None,
        config_file: str | None = None,
        watch_seconds: float = WATCH_SECONDS,
        exchange_dir: str | os.PathLike[str] | None = None,
        condense_timeout_seconds: float = condensing.TIMEOUT_SECONDS,
        listing_timeout_seconds: float = skill_listing.TIMEOUT_SECONDS,
    ) -> None:
        self._claude_command = claude_command
        self._claude_args = shlex.split(claude_args)
        self._socket = [] if socket_name is None else ["-L", socket_name]
        self._config = [] if config_file is None else ["-f", config_file]
        self._watch_seconds = watch_seconds
        self._condense_timeout_seconds = condense_timeout_seconds
        self._listing_timeout_seconds = listing_timeout_seconds
        self._exchanges = ExchangeFiles(exchange_dir)
        data_dir = os.path.dirname(self._exchanges.directory)
        self._images = ImageFiles(os.path.join(data_dir, "images"))
        # Where the settings cdeck has combined with a file of the user's are saved.
        self._settings_dir = os.path.join(data_dir, "settings")
        # Nothing is ever put in it, so that no Project's skills are listed there.
        self._global_listing_dir = os.path.join(data_dir, "global-skills")

    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
    ) -> None:
        # tmux and exec report none of these, or not plainly, so they are checked here.
        _check_working_dir(working_dir)
        claude = self._find_claude()
        destination = ExchangeDestination(
            self._exchanges.directory, uuid4().hex, task_id, time.time()
        )
        given, claude_args = _take_option(self._claude_args, "--settings")
        sources = _setting_sources(claude_args)
        environment = self._claude_environment()
        settings = _launch_settings(destination, working_dir, given, sources, environment)
        if given is not None and not session_status_line.is_inline(given):
            # Not as an argument, which other users could read: the file may hold secrets.
            settings = self._save_settings(destination.key, settings)
        argv = [
            claude,
            *("--settings", settings),
            *_conversation_args(conversation),
            *claude_args,
        ]
        _check_arguments(argv)

        spec = _write_spec({"cwd": working_dir, "argv": argv})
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
            for pane in self._claude_panes()
        ]

    def stop(self, task_id: int) -> None:
        # `=`: without it tmux would also take a session whose name only begins like this.
        self._kill(f"={_session_name(task_id)}")

    def ended_exchanges(self) -> list[Exchange]:
        return self._exchanges.ended(lambda: {pane.key for pane in self._claude_panes()})

    def discard_exchange(self, exchange: Exchange) -> None:
        self._exchanges.discard(exchange)

    def condense(self, exchange: Exchange, model: str, stop: Event | None = None) -> str:
        return condensing.condense(
            self._find_claude(),
            exchange,
            model,
            # Away from any Project, so that nothing of one is read.
            directory=self._exchanges.directory,
            timeout_seconds=self._condense_timeout_seconds,
            stop=stop or Event(),
        )

    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        if working_dir is None:
            working_dir = self._global_listing_dir
            try:
                os.makedirs(working_dir, mode=0o700, exist_ok=True)
            except OSError as error:
                raise SessionHostError(
                    f"Could not make the directory {working_dir}: {error}"
                ) from error
        else:
            _check_working_dir(working_dir)
        return skill_listing.list_skills(
            self._find_claude(),
            working_dir,
            timeout_seconds=self._listing_timeout_seconds,
            stop=stop or Event(),
        )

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
        pane = next((p for p in self._claude_panes() if p.task_id == task_id), None)
        if pane is None:
            raise SessionHostError("The Session is no longer live.")
        # The key is on the pane before anything is saved under it, or that would be removed.
        key = pane.key or self._give_key(pane.id)
        self._paste(pane.id, self._images.save(key, name, content))

    def remove_ended_images(self) -> None:
        self._images.remove_ended(lambda: {pane.key for pane in self._claude_panes()})

    def attach_command(self, task_id: int) -> str:
        # `=` makes tmux match the name exactly; unquoted, zsh would expand it.
        socket = "".join(f"{shlex.quote(word)} " for word in self._socket)
        return f"tmux {socket}attach -t '={_session_name(task_id)}'"

    def _find_claude(self) -> str:
        """The absolute path of `claude`.

        Raises SessionHostError if there is none to run.
        """
        claude = shutil.which(self._claude_command)
        if claude is None:
            raise SessionHostError(
                f"{self._claude_command} is not installed or not on cdeck's PATH."
            )
        return os.path.abspath(claude)

    def _claude_environment(self) -> dict[str, str]:
        """The environment a new Session's `claude` gets, as far as it can be told: that of the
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
                live = {f"{pane.key}.json" for pane in self._claude_panes()}
                for entry in old:
                    if entry.name not in live:
                        remove_if_there(entry.path)

    def _claude_panes(self) -> list[_ClaudePane]:
        """Claude's pane in every live Session.

        Raises SessionHostError if tmux can't be queried.
        """
        # The name comes last, as it may hold spaces. A space is the delimiter because tmux
        # prints a tab as `_` in a non-UTF-8 locale.
        names = (CLAUDE_PANE, STATE, CONVERSATION, SESSION_KEY, USAGE)
        options = " ".join(f"#{{{name}}}" for name in names)
        fields = f"#{{pane_dead}} #{{pane_id}} #{{session_created}} {options} #{{session_name}}"
        result = self._tmux("list-panes", "-a", "-F", fields)
        if result.returncode != 0:
            if _no_server(result.stderr):
                return []
            raise _tmux_failure(result)
        live: dict[int, _ClaudePane] = {}
        for line in result.stdout.splitlines():
            dead, pane, created, marked, *values, name = line.split(" ", 3 + len(names))
            match = SESSION_NAME.fullmatch(name)
            if match and marked == match[1] and dead == "0":
                task_id = int(match[1])
                live[task_id] = _ClaudePane(task_id, pane, created, *values)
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
        """Create the tmux session that runs the launcher, and return the id of its pane."""
        task_id = destination.task_id
        name = _session_name(task_id)
        target = ("-t", f"={name}:")  # its one window and pane, as yet
        close = _close_if_claude_is_gone(task_id)
        try:
            result = self._tmux(
                *("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", name, "--"),
                *(sys.executable, "-I", "-c", LAUNCHER, spec),
                # In the same command, so they apply however soon `claude` exits. Claude's
                # pane is kept once exited, for the watch, without tmux's own "Pane is dead"
                # line, and the user's config must not destroy a detached session. The hooks
                # close the session if the user closes Claude's pane or its window.
                *(";", "set-option", "-p", *target, CLAUDE_PANE, str(task_id)),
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
        launched before they were set. A session without Claude in it is not cdeck's.

        Raises SessionHostError if tmux can't be told.
        """
        name = _session_name(task_id)
        has_claude = f"#{{W:#{{P:{_claude_mark(task_id)}}}}}"  # in any of its windows
        # One string for tmux to parse, which quoting as for a shell suits.
        commands = " ; ".join(map(shlex.join, _session_option_commands(name)))
        result = self._tmux("if-shell", "-F", "-t", f"={name}:", has_claude, commands)
        if result.returncode != 0 and not _gone(result.stderr):
            raise _tmux_failure(result)

    def _watch(self, name: str, pane: str) -> None:
        """Wait out the early-exit watch, then have the tmux session close when `claude` exits.

        Raises SessionHostError, leaving no tmux session behind, if `claude` exits first.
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
            self._discard(f"={name}")  # still there if the user closed Claude's pane in it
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
            f"Claude Code {how} right after starting.", output=self._output(pane)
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
        raise SessionHostError("The Session was stopped while Claude Code was starting.")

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


def _claude_mark(task_id: int) -> str:
    """The tmux format that is non-empty for the pane of the Task's Claude Code."""
    return f"#{{?#{{==:#{{{CLAUDE_PANE}}},{task_id}}},yes,}}"


def _close_if_claude_is_gone(task_id: int) -> str:
    """The tmux command that closes the Task's session once Claude's pane is nowhere any more."""
    name = _session_name(task_id)
    marked = _claude_mark(task_id)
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


def _conversation_args(conversation: Conversation) -> list[str]:
    """The arguments that have `claude` begin or continue the conversation."""
    if isinstance(conversation, ResumedConversation):
        return ["--resume", conversation.id]
    # The prompt comes before the extra arguments, as some of their options take every word after.
    return ["--session-id", conversation.id, conversation.prompt]


def _take_option(claude_args: list[str], option: str) -> tuple[str | None, list[str]]:
    """The value of the option among the arguments, None if it has none, and the other arguments.
    Claude Code heeds only the last `--settings` it is given, so cdeck's must be the only one.
    """
    found, others = None, []
    words = iter(claude_args)
    for word in words:
        if word == "--":  # no options after this
            others += [word, *words]
        elif word == option:
            value = next(words, None)
            if value is None:
                others.append(word)  # for `claude` to refuse
            else:
                found = value
        elif word.startswith(f"{option}="):
            found = word.removeprefix(f"{option}=")
        else:
            others.append(word)
    return found, others


def _setting_sources(claude_args: list[str]) -> list[str]:
    """The settings files the arguments have `claude` load."""
    given, _ = _take_option(claude_args, "--setting-sources")
    if given is None:
        return list(SETTING_SOURCES)
    return [source.strip() for source in given.split(",") if source.strip() in SETTING_SOURCES]


def _launch_settings(
    destination: ExchangeDestination,
    working_dir: str,
    given: str | None,
    sources: list[str],
    environment: dict[str, str],
) -> str:
    """The settings, for `claude --settings`, that have Claude Code report to cdeck's hook and
    status line command, added to those `given` in a `--settings` of the user's. Hooks add to the
    user's own and replace none. The status line command replaces the user's, so it runs that in
    turn, and takes its other options.

    Raises SessionHostError if the user's can't be read or added to.
    """
    tmux = os.path.abspath(shutil.which("tmux") or "tmux")
    settings: dict = {}
    if given is not None:
        try:
            settings = session_status_line.read_settings(given, working_dir)
        except (OSError, ValueError) as error:
            raise _settings_failure(str(error)) from error
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict) or not all(
        isinstance(hooks.get(event, []), list) for event in session_hook.EVENTS
    ):
        raise _settings_failure("Its hooks are not in the form Claude Code takes.")
    hook = {"type": "command", "command": _hook_command(tmux, destination)}
    hook["timeout"] = HOOK_TIMEOUT_SECONDS
    for event in session_hook.EVENTS:
        hooks[event] = [*hooks.get(event, []), {"hooks": [hook]}]
    users_status_line = session_status_line.user_status_line(
        working_dir, sources, given or "", environment
    )
    command = _status_line_command(tmux, working_dir, sources, given or "")
    settings["statusLine"] = {**(users_status_line or {}), "type": "command", "command": command}
    return json.dumps(settings)


def _settings_failure(why: str) -> SessionHostError:
    return SessionHostError(f"Could not add to the --settings in CDECK_CLAUDE_ARGS: {why}")


def _hook_command(tmux: str, destination: ExchangeDestination) -> str:
    # Run by path, without site packages: quick, and sure to be found. Whatever goes wrong, even
    # with the interpreter, Claude Code sees success and is given no output, some of which it
    # would pass to Claude.
    run = [sys.executable, "-I", "-S", session_hook.__file__, tmux, *map(str, destination)]
    return f"{shlex.join(run)} >/dev/null 2>&1 || :"


def _status_line_command(tmux: str, working_dir: str, sources: list[str], given: str) -> str:
    run = [sys.executable, "-I", "-S", session_status_line.__file__]
    run += [tmux, working_dir, ",".join(sources), given]
    # `exec`, so that what Claude Code cancels is the program itself, and then the user's.
    return f"exec {shlex.join(run)}"


def _reported_usage(recorded: str) -> Usage | None:
    """The usage a status line command recorded; None if none has."""
    found = session_status_line.decode_usage(recorded)
    if found is None:
        return None
    return Usage(found["context"], _limit_use(found["five_hour"]), _limit_use(found["seven_day"]))


def _limit_use(found: session_status_line.LimitRecord | None) -> LimitUse | None:
    if found is None:
        return None
    return LimitUse(
        found["used"],
        datetime.fromtimestamp(found["resets_at"], UTC),
        datetime.fromtimestamp(found["reported_at"], UTC),
    )


def _reported_state(recorded: str) -> ReportedState | None:
    """The Session state a hook recorded; None if none has."""
    found = session_hook.decode_state(recorded)
    if found is None:
        return None
    state, since = found
    return ReportedState(state, datetime.fromtimestamp(since, UTC))


def _check_working_dir(working_dir: str) -> None:
    """Refuse a working directory `claude` could not be run in."""
    if not os.path.isdir(working_dir):
        raise SessionHostError(f"The working directory {working_dir} does not exist.")
    if not os.access(working_dir, os.X_OK):
        raise SessionHostError(f"The working directory {working_dir} cannot be entered.")


def _check_arguments(argv: list[str]) -> None:
    """Refuse what the operating system could not pass to `claude`."""
    for word in argv:
        if "\0" in word:
            raise SessionHostError("The text for claude holds a NUL character.")
        size = len(word.encode("utf-8", "surrogateescape"))
        if size > MAX_ARGUMENT_BYTES:
            raise SessionHostError(
                f"The text for claude is too long: {size} bytes, "
                f"where at most {MAX_ARGUMENT_BYTES} can be passed."
            )


def _write_spec(spec: dict[str, object]) -> str:
    """Save the command for the launcher in a file only this user can read."""
    try:
        handle, path = tempfile.mkstemp(prefix="cdeck-launch-", suffix=".json")
        with os.fdopen(handle, "w", encoding="ascii") as file:
            json.dump(spec, file)  # escapes everything that isn't ASCII
    except OSError as error:
        raise SessionHostError(f"Could not prepare the launch: {error}") from error
    return path
