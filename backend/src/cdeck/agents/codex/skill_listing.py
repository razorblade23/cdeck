"""The Codex adapter's skill listing: a one-shot `codex app-server` that lists the skills Codex
offers in a directory.

It speaks the app-server's JSON-RPC over standard input and output, one JSON message a line and
without a `jsonrpc` field: `initialize`, the `initialized` notification, then `skills/list`. No
thread is started and no prompt sent, so no model is asked. The program is ended once it has
answered.
"""

import contextlib
import json
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from threading import Event

from cdeck.agents.skill_lister import Skill
from cdeck.data_dir import data_directory
from cdeck.session_errors import SessionHostError
from cdeck.working_dirs import check_working_dir

TIMEOUT_SECONDS = 20.0
MAX_ERROR_CHARACTERS = 500  # of what a failed listing printed, for the user
STOP_SECONDS = 1.0  # for the program told to end to do so, before it is killed
CHECK_SECONDS = 0.05  # how often a listing looks whether it is to stop
ARGUMENTS = ("app-server", "--listen", "stdio://")
INITIALIZE_ID = 1
LIST_ID = 2
_ENDED = object()  # what the reader of the output puts last


class CodexSkillLister:
    """Lists skills by a `codex app-server` of its own, ended after `timeout_seconds`. The global
    ones are listed in `global_listing_dir`, which is made if need be; by default one in the
    user's data directory.
    """

    def __init__(
        self,
        *,
        codex_command: str = "codex",
        global_listing_dir: str | os.PathLike[str] | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
    ) -> None:
        self._codex_command = codex_command
        # Nothing is ever put in it, so that no Project's skills are listed there.
        self._global_listing_dir = os.path.abspath(
            global_listing_dir or os.path.join(data_directory(), "global-skills")
        )
        self._timeout_seconds = timeout_seconds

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
            check_working_dir(working_dir)
        codex = shutil.which(self._codex_command)
        if codex is None:
            raise SessionHostError(
                f"{self._codex_command} is not installed or not on cdeck's PATH."
            )
        return list_skills(
            os.path.abspath(codex),
            working_dir,
            timeout_seconds=self._timeout_seconds,
            stop=stop or Event(),
        )


def list_skills(codex: str, directory: str, *, timeout_seconds: float, stop: Event) -> list[Skill]:
    """The enabled skills that the `codex` at this path lists when run in the directory, in its
    order and each name once.

    Raises SessionHostError if it can't be run or lists nothing that can be read, or if `stop` is
    set or the time is up meanwhile, which ends the program.
    """
    if stop.is_set():
        raise SessionHostError("The listing of Codex's skills was told to stop.")
    try:
        process = subprocess.Popen(
            [codex, *ARGUMENTS],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=directory,
            text=True,
            encoding="utf-8",
            errors="replace",
            # A Ctrl+C meant for cdeck is not to fail the call, and the program gets a process
            # group of its own, by which all it starts can be ended.
            start_new_session=True,
        )
    except OSError as error:
        raise SessionHostError(f"Could not run Codex: {error}") from error
    assert process.stdin is not None and process.stdout is not None
    assert process.stderr is not None
    lines: queue.Queue[object] = queue.Queue()
    printed: deque[str] = deque(maxlen=20)  # the last lines of its standard error
    _start(_read_lines, process.stdout, lines)
    _start(_read_errors, process.stderr, printed)
    deadline = time.monotonic() + timeout_seconds
    try:
        _send(process, {"id": INITIALIZE_ID, "method": "initialize", "params": _CLIENT})
        initialized = _answer(
            process, lines, INITIALIZE_ID, deadline, timeout_seconds, stop, printed
        )
        if "error" in initialized:
            raise _refusal(initialized)
        _send(process, {"method": "initialized"})
        _send(process, {"id": LIST_ID, "method": "skills/list", "params": {"cwds": [directory]}})
        answer = _answer(process, lines, LIST_ID, deadline, timeout_seconds, stop, printed)
        if "error" in answer:
            raise _refusal(answer)
        try:
            return _skills(answer["result"]["data"])
        except (KeyError, TypeError, AttributeError) as error:
            raise SessionHostError(
                "Codex listed its skills in a form cdeck does not understand."
            ) from error
    finally:
        _end(process)


