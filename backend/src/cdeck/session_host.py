"""The Session host adapter: the only code that talks to tmux and `claude`.

A Session here is a Session of the glossary, one live run of Claude Code, not a database session.
Each one is the tmux session named `task-<task id>`.
"""

import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


class SessionHostError(Exception):
    """A Session could not be launched or listed. The message is meant for the user."""


@dataclass(frozen=True)
class LiveSession:
    task_id: int
    started_at: datetime  # UTC


class SessionHost(Protocol):
    def launch(self, task_id: int, working_dir: str, prompt: str) -> None:
        """Open a Session for the Task: a new conversation in `working_dir`, sent `prompt`.

        Raises SessionHostError if it can't be launched.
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

    def attach_command(self, task_id: int) -> str:
        """The shell command that joins the Task's Session from a terminal."""
        ...


TIMEOUT_SECONDS = 5  # per tmux command; a stopped tmux server would otherwise hang the request
SERVER_EXIT_RETRIES = 3
# Linux refuses to run a program with a longer argument.
MAX_ARGUMENT_BYTES = 131_071

SESSION_NAME = re.compile(r"task-([1-9][0-9]*)")

# What tmux runs in a new Session: it reads the command from a file, deletes the file and becomes
# that command. The command can't be given to tmux itself, which limits a whole command to about
# 16 KiB, reads an argument ending in `;` as a command separator and expands `#` in a directory.
# Python ignores some signals, which the command must not inherit.
LAUNCHER = """
import json, os, signal, sys
with open(sys.argv[1], encoding="ascii") as file:
    spec = json.load(file)
os.unlink(sys.argv[1])
for name in ("SIGPIPE", "SIGXFSZ"):
    signal.signal(getattr(signal, name), signal.SIG_DFL)
encode = lambda text: text.encode("utf-8", "surrogateescape")
os.chdir(encode(spec["cwd"]))
argv = [encode(word) for word in spec["argv"]]
os.execv(argv[0], argv)
"""


def _session_name(task_id: int) -> str:
    return f"task-{task_id}"


class TmuxSessionHost:
    """Runs each Session as `claude` in a tmux session, which closes when `claude` exits.

    By default it uses the user's default tmux server, so a plain `tmux attach` works.
    `socket_name` (tmux's `-L`) and `config_file` (`-f`) point it elsewhere. `claude_args` is
    a string of extra `claude` arguments, split as a shell would split it but run by none.
    """

    def __init__(
        self,
        *,
        claude_args: str = "",
        claude_command: str = "claude",
        socket_name: str | None = None,
        config_file: str | None = None,
    ) -> None:
        self._claude_command = claude_command
        self._claude_args = shlex.split(claude_args)
        self._socket = [] if socket_name is None else ["-L", socket_name]
        self._config = [] if config_file is None else ["-f", config_file]

    def launch(self, task_id: int, working_dir: str, prompt: str) -> None:
        # tmux and exec report none of these, or not plainly, so they are checked here.
        if not os.path.isdir(working_dir):
            raise SessionHostError(f"The working directory {working_dir} does not exist.")
        if not os.access(working_dir, os.X_OK):
            raise SessionHostError(f"The working directory {working_dir} cannot be entered.")
        claude = shutil.which(self._claude_command)
        if claude is None:
            raise SessionHostError(
                f"{self._claude_command} is not installed or not on cdeck's PATH."
            )
        argv = [os.path.abspath(claude), prompt, *self._claude_args]
        _check_arguments(argv)

        spec = _write_spec({"cwd": working_dir, "argv": argv})
        name = _session_name(task_id)
        try:
            result = self._tmux(
                *("new-session", "-d", "-s", name, "--"),
                *(sys.executable, "-I", "-c", LAUNCHER, spec),
                # In the same command, so they apply however soon `claude` exits. The user's
                # config must neither keep the closed Session nor destroy a detached one.
                *(";", "set-option", "-w", "-t", f"={name}:", "remain-on-exit", "off"),
                *(";", "set-option", "-t", f"={name}:", "destroy-unattached", "off"),
                cwd=working_dir,
            )
            if result.returncode != 0:
                raise _tmux_failure(result)
        except SessionHostError:
            _remove(spec)
            raise

    def live_sessions(self) -> list[LiveSession]:
        # The name comes last, as it may hold spaces. A space is the delimiter because tmux
        # prints a tab as `_` in a non-UTF-8 locale.
        result = self._tmux(
            "list-panes", "-a", "-F", "#{pane_dead} #{session_created} #{session_name}"
        )
        if result.returncode != 0:
            if _no_server(result.stderr):
                return []
            raise _tmux_failure(result)
        live: dict[int, LiveSession] = {}
        for line in result.stdout.splitlines():
            dead, created, name = line.split(" ", 2)
            match = SESSION_NAME.fullmatch(name)
            if match and dead == "0":  # the user's config may keep panes whose program exited
                task_id = int(match[1])
                live[task_id] = LiveSession(task_id, datetime.fromtimestamp(int(created), UTC))
        return list(live.values())

    def stop(self, task_id: int) -> None:
        # `=`: without it tmux would also take a session whose name only begins like this.
        result = self._tmux("kill-session", "-t", f"={_session_name(task_id)}")
        if result.returncode != 0 and not _no_such_session(result.stderr):
            raise _tmux_failure(result)

    def attach_command(self, task_id: int) -> str:
        # `=` makes tmux match the name exactly; unquoted, zsh would expand it.
        socket = "".join(f"{shlex.quote(word)} " for word in self._socket)
        return f"tmux {socket}attach -t '={_session_name(task_id)}'"

    def _tmux(self, *args: str, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
        command = ["tmux", *self._socket, *self._config, *args]
        # With TMUX set, as when cdeck runs inside tmux, tmux would use that server.
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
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


def _no_server(stderr: str) -> bool:
    """Whether tmux failed only because there is no server, or one without sessions."""
    message = stderr.strip()
    if message == "no current target":  # a server kept up without sessions (`exit-empty off`)
        return True
    return message.startswith("no server running on ") or (
        message.startswith("error connecting to ")
        and message.endswith("(No such file or directory)")
    )


def _no_such_session(stderr: str) -> bool:
    """Whether tmux failed only because the session it was to act on is gone."""
    return stderr.startswith("can't find session: ") or _no_server(stderr)


def _tmux_failure(result: subprocess.CompletedProcess[str]) -> SessionHostError:
    why = " ".join(result.stderr.split()) or f"it exited with status {result.returncode}"
    return SessionHostError(f"tmux failed: {why}")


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


def _remove(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)
