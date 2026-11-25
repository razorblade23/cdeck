"""The real Session host against a real tmux.

Every test uses a tmux server of its own, on a private socket, that loads no config of the
user's. A stand-in script takes the place of `claude`, so Claude is never run.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_sync_timer import wait_until

from cdeck.config import Settings
from cdeck.session_host import SessionHostError, TmuxSessionHost

# Records how it was run, then stays until the test lets it exit.
STAND_IN = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path

here = Path(__file__).parent
record = {{"argv": sys.argv[1:], "cwd": os.getcwd()}}
(here / "record.tmp").write_text(json.dumps(record))
(here / "record.tmp").rename(here / "record.json")
while not (here / "exit").exists():
    time.sleep(0.01)
"""


@dataclass
class Tmux:
    """A private tmux server, and the stand-in `claude` its Sessions run."""

    socket: str
    claude: Path
    config: Path

    def host(self, **options: Any) -> TmuxSessionHost:
        return TmuxSessionHost(
            **{
                "socket_name": self.socket,
                "config_file": str(self.config),
                "claude_command": str(self.claude),
                **options,
            }
        )

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Use tmux as the user would, on the private server."""
        command = ["tmux", "-L", self.socket, "-f", str(self.config), *args]
        return subprocess.run(command, capture_output=True, text=True, timeout=10)

    def session_names(self) -> list[str]:
        return self.run("list-sessions", "-F", "#{session_name}").stdout.split()

    def record(self) -> dict[str, Any]:
        """How the stand-in was run."""
        path = self.claude.parent / "record.json"
        wait_until(path.exists)
        return json.loads(path.read_text())

    def let_claude_exit(self) -> None:
        (self.claude.parent / "exit").touch()


@pytest.fixture
def tmux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tmux]:
    # A short directory of its own for the socket: a socket path has a low length limit.
    sockets = tempfile.mkdtemp(prefix="cdeck-tmux-")
    # A launch the teardown cuts short leaves its file here rather than in the temp directory.
    launches = tmp_path / "launches"
    launches.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(launches))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", sockets)
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(STAND_IN)
    claude.chmod(0o755)
    config = tmp_path / "tmux.conf"
    config.write_text("")
    server = Tmux(f"cdeck-test-{uuid.uuid4().hex[:12]}", claude, config)
    try:
        yield server
    finally:
        server.let_claude_exit()
        server.run("kill-server")
        shutil.rmtree(sockets, ignore_errors=True)


def project_dir(tmp_path: Path, name: str = "project") -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def live_ids(host: TmuxSessionHost) -> list[int]:
    return sorted(s.task_id for s in host.live_sessions())


def test_there_are_no_sessions_before_any_tmux_server_runs(tmux: Tmux) -> None:
    assert live_ids(tmux.host()) == []


def test_claude_runs_in_the_working_directory_with_the_prompt_as_its_only_argument(
    tmux: Tmux, tmp_path: Path
) -> None:
    # Odd characters that tmux or a shell would act on if either were given the directory.
    directory = project_dir(tmp_path, "sp ace;#(touch pwned) #{pid} $(touch pwned);")

    tmux.host().launch(1, str(directory), "Task: hello")

    assert tmux.record() == {"argv": ["Task: hello"], "cwd": str(directory)}
    assert list(tmp_path.rglob("pwned")) == []


@pytest.mark.parametrize(
    "prompt",
    [
        "Task: a\n\n  indented\r\n\ttab \\\n# kept\n'single' \"double\" `id` $(touch pwned) "
        "${HOME} #{session_name} #(touch pwned) a; b && c | d > e é ✓ \x1b[31m",
        "Task: ends in a semicolon;",
        "Task: ends escaped\\;",
        ";",
        # Longer than tmux accepts in one command.
        "Task: long\n\n" + "line of a long Issue body é;\n" * 2500,
    ],
    ids=["special", "semicolon", "escaped-semicolon", "only-semicolon", "long"],
)
def test_the_prompt_reaches_claude_unchanged(tmux: Tmux, tmp_path: Path, prompt: str) -> None:
    tmux.host().launch(1, str(project_dir(tmp_path)), prompt)

    assert tmux.record()["argv"] == [prompt]
    assert list(tmp_path.rglob("pwned")) == []
    assert live_ids(tmux.host()) == [1]


def test_extra_claude_args_follow_the_prompt(tmux: Tmux, tmp_path: Path) -> None:
    args = "--model opus --append-system-prompt 'be; brief $(touch pwned);' ';'"

    tmux.host(claude_args=args).launch(1, str(project_dir(tmp_path)), "Task: t")

    assert tmux.record()["argv"] == [
        "Task: t",
        "--model",
        "opus",
        "--append-system-prompt",
        "be; brief $(touch pwned);",
        ";",
    ]


def test_the_extra_claude_args_come_from_a_setting_that_is_empty_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CDECK_CLAUDE_ARGS", raising=False)
    assert Settings(_env_file=None).claude_args == ""

    monkeypatch.setenv("CDECK_CLAUDE_ARGS", "--permission-mode plan")
    assert Settings(_env_file=None).claude_args == "--permission-mode plan"


def test_live_sessions_are_listed_with_their_start_times(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    # A second's slack: tmux gives whole seconds.
    before = datetime.now(UTC) - timedelta(seconds=1)

    host.launch(12, str(project_dir(tmp_path)), "Task: t")
    host.launch(3, str(tmp_path), "Task: u")

    sessions = host.live_sessions()
    assert sorted(s.task_id for s in sessions) == [3, 12]
    after = datetime.now(UTC) + timedelta(seconds=1)
    assert all(before <= s.started_at <= after for s in sessions)


def test_the_users_own_tmux_sessions_are_ignored(tmux: Tmux, tmp_path: Path) -> None:
    for name in ("mine", "task-", "task-x", "task-01", "task-2 notes", "my-task-3"):
        assert tmux.run("new-session", "-d", "-s", name, "sleep", "30").returncode == 0

    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")

    assert live_ids(host) == [1]


def test_a_session_is_found_again_by_a_new_host(tmux: Tmux, tmp_path: Path) -> None:
    tmux.host().launch(5, str(project_dir(tmp_path)), "Task: t")

    assert live_ids(tmux.host()) == [5]


@pytest.mark.parametrize(
    "config",
    ["", "set -g remain-on-exit on\nset -g destroy-unattached on\n"],
    ids=["default", "user-config-keeping-panes-and-destroying-detached-sessions"],
)
def test_the_tmux_session_closes_when_claude_exits(tmux: Tmux, tmp_path: Path, config: str) -> None:
    tmux.config.write_text(config)
    # Another session keeps the server up, as the user's own would.
    tmux.run("new-session", "-d", "-s", "mine", "sleep", "30")
    tmux.run("set-option", "-t", "=mine:", "destroy-unattached", "off")
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")
    tmux.record()
    assert live_ids(host) == [1]

    tmux.let_claude_exit()

    wait_until(lambda: live_ids(host) == [])
    assert "task-1" not in tmux.session_names()


def test_a_dead_pane_kept_by_tmux_is_not_a_live_session(tmux: Tmux) -> None:
    tmux.config.write_text("set -g remain-on-exit on\n")
    assert tmux.run("new-session", "-d", "-s", "task-4", "true", "x").returncode == 0
    wait_until(
        lambda: tmux.run("list-panes", "-t", "=task-4:", "-F", "#{pane_dead}").stdout == "1\n"
    )

    assert live_ids(tmux.host()) == []


def test_the_last_session_closing_leaves_nothing_to_list(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")
    tmux.record()

    tmux.let_claude_exit()

    wait_until(lambda: live_ids(host) == [])


def test_a_server_left_without_sessions_has_no_live_ones(tmux: Tmux) -> None:
    tmux.config.write_text("set -g exit-empty off\n")
    assert tmux.run("start-server").returncode == 0

    assert live_ids(tmux.host()) == []


def test_stopping_closes_only_that_tasks_session(tmux: Tmux, tmp_path: Path) -> None:
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")
    host.launch(2, str(tmp_path), "Task: u")

    host.stop(1)

    assert live_ids(host) == [2]
    assert sorted(tmux.session_names()) == ["mine", "task-2"]


@pytest.mark.parametrize("other", ["task-12", "task-1 notes"])
def test_stopping_an_ended_session_leaves_one_with_a_longer_name_alone(
    tmux: Tmux, other: str
) -> None:
    # tmux would take `task-1` to mean a session whose name merely begins with it.
    assert tmux.run("new-session", "-d", "-s", other, "sleep", "30").returncode == 0

    tmux.host().stop(1)

    assert tmux.session_names() == other.split()


def test_stopping_with_no_tmux_server_running_is_not_an_error(tmux: Tmux) -> None:
    tmux.host().stop(1)


def test_stopping_a_session_twice_is_not_an_error(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")

    host.stop(1)  # the last session, so the server goes with it
    host.stop(1)

    assert live_ids(host) == []


def test_stopping_on_a_server_left_without_sessions_is_not_an_error(tmux: Tmux) -> None:
    tmux.config.write_text("set -g exit-empty off\n")
    assert tmux.run("start-server").returncode == 0

    tmux.host().stop(1)


def test_a_stopped_session_can_be_launched_again(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")
    host.stop(1)

    host.launch(1, str(tmp_path), "Task: t")

    assert live_ids(host) == [1]


def test_a_stop_that_tmux_cannot_carry_out_is_an_error(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("")
    monkeypatch.setenv("TMUX_TMPDIR", str(not_a_directory))

    with pytest.raises(SessionHostError, match="tmux failed"):
        tmux.host().stop(1)


def test_the_attach_command_targets_exactly_the_tasks_session() -> None:
    assert TmuxSessionHost().attach_command(1) == "tmux attach -t '=task-1'"
    private = TmuxSessionHost(socket_name="my socket")
    assert private.attach_command(12) == "tmux -L 'my socket' attach -t '=task-12'"


def refused_launch(host: TmuxSessionHost, directory: Path, prompt: str = "Task: t") -> str:
    with pytest.raises(SessionHostError) as raised:
        host.launch(1, str(directory), prompt)
    return str(raised.value)


@pytest.mark.parametrize(
    "make",
    [lambda path: None, lambda path: path.write_text("a file")],
    ids=["gone", "a-file"],
)
def test_a_missing_working_directory_is_reported(
    tmux: Tmux, tmp_path: Path, make: Callable[[Path], object]
) -> None:
    directory = tmp_path / "nowhere"
    make(directory)

    message = refused_launch(tmux.host(), directory)

    assert message == f"The working directory {directory} does not exist."
    assert tmux.session_names() == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root can enter any directory")
def test_a_working_directory_that_cannot_be_entered_is_reported(tmux: Tmux, tmp_path: Path) -> None:
    directory = project_dir(tmp_path)
    directory.chmod(0)
    try:
        message = refused_launch(tmux.host(), directory)
    finally:
        directory.chmod(0o755)

    assert message == f"The working directory {directory} cannot be entered."
    assert tmux.session_names() == []


def test_a_missing_claude_is_reported(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host(claude_command="no-such-claude")

    message = refused_launch(host, tmp_path)

    assert message == "no-such-claude is not installed or not on cdeck's PATH."
    assert tmux.session_names() == []


def test_a_missing_tmux_is_reported(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = tmux.host()

    with monkeypatch.context() as patch:  # undone before the teardown, which needs tmux
        patch.setenv("PATH", str(tmp_path / "empty"))
        message = refused_launch(host, tmp_path)
        with pytest.raises(SessionHostError, match="tmux is not installed"):
            host.live_sessions()

    assert message == "tmux is not installed or not on cdeck's PATH."


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Task: a\0b", "NUL character"),
        ("é" * 70_000, "too long"),
    ],
    ids=["nul", "too-long"],
)
def test_a_prompt_that_no_program_can_be_given_is_reported(
    tmux: Tmux, tmp_path: Path, prompt: str, expected: str
) -> None:
    assert expected in refused_launch(tmux.host(), tmp_path, prompt)
    assert tmux.session_names() == []


def test_a_second_launch_for_a_task_is_refused_by_tmux(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), "Task: t")

    assert "duplicate session" in refused_launch(host, tmp_path)


def test_a_tmux_that_cannot_be_queried_is_an_error(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("")
    monkeypatch.setenv("TMUX_TMPDIR", str(not_a_directory))

    with pytest.raises(SessionHostError, match="tmux"):
        tmux.host().live_sessions()


def test_the_launch_leaves_no_file_behind(tmux: Tmux, tmp_path: Path) -> None:
    launches = Path(tempfile.gettempdir())
    host = tmux.host()

    host.launch(1, str(project_dir(tmp_path)), "Task: t")
    tmux.record()
    refused_launch(host, tmp_path)  # a duplicate, refused by tmux

    deadline = time.monotonic() + 10
    while list(launches.iterdir()):
        assert time.monotonic() < deadline, "the launch file was left behind"
        time.sleep(0.01)