_CLIENT = {"clientInfo": {"name": "cdeck", "version": "0"}}


def _start(target, stream, sink) -> None:
    threading.Thread(target=target, args=(stream, sink), daemon=True).start()


def _read_lines(stream, lines: "queue.Queue[object]") -> None:
    with contextlib.suppress(OSError, ValueError):
        for line in stream:  # split at newlines alone: JSON may hold other line ends
            lines.put(line)
    lines.put(_ENDED)


def _read_errors(stream, printed: "deque[str]") -> None:
    with contextlib.suppress(OSError, ValueError):
        for line in stream:
            printed.append(line.strip())


def _send(process: subprocess.Popen[str], message: dict) -> None:
    assert process.stdin is not None
    try:
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
    except (OSError, ValueError):
        pass  # it has ended: reading finds that out, and what it printed


def _answer(
    process: subprocess.Popen[str],
    lines: "queue.Queue[object]",
    request_id: int,
    deadline: float,
    timeout_seconds: float,
    stop: Event,
    printed: "deque[str]",
) -> dict:
    """The response to the request, skipping what is not one: the notifications it sends on its
    own and what is not JSON.
    """
    while True:
        if stop.is_set():
            raise SessionHostError("The listing of Codex's skills was told to stop.")
        if time.monotonic() >= deadline:
            raise SessionHostError(f"Codex did not answer within {timeout_seconds} s.")
        try:
            line = lines.get(timeout=CHECK_SECONDS)
        except queue.Empty:
            continue
        if line is _ENDED:
            raise _ended(process, printed)
        try:
            message = json.loads(str(line))
        except ValueError:
            continue
        answers = isinstance(message, dict) and message.get("id") == request_id
        if answers and ("result" in message or "error" in message):
            return message


def _skills(data: list[dict]) -> list[Skill]:
    if not isinstance(data, list):
        raise TypeError("The listing is not a list.")
    skills: dict[str, Skill] = {}
    for entry in data:
        for found in entry["skills"]:
            if found.get("enabled") is False:
                continue
            name = found["name"]
            if not isinstance(name, str) or not name:
                raise TypeError("A skill has no name.")
            name = _text(name)
            description = found.get("description")
            description = _text(description) if isinstance(description, str) else ""
            skills.setdefault(name, Skill(name, description))
    return list(skills.values())


def _refusal(message: dict) -> SessionHostError:
    error = message["error"]
    why = error.get("message") if isinstance(error, dict) else error
    why = _text(" ".join(str(why or "it gave no reason").split()))[:MAX_ERROR_CHARACTERS]
    return SessionHostError(f"Codex could not list its skills: {why}")


def _ended(process: subprocess.Popen[str], printed: "deque[str]") -> SessionHostError:
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(STOP_SECONDS)
    # Give the reader of its standard error a moment to take the last of it.
    time.sleep(CHECK_SECONDS)
    why = " ".join(" ".join(printed).split())[:MAX_ERROR_CHARACTERS]
    how = "did not list its skills"
    if process.returncode:
        how = f"exited with status {process.returncode}"
    return SessionHostError(f"Codex {how}: {_text(why) or 'it printed nothing'}")


def _end(process: subprocess.Popen[str]) -> None:
    """End the program and all it started, and close the pipes."""
    if process.poll() is None:
        _signal_group(process, signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(STOP_SECONDS)
    _signal_group(process, signal.SIGKILL)
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            with contextlib.suppress(OSError, ValueError):
                stream.close()
    process.wait()


def _signal_group(process: subprocess.Popen[str], number: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, number)


def _text(text: str) -> str:
    """The text with whatever no encoding takes, a lone surrogate, replaced."""
    return text.encode("utf-8", "replace").decode("utf-8")
