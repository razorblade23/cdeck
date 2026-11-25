"""The real Session host against a real tmux.

Every test uses a tmux server of its own, on a private socket, that loads no config of the
user's. A stand-in script takes the place of `claude`, so Claude is never run.
"""

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import live_ids
from starlette.testclient import WebSocketTestSession
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import (
    Attachment,
    NewConversation,
    ResumedConversation,
    SessionHostError,
    TmuxSessionHost,
)

CONVERSATION_ID = "0b9f6a52-3c41-4f0e-9d57-6a1e2b8c4d90"

# Records how it was run, apart from the settings it was given, then stays until the test lets it
# exit. Meanwhile it plays Claude Code's part in hooks: for each file of events the test puts in
# its working directory, it runs, with `sh` as Claude Code does, the hook commands its settings
# name for each event, and writes down how each one ended.
STAND_IN = f"""#!{sys.executable}
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

here = Path(__file__).parent
argv = sys.argv[1:]
settings = {{}}
if "--settings" in argv:
    at = argv.index("--settings")
    settings = json.loads(argv[at + 1])
    del argv[at : at + 2]
(here / "settings.json").write_text(json.dumps(settings))
record = {{"argv": argv, "cwd": os.getcwd()}}
(here / "record.tmp").write_text(json.dumps(record))
(here / "record.tmp").rename(here / "record.json")


def start(hook, event):
    given = tempfile.TemporaryFile("w+")
    json.dump(event, given)
    given.seek(0)
    process = subprocess.Popen(
        ["/bin/sh", "-c", hook["command"]],
        stdin=given, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return process, hook["timeout"]


def finish(process, timeout):
    stdout, stderr = process.communicate(timeout=timeout)
    return {{"status": process.returncode, "stdout": stdout, "stderr": stderr}}


while not (here / "exit").exists():
    for request in Path.cwd().glob("*.events"):
        asked = json.loads(request.read_text())
        outcomes, running = [], []
        for event in asked["events"]:
            for group in settings.get("hooks", {{}}).get(event["hook_event_name"], []):
                for hook in group["hooks"]:
                    running.append(start(hook, event))
                    if not asked["at_once"]:
                        outcomes.append(finish(*running.pop()))
        outcomes += [finish(*started) for started in running]
        request.with_suffix(".tmp").write_text(json.dumps(outcomes))
        request.unlink()
        request.with_suffix(".tmp").rename(request.with_suffix(".outcomes"))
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
                "watch_seconds": 0.2,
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

    def settings(self) -> dict[str, Any]:
        """The settings the stand-in last run was given through `--settings`."""
        self.record()
        return json.loads((self.claude.parent / "settings.json").read_text())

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
    monkeypatch.delenv("TMUX_PANE", raising=False)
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


def new(prompt: str = "Task: t") -> NewConversation:
    return NewConversation(CONVERSATION_ID, prompt)


def project_dir(tmp_path: Path, name: str = "project") -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def test_there_are_no_sessions_before_any_tmux_server_runs(tmux: Tmux) -> None:
    assert live_ids(tmux.host()) == []


def test_claude_runs_in_the_working_directory_with_the_prompt_as_its_only_argument(
    tmux: Tmux, tmp_path: Path
) -> None:
    # Odd characters that tmux or a shell would act on if either were given the directory.
    directory = project_dir(tmp_path, "sp ace;#(touch pwned) #{pid} $(touch pwned);")

    tmux.host().launch(1, str(directory), new("Task: hello"))

    assert tmux.record() == {
        "argv": ["--session-id", CONVERSATION_ID, "Task: hello"],
        "cwd": str(directory),
    }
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
    tmux.host().launch(1, str(project_dir(tmp_path)), new(prompt))

    assert tmux.record()["argv"] == ["--session-id", CONVERSATION_ID, prompt]
    assert list(tmp_path.rglob("pwned")) == []
    assert live_ids(tmux.host()) == [1]


def test_extra_claude_args_follow_the_prompt(tmux: Tmux, tmp_path: Path) -> None:
    args = "--model opus --append-system-prompt 'be; brief $(touch pwned);' ';'"

    tmux.host(claude_args=args).launch(1, str(project_dir(tmp_path)), new())

    assert tmux.record()["argv"] == [
        "--session-id",
        CONVERSATION_ID,
        "Task: t",
        "--model",
        "opus",
        "--append-system-prompt",
        "be; brief $(touch pwned);",
        ";",
    ]


def test_a_resumed_conversation_is_continued_by_its_id_without_a_prompt(
    tmux: Tmux, tmp_path: Path
) -> None:
    directory = project_dir(tmp_path)

    tmux.host().launch(1, str(directory), ResumedConversation(CONVERSATION_ID))

    assert tmux.record() == {"argv": ["--resume", CONVERSATION_ID], "cwd": str(directory)}
    assert live_ids(tmux.host()) == [1]


def test_extra_claude_args_follow_a_resumed_conversation(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host(claude_args="--permission-mode plan")

    host.launch(1, str(project_dir(tmp_path)), ResumedConversation(CONVERSATION_ID))

    assert tmux.record()["argv"] == ["--resume", CONVERSATION_ID, "--permission-mode", "plan"]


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

    host.launch(12, str(project_dir(tmp_path)), new())
    host.launch(3, str(tmp_path), new("Task: u"))

    sessions = host.live_sessions()
    assert sorted(s.task_id for s in sessions) == [3, 12]
    after = datetime.now(UTC) + timedelta(seconds=1)
    assert all(before <= s.started_at <= after for s in sessions)


def test_the_users_own_tmux_sessions_are_ignored(tmux: Tmux, tmp_path: Path) -> None:
    # Not even a name like a Session's makes one: Claude must be in it.
    for name in ("mine", "task-", "task-x", "task-01", "task-2", "task-2 notes", "my-task-3"):
        assert tmux.run("new-session", "-d", "-s", name, "sleep", "30").returncode == 0

    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())

    assert live_ids(host) == [1]


def test_a_session_is_found_again_by_a_new_host(tmux: Tmux, tmp_path: Path) -> None:
    tmux.host().launch(5, str(project_dir(tmp_path)), new())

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
    host.launch(1, str(project_dir(tmp_path)), new())
    tmux.record()
    assert live_ids(host) == [1]

    tmux.let_claude_exit()

    wait_until(lambda: live_ids(host) == [])
    assert "task-1" not in tmux.session_names()


USER_CONFIGS = pytest.mark.parametrize(
    "config",
    ["", "set -g remain-on-exit on\nset -g destroy-unattached on\n"],
    ids=["default", "user-config-keeping-panes-and-destroying-detached-sessions"],
)


def launched_among_the_users_panes(tmux: Tmux, tmp_path: Path) -> tuple[TmuxSessionHost, str]:
    """A launched Session to which the user then added a pane and a window, and the id of
    Claude's pane. Another session of the user's keeps the server up.
    """
    # In one command, so that the config can't destroy it before it is told not to.
    kept = (";", "set-option", "-t", "=mine:", "destroy-unattached", "off")
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30", *kept).returncode == 0
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
    tmux.record()
    [claude] = tmux.run("list-panes", "-t", "=task-1:", "-F", "#{pane_id}").stdout.split()
    assert tmux.run("split-window", "-d", "-t", claude, "sleep", "30").returncode == 0
    assert tmux.run("new-window", "-t", "=task-1:", "sleep", "30").returncode == 0
    return host, claude


@USER_CONFIGS
def test_the_tmux_session_closes_when_claude_exits_beside_panes_the_user_added(
    tmux: Tmux, tmp_path: Path, config: str
) -> None:
    tmux.config.write_text(config)
    host, _ = launched_among_the_users_panes(tmux, tmp_path)
    assert live_ids(host) == [1]

    tmux.let_claude_exit()

    wait_until(lambda: live_ids(host) == [])
    wait_until(lambda: tmux.session_names() == ["mine"])


@pytest.mark.parametrize("command", ["kill-pane", "kill-window"])
def test_the_tmux_session_closes_when_the_user_closes_claudes_pane(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    host, claude = launched_among_the_users_panes(tmux, tmp_path)
    panes = tmux.run("list-panes", "-s", "-t", "=task-1:", "-F", "#{pane_id}").stdout.split()
    # As typed in one of the user's own panes there. tmux runs the hook for a `kill-pane` only
    # when it is given from the Session itself.
    monkeypatch.setenv("TMUX_PANE", next(pane for pane in panes if pane != claude))

    assert tmux.run(command, "-t", claude).returncode == 0

    wait_until(lambda: tmux.session_names() == ["mine"])
    assert live_ids(host) == []


def test_the_session_stays_while_the_users_own_panes_come_and_go(
    tmux: Tmux, tmp_path: Path
) -> None:
    host, claude = launched_among_the_users_panes(tmux, tmp_path)
    panes = tmux.run("list-panes", "-s", "-t", "=task-1:", "-F", "#{pane_id}").stdout.split()
    split, window = [pane for pane in panes if pane != claude]
    assert tmux.run("new-window", "-d", "-t", "=task-1:", "true").returncode == 0

    assert tmux.run("kill-pane", "-t", split).returncode == 0
    assert tmux.run("kill-window", "-t", window).returncode == 0

    assert live_ids(host) == [1]
    assert tmux.session_names() == ["mine", "task-1"]


def test_claude_is_followed_to_another_window_of_its_session(tmux: Tmux, tmp_path: Path) -> None:
    host, claude = launched_among_the_users_panes(tmux, tmp_path)
    moved = tmux.run("break-pane", "-d", "-s", claude, "-t", "=task-1:")
    assert moved.returncode == 0, moved.stderr
    assert live_ids(host) == [1]

    tmux.let_claude_exit()

    wait_until(lambda: tmux.session_names() == ["mine"])


def test_claude_exiting_in_a_session_of_the_users_leaves_that_session_alone(
    tmux: Tmux, tmp_path: Path
) -> None:
    host, claude = launched_among_the_users_panes(tmux, tmp_path)
    assert tmux.run("join-pane", "-d", "-s", claude, "-t", "=mine:").returncode == 0
    # Claude is no longer in the Task's tmux session, which the user can still close.
    assert live_ids(host) == []
    assert tmux.session_names() == ["mine", "task-1"]

    tmux.let_claude_exit()

    wait_until(lambda: tmux.session_names() == ["mine"])
    panes = tmux.run("list-panes", "-s", "-t", "=mine:", "-F", "#{pane_id}").stdout.split()
    assert len(panes) == 1 and claude not in panes


def test_an_exit_during_the_watch_is_noticed_beside_a_pane_the_user_added(
    tmux: Tmux, tmp_path: Path
) -> None:
    claude = exiting_claude(tmp_path, "sleep 1; echo no; exit 1")
    host = tmux.host(claude_command=claude, watch_seconds=10)

    def split() -> None:
        assert tmux.run("split-window", "-d", "-t", "=task-1:", "sleep", "30").returncode == 0

    with pytest.raises(SessionHostError, match="exited with status 1") as raised:
        host.launch(1, str(tmp_path), new(), on_open=split)

    assert raised.value.output == "no"
    assert tmux.session_names() == []


@pytest.mark.parametrize("typed_in", ["the Session", "another session"])
def test_closing_claudes_pane_during_the_watch_fails_the_launch(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, typed_in: str
) -> None:
    mine = tmux.run("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", "mine", "sleep", "30")
    host = tmux.host(watch_seconds=10)

    def split_and_close_claude() -> None:
        target = ("-t", "=task-1:")
        [claude] = tmux.run("list-panes", *target, "-F", "#{pane_id}").stdout.split()
        assert tmux.run("split-window", "-d", *target, "sleep", "30").returncode == 0
        if typed_in == "another session":
            monkeypatch.setenv("TMUX_PANE", mine.stdout.strip())
        assert tmux.run("kill-pane", "-t", claude).returncode == 0

    with pytest.raises(SessionHostError, match="stopped while Claude Code was starting"):
        host.launch(1, str(tmp_path), new(), on_open=split_and_close_claude)

    assert tmux.session_names() == ["mine"]


def test_an_exited_claude_still_being_watched_is_not_a_live_session(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = tmux.host(claude_command=exiting_claude(tmp_path, "exit 1"), watch_seconds=10)
    listed: list[list[int]] = []

    def list_once_exited() -> None:
        wait_until(
            lambda: tmux.run("list-panes", "-t", "=task-1:", "-F", "#{pane_dead}").stdout == "1\n"
        )
        listed.append(live_ids(host))

    with pytest.raises(SessionHostError):
        host.launch(1, str(tmp_path), new(), on_open=list_once_exited)

    assert listed == [[]]


def test_a_dead_pane_kept_by_tmux_is_not_a_live_session(tmux: Tmux) -> None:
    tmux.config.write_text("set -g remain-on-exit on\n")
    assert tmux.run("new-session", "-d", "-s", "task-4", "true", "x").returncode == 0
    wait_until(
        lambda: tmux.run("list-panes", "-t", "=task-4:", "-F", "#{pane_dead}").stdout == "1\n"
    )

    assert live_ids(tmux.host()) == []


def test_the_last_session_closing_leaves_nothing_to_list(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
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
    host.launch(1, str(project_dir(tmp_path)), new())
    host.launch(2, str(tmp_path), new("Task: u"))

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
    host.launch(1, str(project_dir(tmp_path)), new())

    host.stop(1)  # the last session, so the server goes with it
    host.stop(1)

    assert live_ids(host) == []


def test_stopping_on_a_server_left_without_sessions_is_not_an_error(tmux: Tmux) -> None:
    tmux.config.write_text("set -g exit-empty off\n")
    assert tmux.run("start-server").returncode == 0

    tmux.host().stop(1)


def test_a_stopped_session_can_be_launched_again(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
    host.stop(1)

    host.launch(1, str(tmp_path), new())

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
        host.launch(1, str(directory), new(prompt))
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
    host.launch(1, str(project_dir(tmp_path)), new())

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

    host.launch(1, str(project_dir(tmp_path)), new())
    tmux.record()
    refused_launch(host, tmp_path)  # a duplicate, refused by tmux

    deadline = time.monotonic() + 10
    while list(launches.iterdir()):
        assert time.monotonic() < deadline, "the launch file was left behind"
        time.sleep(0.01)


def exiting_claude(tmp_path: Path, script: str) -> str:
    """A stand-in `claude` that does not stay: a shell script."""
    path = tmp_path / "exiting-claude"
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return str(path)


def failed_launch(host: TmuxSessionHost, directory: Path) -> SessionHostError:
    with pytest.raises(SessionHostError) as raised:
        host.launch(1, str(directory), new())
    return raised.value


@pytest.mark.parametrize("status", [1, 0])
def test_claude_exiting_early_is_a_failed_launch_carrying_its_output(
    tmux: Tmux, tmp_path: Path, status: int
) -> None:
    script = f"echo 'on stdout'\necho '  on stderr' >&2\nsleep 0.3\nexit {status}"
    # The watch ends as soon as the exit is seen, so a long one costs nothing.
    host = tmux.host(claude_command=exiting_claude(tmp_path, script), watch_seconds=10)
    before = time.monotonic()

    error = failed_launch(host, tmp_path)

    assert time.monotonic() - before < 8
    assert str(error) == f"Claude Code exited with status {status} right after starting."
    assert error.output == "on stdout\n  on stderr"
    assert tmux.session_names() == []
    assert live_ids(host) == []


@pytest.mark.parametrize(
    ("script", "message", "output"),
    [
        ("echo gone at once; exit 3", "exited with status 3", "gone at once"),
        ("echo killed; kill -9 $$", "was ended by signal 9", "killed"),
        ("exit 1", "exited with status 1", None),
        # More than the pane shows: the first lines have scrolled out of sight.
        ("seq 1 60; exit 1", "exited with status 1", "\n".join(map(str, range(1, 61)))),
    ],
    ids=["instant", "signal", "silent", "scrolled"],
)
def test_what_an_exited_claude_printed_is_returned(
    tmux: Tmux, tmp_path: Path, script: str, message: str, output: str | None
) -> None:
    claude = exiting_claude(tmp_path, script)

    error = failed_launch(tmux.host(claude_command=claude, watch_seconds=10), tmp_path)

    assert str(error) == f"Claude Code {message} right after starting."
    assert error.output == output
    assert tmux.session_names() == []


@pytest.mark.parametrize(
    ("script", "how"),
    [("exit 3", "exited with status 3"), ("kill -9 $$", "was ended by signal 9")],
    ids=["status", "signal"],
)
def test_an_exit_whose_status_tmux_learns_late_is_reported_with_it(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, how: str
) -> None:
    # A tmux that, the first few times it reports a dead pane, does not yet say how it died.
    real = shutil.which("tmux")
    wrapper = tmp_path / "wrapper" / "tmux"
    wrapper.parent.mkdir()
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import re, subprocess, sys\n"
        "from pathlib import Path\n"
        f"result = subprocess.run([{real!r}, *sys.argv[1:]], capture_output=True, text=True)\n"
        "output = result.stdout\n"
        "seen = Path(__file__).with_name('seen')\n"
        "dead = re.compile(r'^(%\\d+) 1 .*$', re.MULTILINE)\n"
        "if any('pane_dead_status' in w for w in sys.argv) and dead.search(output):\n"
        "    count = len(seen.read_text()) if seen.exists() else 0\n"
        "    if count < 3:\n"
        "        seen.write_text('x' * (count + 1))\n"
        "        output = dead.sub(r'\\1 1  ', output)\n"
        "sys.stdout.write(output)\n"
        "sys.stderr.write(result.stderr)\n"
        "sys.exit(result.returncode)\n"
    )
    wrapper.chmod(0o755)
    claude = exiting_claude(tmp_path, f"echo gone; {script}")
    host = tmux.host(claude_command=claude, watch_seconds=10)

    with monkeypatch.context() as patch:  # undone before the teardown, which needs tmux
        patch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}")
        error = failed_launch(host, tmp_path)

    assert (wrapper.parent / "seen").read_text() == "xxx"
    assert str(error) == f"Claude Code {how} right after starting."
    assert error.output == "gone"


def test_claude_is_started_without_a_child_process_of_its_own(tmux: Tmux, tmp_path: Path) -> None:
    tmux.claude.write_text(
        f"#!{sys.executable}\n"
        "import os, time\n"
        "try:\n"
        "    os.waitpid(-1, os.WNOHANG)\n"
        "    found = 'a child'\n"
        "except ChildProcessError:\n"
        "    found = 'no child'\n"
        "print(found)\n"
        "raise SystemExit(1)\n"
    )

    error = failed_launch(tmux.host(watch_seconds=10), tmp_path)

    assert error.output == "no child"


def test_every_exit_after_the_watch_closes_the_tmux_session(tmux: Tmux, tmp_path: Path) -> None:
    # tmux 3.4 can miss that a pane's program has ended, now and then, and its hook for that then
    # waits. So this takes many exits to notice.
    go = tmp_path / "go"
    claude = exiting_claude(tmp_path, f"while [ ! -e '{go}' ]; do sleep 0.01; done; seq 1 60")
    host = tmux.host(claude_command=claude)
    tmux.run("new-session", "-d", "-s", "mine", "sleep", "60")

    for _ in range(30):
        go.unlink(missing_ok=True)
        host.launch(1, str(tmp_path), new())
        go.touch()
        # Only tmux is asked, as it is left to itself while nothing in cdeck looks.
        wait_until(lambda: tmux.session_names() == ["mine"], seconds=5)


def test_output_printed_before_the_alternate_screen_is_not_lost(tmux: Tmux, tmp_path: Path) -> None:
    # It never leaves that screen, which hides what was printed before.
    script = "echo before; printf '\\033[?1049h'; exit 1"
    claude = exiting_claude(tmp_path, script)

    error = failed_launch(tmux.host(claude_command=claude, watch_seconds=10), tmp_path)

    assert error.output == "before"


def test_a_very_long_output_keeps_its_end(tmux: Tmux, tmp_path: Path) -> None:
    # The pause lets tmux read everything first: tmux 3.4 can drop the last lines of a program
    # that exits right after printing them (issue #53). Only the cap on the output is tested here.
    claude = exiting_claude(tmp_path, "seq 1 1500; echo the reason; sleep 0.5; exit 1")

    error = failed_launch(tmux.host(claude_command=claude, watch_seconds=10), tmp_path)

    assert error.output is not None
    assert error.output.endswith("1500\nthe reason")
    assert len(error.output) <= 4000


def test_a_claude_that_cannot_be_run_is_a_failed_launch(tmux: Tmux, tmp_path: Path) -> None:
    claude = tmp_path / "broken-claude"
    claude.write_text("#!/no/such/interpreter\n")
    claude.chmod(0o755)

    error = failed_launch(tmux.host(claude_command=str(claude), watch_seconds=10), tmp_path)

    assert "FileNotFoundError" in (error.output or "")
    assert tmux.session_names() == []


def test_the_watch_lasts_a_few_seconds_unless_told_otherwise(tmux: Tmux, tmp_path: Path) -> None:
    claude = exiting_claude(tmp_path, "sleep 1.5; exit 1")
    host = TmuxSessionHost(
        socket_name=tmux.socket, config_file=str(tmux.config), claude_command=claude
    )

    error = failed_launch(host, tmp_path)

    assert "exited with status 1" in str(error)
    assert tmux.session_names() == []


@pytest.mark.parametrize(
    "config",
    ["", "set -g remain-on-exit on\nset -g destroy-unattached on\n"],
    ids=["default", "user-config-keeping-panes-and-destroying-detached-sessions"],
)
def test_an_early_exit_leaves_other_sessions_alone(tmux: Tmux, tmp_path: Path, config: str) -> None:
    tmux.config.write_text(config)
    # In one command, so that the config can't destroy it before it is told not to.
    kept = (";", "set-option", "-t", "=mine:", "destroy-unattached", "off")
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30", *kept).returncode == 0
    tmux.host().launch(12, str(tmp_path), new("Task: stays"))
    claude = exiting_claude(tmp_path, "echo no; exit 1")

    error = failed_launch(tmux.host(claude_command=claude, watch_seconds=10), tmp_path)

    assert error.output == "no"
    assert sorted(tmux.session_names()) == ["mine", "task-12"]


def test_a_session_ended_by_someone_else_during_the_watch_is_a_failed_launch(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = tmux.host(watch_seconds=10)
    errors: list[SessionHostError] = []
    launch = Thread(target=lambda: errors.append(failed_launch(host, tmp_path)))
    launch.start()
    tmux.record()  # Claude is running, and the watch is on
    assert live_ids(host) == [1]

    host.stop(1)
    launch.join(timeout=8)

    assert [str(e) for e in errors] == ["The Session was stopped while Claude Code was starting."]
    assert tmux.session_names() == []


def test_a_launch_that_fails_after_creating_the_tmux_session_leaves_none_behind(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A tmux that refuses the last option set on a new session, after having created it.
    real = shutil.which("tmux")
    wrapper = tmp_path / "wrapper" / "tmux"
    wrapper.parent.mkdir()
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "words = ['no-such-option' if w == 'destroy-unattached' else w for w in sys.argv[1:]]\n"
        f"os.execv({real!r}, ['tmux', *words])\n"
    )
    wrapper.chmod(0o755)
    directory = project_dir(tmp_path)

    with monkeypatch.context() as patch:  # undone before the teardown, which needs tmux
        patch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}")
        message = refused_launch(tmux.host(), directory)

    assert "no-such-option" in message
    assert tmux.session_names() == []


def test_a_dead_session_left_under_the_tasks_name_does_not_block_a_launch(
    tmux: Tmux, tmp_path: Path
) -> None:
    # As cdeck dying during a watch would leave behind.
    tmux.config.write_text("set -g remain-on-exit on\n")
    assert tmux.run("new-session", "-d", "-s", "task-1", "true", "x").returncode == 0
    wait_until(
        lambda: tmux.run("list-panes", "-t", "=task-1:", "-F", "#{pane_dead}").stdout == "1\n"
    )
    host = tmux.host()

    host.launch(1, str(project_dir(tmp_path)), new())

    assert tmux.record()["argv"] == ["--session-id", CONVERSATION_ID, "Task: t"]
    assert live_ids(host) == [1]


@pytest.mark.parametrize("fails", [False, True], ids=["stays-up", "exits-early"])
def test_the_session_is_listed_as_live_when_the_launch_says_it_is_open(
    tmux: Tmux, tmp_path: Path, fails: bool
) -> None:
    claude = exiting_claude(tmp_path, "sleep 1; exit 1" if fails else "sleep 30")
    host = tmux.host(claude_command=claude, watch_seconds=10 if fails else 0.2)
    listed: list[list[int]] = []

    def launch() -> None:
        host.launch(1, str(tmp_path), new(), on_open=lambda: listed.append(live_ids(host)))

    if fails:
        with pytest.raises(SessionHostError):
            launch()
    else:
        launch()

    assert listed == [[1]]


def test_a_session_that_never_opened_is_not_said_to_be(tmux: Tmux, tmp_path: Path) -> None:
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
    opened: list[bool] = []

    with pytest.raises(SessionHostError, match="duplicate session"):
        host.launch(1, str(tmp_path), new("Task: u"), on_open=lambda: opened.append(True))

    assert opened == []


# Shows colour, a link and non-ASCII text, then its screen's size, again whenever that changes.
# Saves what is typed to a file, and exits once told to.
INTERACTIVE = f"""#!{sys.executable}
import os, signal, time, tty
from pathlib import Path

