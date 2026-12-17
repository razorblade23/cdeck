"""Ending the processes a test started. A supervisor is made to outlive cdeck (ADR-0015), and its
Agent runs in a process group of its own, so nothing else ends either when a test does.
"""

import contextlib
import os
import signal
import time
from pathlib import Path

from cdeck.workflows import records

TIMEOUT = 10.0


def _parent_if_running(pid: int) -> int | None:
    try:
        # Bytes, as a process's name need not be text that can be decoded.
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return None
    state, parent = stat.rsplit(b")", 1)[1].split()[:2]
    return None if state == b"Z" else int(parent)


def processes_of_this_one() -> dict[int, str]:
    """What the system says of each child of this process, exited ones included, by id."""
    children = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            text = stat.read_text(errors="replace")
        except OSError:
            continue  # gone meanwhile
        if int(text.rsplit(")", 1)[1].split()[1]) == os.getpid():
            children[int(stat.parent.name)] = text
    return children


def _belongs(pid: int, directory: str) -> bool:
    """Whether the process works in the directory or was told of something in it."""
    try:
        if f"{os.readlink(f'/proc/{pid}/cwd')}/".startswith(directory):
            return True
        return directory.encode() in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False  # gone, a zombie, or another user's


def _left_running(directory: str | None, supervisors: set[int]) -> list[int]:
    """The processes still running that are a supervisor's Agent, or belong to the directory."""
    pids = [int(path.name) for path in Path("/proc").glob("[0-9]*")]
    return [
        pid
        for pid in pids
        if pid != os.getpid()
        and pid not in supervisors
        and (parent := _parent_if_running(pid)) is not None
        and (parent in supervisors or (directory is not None and _belongs(pid, directory)))
    ]


def _kill(pid: int) -> None:
    """Kill the process, and its group if it leads one, as an Agent does."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGKILL)


def end_processes(tmp_path: Path | None) -> None:
    """End every supervisor this process started and has not reaped, with all they started, and
    whatever else is still running of the test whose directory this is, if it has one, such as the
    Agent of a supervisor that was killed. Reaps the supervisors.

    Rather than wait out the stages in which a supervisor ends an Agent, it kills the Agent, and
    leaves the supervisor to see that and end by itself.
    """
    directory = None if tmp_path is None else f"{tmp_path.resolve()}/"
    running = [process for process in records._children if process.poll() is None]
    attempts = [Path(process.args[-2]) for process in running]
    for process in running:
        # So that one yet to start its Agent ends it as soon as it has.
        with contextlib.suppress(OSError):
            (Path(process.args[-2]) / "cancel").touch()
    deadline = time.monotonic() + TIMEOUT
    while True:
        running = [process for process in running if process.poll() is None]
        left = _left_running(directory, {process.pid for process in running})
        if not running and not left:
            break
        if time.monotonic() >= deadline:
            for process in running:
                process.kill()
                process.wait()
            records.reap_children()
            raise AssertionError(f"Processes of the test did not end: {running} {left}")
        for pid in left:
            _kill(pid)
        time.sleep(0.02)
    records.reap_children()
    # One killed above never got to remove its step's temporary directory.
    for attempt in attempts:
        records.remove_left_temporary_directory(attempt)
