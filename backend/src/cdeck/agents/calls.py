"""What the Agents' condensing calls and skill listings share, apart from any one Agent: running a
program of its own, and the limits and shape of a Handoff note.
"""

import contextlib
import os
import signal
import subprocess
import time
from threading import Event

from cdeck.exchange_files import Exchange
from cdeck.session_errors import CondensingUnfinished, SessionHostError

STOP_SECONDS = 1.0  # for a call told to stop to end, before it is killed
CHECK_SECONDS = 0.05  # how often a call looks whether it is to stop
TIMEOUT_SECONDS = 60.0
# The exit statuses of a condensing call that something else ended, as when the system tells cdeck
# and all it started to stop: ended by one of these signals, or exited as a shell reports that.
_TERMINATIONS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
INTERRUPTED_STATUSES = frozenset(status for n in _TERMINATIONS for status in (-n, 128 + n))
# The most of an exchange that is condensed: the start of the prompt and the end of the reply.
MATERIAL_CHARACTERS = 8000
NOTE_LINES = 2
NOTE_LINE_CHARACTERS = 200
# Part of what each Agent is told: without it, a note says that what came before the exchange, which
# the Agent isn't shown, never happened.
ONLY_WHAT_IT_SHOWS = (
    "The exchange is only the end of a longer conversation, which you do not see. Write only what "
    "the exchange itself states. Do not guess what came before it, and do not say that anything "
    "was not asked, answered, done or tested unless the exchange says so. If it names no next "
    "step, the second line says only that none is named."
)
MAX_ERROR_CHARACTERS = 500  # of what a failed condensing call printed, for the log


def run_call(
    command: list[str],
    material: str,
    directory: str,
    timeout_seconds: float,
    stop: Event,
    *,
    agent: str,
    stop_signal: signal.Signals = signal.SIGTERM,
) -> subprocess.CompletedProcess[str]:
    """Run the command, a call to an Agent's program apart from the Sessions, in the directory,
    giving it the material, and wait for it to end. Whatever it started is ended with it if it
    takes too long or `stop` is set, first by `stop_signal`. `agent` is the Agent's name.

    Raises SessionHostError in those two cases, and OSError if it can't be run.
    """
    unfinished = CondensingUnfinished(f"The call to {agent} was told to stop.")
    if stop.is_set():
        raise unfinished
    process = subprocess.Popen(
        command,
        # On standard input, as other users can read the arguments of a program.
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=directory,
        text=True,
        encoding="utf-8",
        errors="replace",
        # A Ctrl+C meant for cdeck is not to fail the call. It also gives the call a process
        # group of its own, by which all it starts can be ended.
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout_seconds
    given: str | None = material  # `communicate` takes it only the first time
    try:
        while True:
            try:
                out, err = process.communicate(given, timeout=CHECK_SECONDS)
                return subprocess.CompletedProcess(command, process.returncode, out, err)
            except subprocess.TimeoutExpired:
                given = None
            if stop.is_set():
                _signal_group(process, stop_signal)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(STOP_SECONDS)
                raise unfinished
            if time.monotonic() >= deadline:
                raise SessionHostError(f"{agent} did not answer within {timeout_seconds} s.")
    finally:
        if process.returncode is None or stop.is_set():
            _signal_group(process, signal.SIGKILL)
        for stream in (process.stdin, process.stdout, process.stderr):
            assert stream is not None
            with contextlib.suppress(OSError):  # input it never read cannot be flushed
                stream.close()
        process.wait()


def _signal_group(process: subprocess.Popen[str], number: signal.Signals) -> None:
    """Send the signal to the process group that the process leads, if any of it is left."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, number)


def material(exchange: Exchange) -> str:
    """What an Agent is given of the exchange to condense."""
    prompt = exchange.prompt[:MATERIAL_CHARACTERS]
    reply = exchange.reply[-MATERIAL_CHARACTERS:]
    return f"<prompt>\n{prompt}\n</prompt>\n<reply>\n{reply}\n</reply>\n"


def short_note(answer: str) -> str:
    """The answer held to two short lines: its first two that say anything, each cut if long;
    empty if none does.
    """
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    return "\n".join(line[:NOTE_LINE_CHARACTERS].rstrip() for line in lines[:NOTE_LINES])