here = Path(__file__).parent

def say(text):
    os.write(1, text.encode() + b"\\r\\n")

def show_size(*_):
    size = os.get_terminal_size(0)
    say(f"size {{size.columns}}x{{size.lines}}")

tty.setraw(0)
say("\\x1b[38;2;12;34;56mcolour\\x1b[0m")
say("\\x1b]8;;https://example.com/page\\x1b\\\\link\\x1b]8;;\\x1b\\\\")
say("caf\\u00e9 \\u2500\\u2713")
signal.signal(signal.SIGWINCH, show_size)
show_size()
with open(here / "typed", "ab", buffering=0) as typed:
    typed.write(b"")
    while not (here / "exit").exists():
        os.set_blocking(0, False)
        try:
            typed.write(os.read(0, 65536))
        except BlockingIOError:
            time.sleep(0.01)
"""


def interactive_session(tmux: Tmux, tmp_path: Path, **options: Any) -> TmuxSessionHost:
    """A host with a live Session for Task 1, running the interactive stand-in."""
    tmux.claude.write_text(INTERACTIVE)
    tmux.config.write_text("set -g status off\n")  # so a window is as tall as its viewer
    host = tmux.host(**options)
    host.launch(1, str(project_dir(tmp_path)), new())
    wait_until((tmux.claude.parent / "typed").exists)
    return host


async def read_until(viewer: Attachment, *wanted: bytes) -> bytes:
    """Read the viewer's output until it holds all of these."""
    output = b""
    async with asyncio.timeout(10):
        while not all(part in output for part in wanted):
            read = await viewer.read()
            assert read, f"the viewer ended after {output!r}"
            output += read
    return output


