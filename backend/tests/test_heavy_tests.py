"""Which tests a run takes, that an unmarked heavy test fails, and that runs of heavy tests take
turns (heavy_tests.py), and what a run reports at its end (`addopts` in pyproject.toml). Each runs
a pytest of its own on a small suite, with a lock of its own.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import heavy_tests
import pytest
from test_sync_timer import wait_until

SUITE = """
import os, subprocess, time
import pytest

def test_fast(): pass

@pytest.mark.heavy
def test_heavy():
    subprocess.run(["true"], check=True)
    open("begun", "a").write("x")
    while os.path.exists("hold"):
        time.sleep(0.02)
"""


class Suite:
    def __init__(self, directory: Path, lock: Path) -> None:
        directory.mkdir()
        self.directory = directory
        self.lock = lock
        self._started: list[subprocess.Popen[str]] = []
        (directory / "pytest.ini").write_text("[pytest]\n")
        (directory / "conftest.py").write_text('pytest_plugins = ["heavy_tests"]\n')
        (directory / "test_it.py").write_text(SUITE)

    def start(self, *arguments: str) -> subprocess.Popen[str]:
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        environment["PYTHONPATH"] = str(Path(__file__).parent)
        environment[heavy_tests.LOCK_VARIABLE] = str(self.lock)
        process = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-v", *arguments],
            cwd=self.directory,
            env=environment,
            stdout=(self.directory / "output").open("w"),
            stderr=subprocess.STDOUT,
            text=True,
        )
        self._started.append(process)
        return process

    def output(self) -> str:
        return (self.directory / "output").read_text()

    def run(self, *arguments: str) -> tuple[int, str]:
        code = self.start(*arguments).wait(timeout=60)
        return code, self.output()

    def hold(self) -> subprocess.Popen[str]:
        """Start a run whose heavy test goes on until `hold` is removed."""
        (self.directory / "hold").touch()
        process = self.start("test_it.py")
        wait_until((self.directory / "begun").exists, seconds=30)
        return process

    def end(self) -> None:
        for process in self._started:
            process.kill()
            process.wait()


@pytest.fixture
def suites(tmp_path: Path) -> Iterator[list[Suite]]:
    """Two suites, as in two worktrees, that share a lock."""
    made = [Suite(tmp_path / name, tmp_path / "lock") for name in ("one", "two")]
    yield made
    for suite in made:
        suite.end()


@pytest.mark.heavy
@pytest.mark.parametrize(
    ("arguments", "heavy"),
    [
        ([], False),
        (["."], False),
        (["--full"], True),
        (["test_it.py"], True),
        (["test_it.py::test_heavy"], True),
        (["-m", "heavy"], True),
    ],
)
def test_heavy_tests_run_only_when_asked_for_or_named(
    suites: list[Suite], arguments: list[str], heavy: bool
) -> None:
    code, output = suites[0].run(*arguments)

    assert code == 0, output
    assert (suites[0].directory / "begun").exists() == heavy
    assert ("Only the fast tests were run" in output) == (not heavy)


@pytest.mark.heavy
@pytest.mark.parametrize(
    "does", ["subprocess.run(['true'])", "socket.socket().bind(('127.0.0.1', 0))"]
)
@pytest.mark.parametrize("workers", ["0", "2"])
def test_a_test_that_is_heavy_without_being_marked_fails(
    suites: list[Suite], does: str, workers: str
) -> None:
    (suites[0].directory / "test_it.py").write_text(
        f"import socket, subprocess\n\ndef test_unmarked():\n    {does}\n"
    )

    code, output = suites[0].run("-n", workers)

    assert code == 1
    assert "This test is not marked as heavy" in output


@pytest.mark.heavy
@pytest.mark.parametrize("arguments", [[], ["--full"], ["test_it.py"]])
def test_every_run_says_why_a_test_was_skipped_and_still_names_what_failed(
    suites: list[Suite], arguments: list[str]
) -> None:
    directory = suites[0].directory
    (directory / "pytest.ini").unlink()
    shutil.copy(Path(__file__).parents[1] / "pyproject.toml", directory)
    (directory / "test_it.py").write_text(
        "import pytest\n\n"
        "def test_skipped():\n    pytest.skip('the reason it was skipped')\n\n"
        "def test_failed():\n    assert False\n\n"
        "@pytest.fixture\n"
        "def broken():\n    raise RuntimeError\n\n"
        "def test_errored(broken):\n    pass\n"
    )

    code, output = suites[0].run(*arguments)

    assert code == 1, output
    summary = output.partition("short test summary info")[2]
    assert re.search(r"SKIPPED \[1\] test_it\.py:\d+: the reason it was skipped", summary), output
    assert "FAILED test_it.py::test_failed" in summary
    assert "ERROR test_it.py::test_errored" in summary


@pytest.mark.heavy
def test_a_second_run_of_heavy_tests_waits_for_the_first_and_says_for_what(
    suites: list[Suite],
) -> None:
    first = suites[0].hold()
    second = suites[1].start("--full")
    wait_until(lambda: "Waiting for another run of heavy tests" in suites[1].output(), seconds=30)
    time.sleep(0.5)  # in which it would begin if it didn't wait

    assert f"process {first.pid} in {suites[0].directory}" in suites[1].output()
    assert not (suites[1].directory / "begun").exists()

    (suites[0].directory / "hold").unlink()
    assert (first.wait(timeout=30), second.wait(timeout=60)) == (0, 0)


@pytest.mark.heavy
def test_a_run_that_is_killed_lets_the_next_go_on(suites: list[Suite]) -> None:
    first = suites[0].hold()
    second = suites[1].start("test_it.py")
    wait_until(lambda: "Waiting for another run of heavy tests" in suites[1].output(), seconds=30)

    first.send_signal(signal.SIGKILL)

    assert second.wait(timeout=30) == 0


@pytest.mark.heavy
def test_fast_tests_do_not_wait(suites: list[Suite]) -> None:
    suites[0].hold()

    assert suites[1].run()[0] == 0
    assert suites[1].run("test_it.py::test_fast")[0] == 0


@pytest.mark.heavy
def test_a_run_gives_up_waiting_in_the_end(suites: list[Suite]) -> None:
    suites[0].hold()

    code, output = suites[1].run("test_it.py", "--lock-wait", "0.5")

    assert code == pytest.ExitCode.USAGE_ERROR
    assert "Gave up after 0.5 s" in output
    assert not (suites[1].directory / "begun").exists()


@pytest.mark.heavy
def test_a_run_goes_on_where_the_lock_cannot_be_made(suites: list[Suite], tmp_path: Path) -> None:
    suites[0].lock = tmp_path / "missing" / "lock"

    code, output = suites[0].run("test_it.py")

    assert code == 0, output
    assert "without the lock" in output


@pytest.mark.heavy
def test_every_worktree_of_a_repository_has_the_same_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(heavy_tests.LOCK_VARIABLE, raising=False)
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (
        ["init", "-q", str(main)],
        ["-C", str(main), *identity, "commit", "-q", "--allow-empty", "-m", "first"],
        ["-C", str(main), "worktree", "add", "-q", str(worktree)],
    ):
        subprocess.run(["git", *command], check=True)

    paths = {heavy_tests._lock_path(SimpleNamespace(rootpath=p)) for p in (main, worktree)}

    assert paths == {main / ".git" / heavy_tests.LOCK_NAME}


def test_a_worker_process_never_chooses_to_start_workers() -> None:
    """It once did, and each of those did the same, until the machine was out of memory. Asked of
    the hook itself, as a run that got it wrong would do that again.
    """
    option = SimpleNamespace(numprocesses=None, usepdb=False, collectonly=False, full=True)

    heavy_tests.pytest_cmdline_main(SimpleNamespace(option=option, workerinput={}))
    assert option.numprocesses is None

    heavy_tests.pytest_cmdline_main(SimpleNamespace(option=option))
    assert option.numprocesses == heavy_tests.FULL_WORKERS
