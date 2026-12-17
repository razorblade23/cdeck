"""The pytest plugin that keeps heavy tests apart from fast ones (docs/testing.md).

A test is heavy if it starts a process or binds a socket. It has the `heavy` marker, or uses one
of the `HEAVY_FIXTURES`. One that does either without being heavy fails.

Which tests run:

- `pytest`, or with directories only: the fast tests, on `FAST_WORKERS` processes.
- `pytest --full`: all of them, on `FULL_WORKERS` processes.
- `pytest` with files or test IDs: all that were named, in one process.
- `-m` and `-n` mean what they always do, and win over the above.

A run that may hold heavy tests first takes the one lock all checkouts of the repository on this
machine share, so that no two such runs overlap.
"""

import contextlib
import fcntl
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import IO, Any

import pytest

FAST_WORKERS = 4
FULL_WORKERS = 6

# Those that put a stand-in program in place which the tests using them run, or a real server. A
# test module may name more of its own in a `HEAVY_FIXTURES`.
HEAVY_FIXTURES = frozenset({"tmux", "session", "claude", "codex", "ollama"})

LOCK_NAME = "cdeck-heavy-tests.lock"
# Names another lock file, for the tests of the lock itself.
LOCK_VARIABLE = "CDECK_HEAVY_TESTS_LOCK"
LOCK_WAIT_SECONDS = 30 * 60.0

_HEAVY_EVENTS = {
    "subprocess.Popen": "started a process",
    "os.posix_spawn": "started a process",
    "os.fork": "started a process",
    "os.forkpty": "started a process",
    "socket.bind": "bound a socket",
}

_FAST_ONLY = "cdeck_fast_only"

_lock = pytest.StashKey[IO[str]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("cdeck")
    group.addoption("--full", action="store_true", help="run the heavy tests too")
    group.addoption(
        "--lock-wait",
        type=float,
        default=LOCK_WAIT_SECONDS,
        metavar="SECONDS",
        help="how long to wait for another run of heavy tests (default: %(default)s)",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "heavy: the test starts a process or binds a socket (docs/testing.md)"
    )


def _is_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


def _names_tests(config: pytest.Config) -> bool:
    """Whether the command line names files or tests, rather than nothing or directories."""
    if config.args_source is not pytest.Config.ArgsSource.ARGS:
        return False
    base = config.invocation_params.dir
    return not all((base / argument.split("::")[0]).is_dir() for argument in config.args)


def _fast_only(config: pytest.Config) -> bool:
    if _is_worker(config):
        return config.workerinput[_FAST_ONLY]
    return not (config.option.full or config.option.markexpr or _names_tests(config))


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> None:
    """Choose the number of worker processes, before pytest-xdist reads it."""
    # A worker process comes through here as well. One that chose a number would start workers of
    # its own, each of which would do the same, until the machine is out of memory.
    if _is_worker(config):
        return
    option = config.option
    if option.numprocesses is not None or option.usepdb or option.collectonly:
        return
    if option.full:
        option.numprocesses = FULL_WORKERS
    elif _fast_only(config):
        option.numprocesses = FAST_WORKERS


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: Any) -> None:
    """Tell a worker process what was decided here, as it is given other arguments."""
    node.workerinput[_FAST_ONLY] = _fast_only(node.config)


# --- Which tests run ---


def _is_heavy(item: pytest.Item) -> bool:
    return item.get_closest_marker("heavy") is not None


@pytest.hookimpl(tryfirst=True)  # before `-m` is applied
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        of_module = getattr(getattr(item, "module", None), "HEAVY_FIXTURES", frozenset())
        heavy_fixtures = HEAVY_FIXTURES | of_module
        if not heavy_fixtures.isdisjoint(getattr(item, "fixturenames", ())):
            item.add_marker("heavy")
    if not _fast_only(config):
        return
    heavy = [item for item in items if _is_heavy(item)]
    config.hook.pytest_deselected(items=heavy)
    items[:] = [item for item in items if not _is_heavy(item)]


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if _fast_only(terminalreporter.config):
        terminalreporter.write_line("Only the fast tests were run. `pytest --full` runs all.")


# --- An unmarked test that is heavy fails ---

_watched: list[str] | None = None  # what the fast test now running did that only a heavy one may


def _audit(event: str, arguments: tuple) -> None:
    if _watched is not None and event in _HEAVY_EVENTS:
        _watched.append(f"{_HEAVY_EVENTS[event]}: {str(arguments)[:200]}")


sys.addaudithook(_audit)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    yield
    if _watched:
        pytest.fail(
            f"This test is not marked as heavy, but it {_watched[0]}\n"
            "Mark it with @pytest.mark.heavy (docs/testing.md).",
            pytrace=False,
        )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    global _watched
    _watched = None if _is_heavy(item) else []
    try:
        return (yield)
    finally:
        _watched = None


# --- The lock ---


def _lock_path(config: pytest.Config) -> Path | None:
    """In the git directory all worktrees share, which a sandboxed Agent step can write to."""
    if named := os.environ.get(LOCK_VARIABLE):
        return Path(named)
    command = ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]
    try:
        done = subprocess.run(
            command, cwd=config.rootpath, capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(done.stdout.strip()) / LOCK_NAME


def _say(config: pytest.Config, text: str) -> None:
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(text, flush=True)


def _take_lock(config: pytest.Config) -> None:
    """Hold the lock until the process ends, however it ends: the system lets go of it then, so
    none is ever left behind. The file itself stays.
    """
    if _lock in config.stash:
        return
    path = _lock_path(config)
    try:
        if path is None:
            raise OSError("not in a git repository")
        file = path.open("a+")
    except OSError as error:
        _say(config, f"Heavy tests run without the lock, which can't be made: {error}")
        return
    deadline = time.monotonic() + config.option.lock_wait
    waiting = False
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            pass
        except OSError as error:
            _say(config, f"Heavy tests run without the lock, which can't be taken: {error}")
            file.close()
            return
        if not waiting:
            waiting = True
            _say(config, f"Waiting for another run of heavy tests: {_holder(file)}")
        if time.monotonic() >= deadline:
            pytest.exit(
                f"Gave up after {config.option.lock_wait:g} s waiting for another run of heavy "
                f"tests: {_holder(file)}. No test was run.",
                returncode=pytest.ExitCode.USAGE_ERROR,
            )
        time.sleep(0.2)
    with contextlib.suppress(OSError):  # only tells others who holds it
        file.truncate(0)
        file.write(f"process {os.getpid()} in {config.rootpath} since {datetime.now():%H:%M:%S}")
        file.flush()
    config.stash[_lock] = file


def _holder(file: IO[str]) -> str:
    file.seek(0)
    return file.read().strip() or "unknown"


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """With worker processes, take the lock before they are started: only they collect the tests,
    so whether any is heavy isn't known here, and a run that waits should take up no memory.
    """
    config = session.config
    if _is_worker(config) or config.option.collectonly or not config.option.numprocesses:
        return
    if not _fast_only(config):
        _take_lock(config)


def pytest_collection_finish(session: pytest.Session) -> None:
    """In a single process, take it if a heavy test was selected."""
    config = session.config
    if _is_worker(config) or config.option.collectonly or config.option.numprocesses:
        return
    if any(_is_heavy(item) for item in session.items):
        _take_lock(config)
