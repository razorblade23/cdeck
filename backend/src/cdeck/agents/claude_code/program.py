"""Finding the `claude` to run, and running one apart from the Sessions."""

import contextlib
import os
import shutil
import signal
import subprocess
import time
from threading import Event

from cdeck.session_errors import CondensingUnfinished, SessionHostError

STOP_SECONDS = 1.0  # for a call told to stop to end, before it is killed
CHECK_SECONDS = 0.05  # how often a call looks whether it is to stop


def find_claude(command: str) -> str:
    """The absolute path of `claude`, run as this command.

    Raises SessionHostError if there is none to run.
    """
    claude = shutil.which(command)
    if claude is None:
        raise SessionHostError(f"{command} is not installed or not on cdeck's PATH.")
    return os.path.abspath(claude)


def run_claude(
    command: list[str],
    material: str,
    directory: str,
    timeout_seconds: float,
    stop: Event,
    *,
    agent: str = "Claude Code",
    stop_signal: signal.Signals = signal.SIGTERM,
) -> subprocess.CompletedProcess[str]:
    """Run the command, a call to `claude` apart from the Sessions, in the directory, giving it
    the material, and wait for it to end. Whatever it started is ended with it if it takes too
    long or `stop` is set, first by `stop_signal`. Another Agent's call is run the same way, with
    `agent` its name.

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
