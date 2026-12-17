"""What every test's teardown does with the processes the test started (`process_cleanup`)."""

import os
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from process_cleanup import end_processes
from test_step_supervisor import ADAPTER, alive

from cdeck.workflows import records

pytestmark = pytest.mark.heavy

# An Agent only SIGKILL ends, with a process of its own, both of which say who they are.
STUBBORN = """
import os, signal, subprocess, time
signal.signal(signal.SIGINT, signal.SIG_IGN)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen(["sleep", "60"])
with open("pids.tmp", "w") as file:
    file.write(f"{os.getpid()} {child.pid}")
os.rename("pids.tmp", "pids")
time.sleep(60)
"""


def stubborn_attempt(directory: Path) -> int:
    """Start a supervisor whose Agent would take minutes to end, and return its process id."""
    request = {
        "limits": {"minutes": 5},
        "argv": [sys.executable, "-c", STUBBORN],
        "gentle_seconds": 60,
        "term_seconds": 60,
    }
    records.write_request(directory, request)
    return records.start_supervisor(directory, str(ADAPTER))


def agent_pids(directory: Path) -> list[int]:
    deadline = time.monotonic() + 10
    while not (directory / "pids").exists():
        assert time.monotonic() < deadline, "the Agent did not start"
        time.sleep(0.02)
    return [int(pid) for pid in (directory / "pids").read_text().split()]


def test_a_supervisor_and_all_its_agent_started_are_ended_and_reaped_without_waiting(
    tmp_path: Path, child_processes: Callable[[], list[str]]
) -> None:
    directory = tmp_path / "attempt"
    stubborn_attempt(directory)
    pids = agent_pids(directory)

    started = time.monotonic()
    end_processes(tmp_path)

    assert time.monotonic() - started < 5
    assert child_processes() == []
    assert not any(alive(pid) for pid in pids)


def test_a_supervisor_that_has_not_started_its_agent_yet_is_ended_too(
    tmp_path: Path, child_processes: Callable[[], list[str]]
) -> None:
    stubborn_attempt(tmp_path / "attempt")

    end_processes(tmp_path)

    assert child_processes() == []


def test_a_supervisor_and_its_agent_are_ended_for_a_test_with_no_directory_of_its_own(
    tmp_path: Path, child_processes: Callable[[], list[str]]
) -> None:
    directory = tmp_path / "attempt"
    stubborn_attempt(directory)
    pids = agent_pids(directory)

    end_processes(None)

    assert child_processes() == []
    assert not alive(pids[0])


def test_an_agent_whose_supervisor_was_killed_is_ended(
    tmp_path: Path, child_processes: Callable[[], list[str]]
) -> None:
    directory = tmp_path / "attempt"
    supervisor = stubborn_attempt(directory)
    pids = agent_pids(directory)
    os.kill(supervisor, signal.SIGKILL)

    end_processes(tmp_path)

    assert child_processes() == []
    assert not any(alive(pid) for pid in pids)