async def read_to_the_end(viewer: Attachment) -> None:
    async with asyncio.timeout(10):
        while await viewer.read():
            pass


async def eventually(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.01)


def window_size(tmux: Tmux) -> str:
    form = "#{window_width}x#{window_height}"
    return tmux.run("display-message", "-p", "-t", "=task-1:", form).stdout.strip()


def viewers(tmux: Tmux) -> list[str]:
    """The tmux clients attached to any session."""
    return tmux.run("list-clients", "-F", "#{client_pid}").stdout.split()


def child_processes() -> list[str]:
    """The processes this one has started that are still there, exited ones included."""
    children = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            text = stat.read_text()
        except OSError:
            continue  # gone meanwhile
        if int(text.rsplit(")", 1)[1].split()[1]) == os.getpid():
            children.append(text)
    return children


def open_files() -> int:
    return len(os.listdir("/proc/self/fd"))


def test_a_viewer_is_shown_the_sessions_current_screen(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)

    async def view() -> None:
        # Twice: what was printed before a viewer joined, however often it does.
        for _ in range(2):
            viewer = host.attach(1, 80, 24)
            await read_until(viewer, b"colour", b"link")
            await viewer.close()

    asyncio.run(view())


def test_a_viewer_gets_utf8_24_bit_colour_and_links_whatever_cdecks_environment(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = interactive_session(tmux, tmp_path)
    # As under systemd, or run from a terminal inside tmux.
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.delenv("COLORTERM", raising=False)
    monkeypatch.setenv("TMUX", "/nowhere/tmux,1,0")

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        output = await read_until(
            viewer, "caf\u00e9 \u2500\u2713".encode(), b"https://example.com/page", b"size "
        )
        assert b"38;2;12;34;56" in output
        await viewer.close()

    asyncio.run(view())


def test_what_a_viewer_types_reaches_claude(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"
    # Enter, Ctrl+C, Ctrl+D, a non-ASCII character and Escape.
    keys = b"yes\r\x03\x04" + "\u00e9".encode() + b"\x1b"

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")
        await viewer.write(keys)
        await eventually(lambda: typed.read_bytes() == keys)
        await viewer.close()

    asyncio.run(view())


def test_a_large_paste_reaches_claude_whole(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"
    paste = b"a line of a long paste\r" * 20_000

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")
        reading = asyncio.create_task(read_to_the_end(viewer))
        async with asyncio.timeout(10):
            await viewer.write(paste)
        await eventually(lambda: typed.stat().st_size >= len(paste))
        assert typed.read_bytes() == paste
        await viewer.close()
        await reading

    asyncio.run(view())


def test_the_session_takes_a_viewers_size_and_follows_its_resizes(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = interactive_session(tmux, tmp_path)

    async def view() -> None:
        viewer = host.attach(1, 101, 31)
        await read_until(viewer, b"size 101x31")
        assert window_size(tmux) == "101x31"

        viewer.resize(63, 17)

        await read_until(viewer, b"size 63x17")
        assert window_size(tmux) == "63x17"
        await viewer.close()

    asyncio.run(view())


def test_waiting_for_output_does_not_block_the_event_loop(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")
        reading = asyncio.create_task(read_to_the_end(viewer))

        async with asyncio.timeout(1):
            for _ in range(10):
                await asyncio.sleep(0.01)

        assert not reading.done()
        await viewer.close()
        await reading  # closing releases the reader

    asyncio.run(view())


@pytest.mark.parametrize("how", ["claude-exits", "stopped"])
def test_a_viewer_ends_with_its_session(tmux: Tmux, tmp_path: Path, how: str) -> None:
    host = interactive_session(tmux, tmp_path)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")

        if how == "stopped":
            host.stop(1)
        else:
            tmux.let_claude_exit()

        await read_to_the_end(viewer)
        assert await viewer.read() == b""
        await viewer.write(b"too late")
        viewer.resize(90, 20)
        await viewer.close()

    asyncio.run(view())
    assert child_processes() == []


def test_a_viewer_joins_only_exactly_the_tasks_session(tmux: Tmux, tmp_path: Path) -> None:
    interactive_session(tmux, tmp_path)
    # Task 1 has none, but tmux would take this one for it, unless told to match exactly.
    tmux.run("rename-session", "-t", "=task-1", "task-12")

    async def view() -> None:
        viewer = tmux.host().attach(1, 80, 24)
        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())


def test_attaching_with_no_tmux_server_running_starts_none(tmux: Tmux) -> None:
    async def view() -> None:
        viewer = tmux.host().attach(1, 80, 24)
        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())

    # A server would load the user's config, and might restore sessions from it.
    assert not Path(os.environ["TMUX_TMPDIR"], f"tmux-{os.getuid()}", tmux.socket).exists()


def test_a_viewer_cannot_be_attached_without_tmux(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = open_files()

    # Only while attaching: the fixture's teardown needs tmux.
    with monkeypatch.context() as patch:
        patch.setenv("PATH", str(tmp_path))
        with pytest.raises(SessionHostError, match="tmux is not installed"):
            tmux.host().attach(1, 80, 24)

    assert open_files() == before


@pytest.mark.parametrize("read", [True, False], ids=["having-read", "never-read"])
def test_closing_a_viewer_ends_only_its_client(tmux: Tmux, tmp_path: Path, read: bool) -> None:
    host = interactive_session(tmux, tmp_path)
    before = open_files()

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await eventually(lambda: viewers(tmux))
        if read:
            await read_until(viewer, b"size ")

        await viewer.close()
        await viewer.close()  # again is not an error

        assert child_processes() == []
        await eventually(lambda: not viewers(tmux))
        assert await viewer.read() == b""

    asyncio.run(view())

    assert live_ids(host) == [1]
    assert open_files() == before


def test_a_viewer_closed_at_once_leaves_nothing_behind(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)
    before = open_files()

    async def view() -> None:
        for _ in range(10):
            await host.attach(1, 80, 24).close()

    asyncio.run(view())

    assert child_processes() == []
    assert open_files() == before
    wait_until(lambda: not viewers(tmux))
    assert live_ids(host) == [1]


def test_a_viewer_that_reads_nothing_holds_nobody_else_up(tmux: Tmux, tmp_path: Path) -> None:
    tmux.claude.write_text(
        f"#!{sys.executable}\nimport time\n"
        "while True:\n    print('flood ' * 1000, flush=True)\n    time.sleep(0.001)\n"
    )
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())

    async def view() -> None:
        stalled = host.attach(1, 200, 50)
        reading = host.attach(1, 200, 50)
        for _ in range(100):
            await read_until(reading, b"flood")

        async with asyncio.timeout(5):
            await stalled.close()
            await reading.close()

    asyncio.run(view())

    assert child_processes() == []
    assert live_ids(host) == [1]


def mouse(tmux: Tmux, session: str) -> str:
    """Whether tmux has the mouse on in the session, its own setting or the server's."""
    return tmux.run("show-options", "-Aqv", "-t", f"={session}:", "mouse").stdout.strip()


def test_the_mouse_is_on_in_a_launched_session_only(tmux: Tmux, tmp_path: Path) -> None:
    tmux.config.write_text("set -g mouse off\n")
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0

    tmux.host().launch(1, str(project_dir(tmp_path)), new())

    assert mouse(tmux, "task-1") == "on"
    assert mouse(tmux, "mine") == "off"


def launched_before_the_options(tmux: Tmux, tmp_path: Path) -> TmuxSessionHost:
    """A live Session for Task 1 as cdeck used to launch it, without any option of its own."""
    host = interactive_session(tmux, tmp_path)
    assert tmux.run("set-option", "-u", "-t", "=task-1:", "mouse").returncode == 0
    assert mouse(tmux, "task-1") == "off"
    return host


def test_a_session_launched_without_the_mouse_gets_it_when_a_viewer_joins(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launched_before_the_options(tmux, tmp_path)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        assert mouse(tmux, "task-1") == "on"
        await viewer.close()

    asyncio.run(view())


@pytest.mark.parametrize("name", ["task-9", "task-1 notes", "mine"])
def test_joining_a_viewer_sets_nothing_on_a_session_that_is_not_cdecks(
    tmux: Tmux, tmp_path: Path, name: str
) -> None:
    host = interactive_session(tmux, tmp_path)
    # Named like a Session or not, Claude is not in it.
    assert tmux.run("new-session", "-d", "-s", name, "sleep", "30").returncode == 0

    async def view() -> None:
        for task_id in (1, 9):
            await host.attach(task_id, 80, 24).close()

    asyncio.run(view())

    assert mouse(tmux, name) == "off"


def test_joining_a_viewer_with_a_tmux_that_cannot_be_queried_is_an_error(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("")
    monkeypatch.setenv("TMUX_TMPDIR", str(not_a_directory))

    with pytest.raises(SessionHostError, match="tmux failed"):
        tmux.host().attach(1, 80, 24)


@pytest.mark.parametrize(
    "chosen",
    [{}, {"CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN": "1"}],
    ids=["no-choice", "the-users-renderer"],
)
def test_claude_is_told_to_use_24_bit_colour_and_nothing_about_its_renderer(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chosen: dict[str, str]
) -> None:
    # This process may itself run under Claude Code.
    for name in [name for name in os.environ if name.startswith("CLAUDE_CODE_")]:
        monkeypatch.delenv(name)
    monkeypatch.delenv("COLORTERM", raising=False)  # as under systemd
    for name, value in chosen.items():
        monkeypatch.setenv(name, value)
    claude = exiting_claude(
        tmp_path, "env | grep -E '^(CLAUDE_CODE_|COLORTERM=)' | LC_ALL=C sort; exit 1"
    )

    error = failed_launch(tmux.host(claude_command=claude, watch_seconds=10), tmp_path)

    expected = {**chosen, "CLAUDE_CODE_TMUX_TRUECOLOR": "1", "COLORTERM": "truecolor"}
    assert (error.output or "").splitlines() == sorted(f"{k}={v}" for k, v in expected.items())


WHEEL_UP = b"\x1b[<64;5;5M"  # as a terminal reports the wheel turned over column 5 of row 5
WHEEL_DOWN = b"\x1b[<65;5;5M"


def scrolling_session(tmux: Tmux, tmp_path: Path, setup: str) -> TmuxSessionHost:
    """A host with a live Session for Task 1, whose stand-in prints `setup` and saves what it
    is then typed.
    """
    tmux.claude.write_text(
        f"#!{sys.executable}\n"
        "import os, time, tty\n"
        "from pathlib import Path\n"
        "here = Path(__file__).parent\n"
        "tty.setraw(0)\n"
        f"{setup}\n"
        "with open(here / 'typed', 'ab', buffering=0) as typed:\n"
        "    while not (here / 'exit').exists():\n"
        "        typed.write(os.read(0, 65536))\n"
    )
    tmux.config.write_text("set -g status off\n")
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
    wait_until((tmux.claude.parent / "typed").exists)
    return host


def copy_mode(tmux: Tmux) -> bool:
    shown = tmux.run("display-message", "-p", "-t", "=task-1:", "#{pane_in_mode}")
    return shown.stdout.strip() == "1"


def test_the_wheel_scrolls_back_through_what_claude_printed(tmux: Tmux, tmp_path: Path) -> None:
    # As Claude Code's classic renderer does: onto the main screen, taking no mouse.
    printed = r"os.write(1, b''.join(b'line %d.\r\n' % n for n in range(1, 201)))"
    host = scrolling_session(tmux, tmp_path, printed)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"line 200.")

        for _ in range(4):
            await viewer.write(WHEEL_UP)

        await read_until(viewer, b"line 165.")  # long scrolled out of sight
        assert copy_mode(tmux)
        for _ in range(8):
            await viewer.write(WHEEL_DOWN)
        reading = asyncio.create_task(read_to_the_end(viewer))
        await eventually(lambda: not copy_mode(tmux))  # back at the bottom
        await viewer.close()
        await reading

    asyncio.run(view())

    assert (tmux.claude.parent / "typed").read_bytes() == b""


def test_the_wheel_reaches_a_claude_that_takes_the_mouse(tmux: Tmux, tmp_path: Path) -> None:
    # As Claude Code's fullscreen renderer does: on the alternate screen, scrolling itself.
    taken = r"os.write(1, b'\x1b[?1049h\x1b[?1000h\x1b[?1006hfullscreen')"
    host = scrolling_session(tmux, tmp_path, taken)
    typed = tmux.claude.parent / "typed"

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"fullscreen")

        await viewer.write(WHEEL_UP + WHEEL_DOWN)

        await eventually(lambda: typed.read_bytes() == WHEEL_UP + WHEEL_DOWN)
        assert not copy_mode(tmux)
        await viewer.close()

    asyncio.run(view())


@contextlib.contextmanager
def read_only_terminal(host: TmuxSessionHost, tmp_path: Path) -> Iterator[WebSocketTestSession]:
    """The app's read-only Terminal on the host's Session for Task 1."""
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    with TestClient(create_app(settings, session_host=host)) as client:
        assert make_task(client, make_project(client, tmp_path)["id"])["id"] == 1
        path = "/ws/tasks/1/terminal?columns=80&rows=24&read_only=true"
        with client.websocket_connect(path, headers={"origin": "http://testserver"}) as socket:
            yield socket


def receive_until(socket: WebSocketTestSession, *wanted: bytes) -> None:
    """Receive the Terminal's output until it holds all of these."""
    output = b""
    while not all(part in output for part in wanted):
        output += socket.receive_bytes()


def scrolled_back(tmux: Tmux) -> str:
    """How many lines copy mode has scrolled back, empty outside it."""
    shown = tmux.run("display-message", "-p", "-t", "=task-1:", "#{scroll_position}")
    return shown.stdout.strip()


# In the SGR form, in which tmux asks the viewer's terminal to report the mouse.
SGR_MOUSE = b"\x1b[?1006h"


def test_the_wheel_scrolls_back_through_a_read_only_terminal(tmux: Tmux, tmp_path: Path) -> None:
    printed = r"os.write(1, b''.join(b'line %d.\r\n' % n for n in range(1, 201)))"
    host = scrolling_session(tmux, tmp_path, printed)

    with read_only_terminal(host, tmp_path) as socket:
        receive_until(socket, b"line 200.", SGR_MOUSE)

        for _ in range(4):
            socket.send_bytes(WHEEL_UP)

        receive_until(socket, b"line 165.")  # long scrolled out of sight
        wait_until(lambda: scrolled_back(tmux) == "15")  # the first turn only enters copy mode

        # `q` would leave copy mode, and the arrows would move in it.
        for typed in (b"q", b"\x1b[A", b"1\r"):
            socket.send_bytes(typed)
        socket.send_bytes(WHEEL_UP)
        wait_until(lambda: scrolled_back(tmux) == "20")

        for _ in range(8):
            socket.send_bytes(WHEEL_DOWN)
        wait_until(lambda: not copy_mode(tmux))  # back at the bottom

    assert (tmux.claude.parent / "typed").read_bytes() == b""


def test_only_the_wheel_reaches_a_claude_that_takes_the_mouse_from_a_read_only_terminal(
    tmux: Tmux, tmp_path: Path
) -> None:
    taken = r"os.write(1, b'\x1b[?1049h\x1b[?1000h\x1b[?1006hfullscreen')"
    host = scrolling_session(tmux, tmp_path, taken)
    typed = tmux.claude.parent / "typed"
    click = b"\x1b[<0;5;5M\x1b[<0;5;5m"

    with read_only_terminal(host, tmp_path) as socket:
        receive_until(socket, b"fullscreen", SGR_MOUSE)

        for sent in (b"y\r", click, WHEEL_UP, b"\x03", WHEEL_DOWN):
            socket.send_bytes(sent)

        wait_until(lambda: typed.read_bytes().endswith(WHEEL_DOWN))
        assert typed.read_bytes() == WHEEL_UP + WHEEL_DOWN


@contextlib.contextmanager
def native_attach(command: str, columns: int, rows: int) -> Iterator[tuple[int, list[bytes]]]:
    """The user attaching with `command` in a terminal of their own: its end to type into, and
    what it has been shown so far.
    """
    ours, theirs = os.openpty()
    termios.tcsetwinsize(ours, (rows, columns))
    client = subprocess.Popen(
        ["setsid", "--ctty", "sh", "-c", f"exec {command}"],
        stdin=theirs,
        stdout=theirs,
        stderr=theirs,
        env={**os.environ, "TERM": "xterm-256color"},
    )
    os.close(theirs)
    shown: list[bytes] = []

    def drain() -> None:
        with contextlib.suppress(OSError):  # raised once the client has gone
            while output := os.read(ours, 65536):
                shown.append(output)

    reader = Thread(target=drain, daemon=True)
    reader.start()
    try:
        yield ours, shown
    finally:
        client.kill()
        client.wait(10)
        reader.join(10)
        os.close(ours)


def test_viewers_and_a_native_attach_share_a_session(tmux: Tmux, tmp_path: Path) -> None:
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"

    async def view() -> None:
        first = host.attach(1, 101, 31)
        await read_until(first, b"size 101x31")
        second = host.attach(1, 63, 17)
        await read_until(second, b"size 63x17")
        reading = [asyncio.create_task(read_to_the_end(viewer)) for viewer in (first, second)]

        with native_attach(host.attach_command(1), 90, 25) as (native, shown):
            await eventually(lambda: window_size(tmux) == "90x25")
            await eventually(lambda: b"size 90x25" in b"".join(shown))
            assert len(viewers(tmux)) == 3  # nobody was kicked off

            # The window takes the size of whoever was last active.
            await first.write(b"1")
            await eventually(lambda: window_size(tmux) == "101x31")
            await second.write(b"2")
            await eventually(lambda: window_size(tmux) == "63x17")
            os.write(native, b"3")
            await eventually(lambda: window_size(tmux) == "90x25")
            second.resize(70, 20)
            await second.write(b"4")
            await eventually(lambda: window_size(tmux) == "70x20")

            await eventually(lambda: typed.read_bytes() == b"1234")
            assert not any(task.done() for task in reading)
            await first.close()
            await second.close()
            await asyncio.gather(*reading)

            # The native client outlives the viewers.
            os.write(native, b"5")
            await eventually(lambda: typed.read_bytes() == b"12345")
            assert len(viewers(tmux)) == 1

    asyncio.run(view())

    assert live_ids(host) == [1]


def users_tmux(tmux: Tmux) -> dict[str, str]:
    """Everything of the user's that cdeck could change: the server's options, key bindings and
    hooks, and what is set on their session `mine`.
    """
    commands = {
        "server options": ("show-options", "-s"),
        "global options": ("show-options", "-g"),
        "global window options": ("show-window-options", "-g"),
        "global hooks": ("show-hooks", "-g"),
        "key bindings": ("list-keys",),
        "session options": ("show-options", "-t", "=mine:"),
        "window options": ("show-window-options", "-t", "=mine:"),
        "session hooks": ("show-hooks", "-t", "=mine:"),
    }
    results = {what: tmux.run(*command) for what, command in commands.items()}
    assert all(result.returncode == 0 for result in results.values())
    return {what: result.stdout for what, result in results.items()}


def test_the_users_tmux_settings_and_sessions_are_left_as_they_were(
    tmux: Tmux, tmp_path: Path
) -> None:
    tmux.claude.write_text(INTERACTIVE)
    tmux.config.write_text("set -g mouse off\nset -g status-right mine\n")
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0
    before = users_tmux(tmux)
    host = tmux.host()

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"colour")
        await viewer.close()

    host.launch(1, str(project_dir(tmp_path)), new())
    asyncio.run(view())

    assert users_tmux(tmux) == before
    # The status bar is the user's in a Session too.
    shown = tmux.run("show-options", "-Aqv", "-t", "=task-1:", "status-right")
    assert shown.stdout.strip() == "mine"


def with_a_session_of_the_users(tmux: Tmux) -> None:
    """A running server that moves clients on when their session ends, as a user's config may
    have it, and another session for them to be moved to.
    """
    tmux.run("new-session", "-d", "-s", "mine")  # first, as it starts the server
    tmux.run("set-option", "-g", "detach-on-destroy", "off")


def end_session(tmux: Tmux, host: TmuxSessionHost, how: str) -> None:
    if how == "stopped":
        host.stop(1)
    else:
        tmux.let_claude_exit()


@pytest.mark.parametrize("how", ["claude-exits", "stopped"])
def test_a_viewer_is_not_moved_to_another_session_when_its_session_ends(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    host = interactive_session(tmux, tmp_path)
    with_a_session_of_the_users(tmux)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")

        end_session(tmux, host, how)

        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())

    assert tmux.session_names() == ["mine"]
    assert viewers(tmux) == []


def own_option(tmux: Tmux, session: str) -> str:
    """The session's own `detach-on-destroy`, empty if it only has the server-wide one."""
    shown = tmux.run("show-options", "-qv", "-t", f"={session}:", "detach-on-destroy")
    assert shown.returncode == 0, shown.stderr
    return shown.stdout.strip()


def server_option(tmux: Tmux) -> str:
    return tmux.run("show-options", "-gv", "detach-on-destroy").stdout.strip()


def test_a_session_is_launched_with_detach_on_destroy_on_and_nothing_else_is_changed(
    tmux: Tmux, tmp_path: Path
) -> None:
    with_a_session_of_the_users(tmux)

    interactive_session(tmux, tmp_path)

    assert own_option(tmux, "task-1") == "on"
    assert (own_option(tmux, "mine"), server_option(tmux)) == ("", "off")


def test_a_session_launched_without_detach_on_destroy_has_it_once_a_viewer_joins(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = interactive_session(tmux, tmp_path)
    with_a_session_of_the_users(tmux)
    # As a Session launched before cdeck set it is.
    tmux.run("set-option", "-u", "-t", "=task-1:", "detach-on-destroy")

    async def view() -> None:
        viewer = tmux.host().attach(1, 80, 24)
        await read_until(viewer, b"size ")

        assert own_option(tmux, "task-1") == "on"
        assert (own_option(tmux, "mine"), server_option(tmux)) == ("", "off")

        host.stop(1)
        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())

    assert viewers(tmux) == []


def test_a_session_of_the_users_that_only_has_a_tasks_name_is_not_changed(tmux: Tmux) -> None:
    tmux.run("new-session", "-d", "-s", "task-1")

    async def view() -> None:
        viewer = tmux.host().attach(1, 80, 24)
        await eventually(lambda: viewers(tmux))
        await viewer.close()

    asyncio.run(view())

    assert own_option(tmux, "task-1") == ""


def test_a_viewer_cannot_be_attached_when_tmux_does_not_answer(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / "broken" / "tmux"
    broken.parent.mkdir()
    broken.write_text("#!/bin/sh\necho 'lost server' >&2\nexit 1\n")
    broken.chmod(0o755)

    # Only while attaching: the fixture's teardown needs tmux.
    with monkeypatch.context() as patch:
        patch.setenv("PATH", str(broken.parent))
        with pytest.raises(SessionHostError, match="lost server"):
            tmux.host().attach(1, 80, 24)

    assert child_processes() == []


def claude_pane(tmux: Tmux) -> str:
    """The id of the pane of Task 1's Claude Code, wherever it is; empty if it is gone."""
    panes = tmux.run("list-panes", "-a", "-F", "#{pane_id} #{@cdeck_claude}").stdout
    return "".join(line.split()[0] for line in panes.splitlines() if line.endswith(" 1"))


def move_claude(tmux: Tmux, to: str) -> None:
    """Rearrange the tmux session of Task 1 around Claude's pane, as the user might."""
    claude = claude_pane(tmux)
    split = ("split-window", "-d", "-t", claude, "sleep", "30")
    join = ("join-pane", "-d", "-s", claude, "-t", "=mine:")
    commands = {
        "alone": [],
        "beside a pane of the user's": [split],
        "beside a window of the user's": [("new-window", "-d", "-t", "=task-1:", "sleep", "30")],
        "in a window the user broke off": [
            split,
            ("break-pane", "-d", "-s", claude, "-t", "=task-1:"),
        ],
        "in a session of the user's": [split, join],
        "all that was left, moved to a session of the user's": [join],
    }
    for command in commands[to]:
        result = tmux.run(*command)
        assert result.returncode == 0, result.stderr


def launch_staying_session(tmux: Tmux, tmp_path: Path) -> None:
    """A Session for Task 2, with a `claude` of its own that stays."""
    claude = tmp_path / "staying-claude"
    claude.write_text("#!/bin/sh\nexec sleep 30\n")
    claude.chmod(0o755)
    tmux.host(claude_command=str(claude)).launch(2, str(tmp_path), new("Task: u"))


def assert_the_next_viewer_is_shown_no_error(tmux: Tmux) -> None:
    """Attach to Task 2's Session. tmux shows an error it kept from a command that no client
    ran to the next client to join, putting the pane into a mode that takes what is typed.
    """

    async def view() -> None:
        viewer = tmux.host().attach(2, 80, 24)
        await eventually(lambda: viewers(tmux))
        mode = tmux.run("display-message", "-p", "-t", "=task-2:", "#{pane_in_mode}")
        shown = tmux.run("capture-pane", "-p", "-M", "-t", "=task-2:").stdout.strip()
        assert mode.stdout.strip() == "0", shown
        await viewer.close()

    asyncio.run(view())


@pytest.mark.parametrize(
    "where",
    [
        "alone",
        "beside a pane of the user's",
        "beside a window of the user's",
        "in a window the user broke off",
        "in a session of the user's",
        "all that was left, moved to a session of the user's",
    ],
)
@pytest.mark.parametrize("how", ["claude-exits", "stopped", "kill-pane", "kill-window"])
def test_a_session_closing_leaves_no_error_for_the_next_viewer(
    tmux: Tmux,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    where: str,
) -> None:
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0
    # Launched first: tmux runs some hooks as if for the newest session, so this way those
    # of the Session that ends are run.
    launch_staying_session(tmux, tmp_path)
    host = interactive_session(tmux, tmp_path)
    move_claude(tmux, where)
    claude = claude_pane(tmux)
    moved_away = "session of the user's" in where

    if how == "claude-exits":
        tmux.let_claude_exit()
    elif how == "stopped":
        host.stop(1)
    else:
        # As typed in a pane of the user's in the Session, if there is one: tmux runs the
        # hook for a `kill-pane` only when it is given from the Session itself.
        panes = tmux.run("list-panes", "-a", "-F", "#{session_name} #{pane_id}").stdout
        for session, pane in map(str.split, panes.splitlines()):
            if session == "task-1" and pane != claude:
                monkeypatch.setenv("TMUX_PANE", pane)
        result = tmux.run(how, "-t", claude)
        assert (result.returncode, result.stderr) == (0, "")

    # Claude's pane goes, except when a Stop leaves it where the user moved it.
    if not (how == "stopped" and moved_away):
        wait_until(lambda: claude_pane(tmux) == "")
    if how in ("claude-exits", "stopped"):
        wait_until(lambda: "task-1" not in tmux.session_names())

    assert_the_next_viewer_is_shown_no_error(tmux)


@pytest.mark.parametrize("split", [False, True], ids=["alone", "beside-a-pane-of-the-users"])
def test_a_failed_launch_leaves_no_error_for_the_next_viewer(
    tmux: Tmux, tmp_path: Path, split: bool
) -> None:
    launch_staying_session(tmux, tmp_path)
    claude = exiting_claude(tmp_path, "sleep 0.5; exit 1")
    host = tmux.host(claude_command=claude, watch_seconds=10)

    def add_a_pane() -> None:
        if split:
            added = tmux.run("split-window", "-d", "-t", "=task-1:", "sleep", "30")
            assert added.returncode == 0

    with pytest.raises(SessionHostError, match="exited with status 1"):
        host.launch(1, str(tmp_path), new(), on_open=add_a_pane)

    assert_the_next_viewer_is_shown_no_error(tmux)
