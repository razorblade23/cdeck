"""The real tmux Session host with an Agent adapter other than Claude Code's, in a real tmux on a
private socket: the host itself needs to know nothing of Claude Code.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_launcher import FakeLauncher
from helpers import live_ids
from test_sync_timer import wait_until
from tmux_server import Tmux, project_dir

from cdeck.session_host import (
    LimitUse,
    NewConversation,
    ReportedState,
    SessionHostError,
    TmuxSessionHost,
    Usage,
)


def host_of(tmux: Tmux, launcher: FakeLauncher, watch_seconds: float = 0.2) -> TmuxSessionHost:
    return TmuxSessionHost(
        launcher,
        socket_name=tmux.socket,
        config_file=str(tmux.config),
        watch_seconds=watch_seconds,
        exchange_dir=tmux.exchange_dir,
    )


def test_another_agent_is_launched_reports_and_is_stopped(tmux: Tmux, tmp_path: Path) -> None:
    launcher = FakeLauncher(tmp_path)
    host = host_of(tmux, launcher)
    directory = project_dir(tmp_path)

    host.launch(1, str(directory), NewConversation("chat:1", "Task: t"))

    wait_until(launcher.record.exists)
    assert launcher.read_record() == {
        "cwd": str(directory),
        "greeting": "hello",
        "settings": "stand-in settings",
        "conversation": "chat:1",
        "prompt": ["Task: t"],
    }
    [live] = host.live_sessions()
    assert live.task_id == 1
    assert live.reported == ReportedState("ready", datetime.fromtimestamp(1900000000, UTC))
    assert live.conversation_id == "chat:1"
    limit = LimitUse(
        7, datetime.fromtimestamp(2000000000, UTC), datetime.fromtimestamp(1900000000, UTC)
    )
    assert live.usage == Usage(42, limit, None, "Stand-in 1")

    host.stop(1)

    assert live_ids(host) == []
    [exchange] = host.ended_exchanges()
    assert (exchange.task_id, exchange.prompt, exchange.reply) == (1, "Task: t", "stand-in reply")


@pytest.mark.parametrize("model", ["stand-in-small", None])
def test_a_session_runs_with_and_reports_the_model_it_was_launched_with(
    tmux: Tmux, tmp_path: Path, model: str | None
) -> None:
    launcher = FakeLauncher(tmp_path)
    host = host_of(tmux, launcher)

    host.launch(1, str(project_dir(tmp_path)), NewConversation("chat:1", "Task: t"), model=model)

    assert launcher.models_launched == [model]
    [live] = host.live_sessions()
    assert live.model == model


def test_an_early_exit_names_the_agent(tmux: Tmux, tmp_path: Path) -> None:
    launcher = FakeLauncher(tmp_path, program="raise SystemExit(3)")
    host = host_of(tmux, launcher, watch_seconds=10)

    with pytest.raises(SessionHostError) as failed:
        host.launch(1, str(project_dir(tmp_path)), NewConversation("chat:1", "Task: t"))

    assert str(failed.value) == "Stand-in Agent exited with status 3 right after starting."
    assert tmux.session_names() == []


def test_a_stop_during_the_launch_names_the_agent(tmux: Tmux, tmp_path: Path) -> None:
    host = host_of(tmux, FakeLauncher(tmp_path), watch_seconds=10)

    with pytest.raises(SessionHostError) as failed:
        host.launch(
            1,
            str(project_dir(tmp_path)),
            NewConversation("chat:1", "Task: t"),
            on_open=lambda: host.stop(1),
        )

    assert str(failed.value) == "The Session was stopped while Stand-in Agent was starting."


def test_a_launch_runs_the_launcher_of_the_agent_it_names(tmux: Tmux, tmp_path: Path) -> None:
    default, other = FakeLauncher(tmp_path / "default"), FakeLauncher(tmp_path / "other")
    for directory in ("default", "other"):
        (tmp_path / directory).mkdir()
    host = TmuxSessionHost(
        default,
        launchers={"other": other},
        socket_name=tmux.socket,
        config_file=str(tmux.config),
        watch_seconds=0.2,
        exchange_dir=tmux.exchange_dir,
    )

    host.launch(1, str(project_dir(tmp_path)), NewConversation("chat:1", "Task: t"), agent="other")

    wait_until(other.record.exists)
    assert not default.record.exists()
    host.stop(1)


def test_a_launch_naming_an_agent_with_no_launcher_is_refused_not_run_by_the_default(
    tmux: Tmux, tmp_path: Path
) -> None:
    default = FakeLauncher(tmp_path / "default")
    (tmp_path / "default").mkdir()
    host = TmuxSessionHost(
        default,
        socket_name=tmux.socket,
        config_file=str(tmux.config),
        watch_seconds=0.2,
        exchange_dir=tmux.exchange_dir,
    )

    with pytest.raises(SessionHostError, match="no launcher for the Agent 'nope'"):
        host.launch(
            1, str(project_dir(tmp_path)), NewConversation("chat:1", "Task: t"), agent="nope"
        )

    assert not default.record.exists()
