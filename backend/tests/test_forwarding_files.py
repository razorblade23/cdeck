"""A Session that was running while cdeck was upgraded: its Claude Code still runs the hook and
status line commands it was launched with, which name the programs where they used to be.

The commands and tmux options here are spelled out as an earlier version gave them, and the
stand-in `claude` runs them in a real tmux on a private socket.
"""

import json
import os
import shlex
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from hook_events import SILENT_SUCCESS, StandIn, prompt_submitted, session_start, turn_ended
from test_session_usage import A_WEEK_ON, limit, reported
from tmux_server import CONVERSATION_ID, Tmux, project_dir

import cdeck
from cdeck.session_host import LimitUse

PACKAGE = os.path.dirname(os.path.abspath(cdeck.__file__))
KEY = "0123456789abcdef0123456789abcdef"


def earlier_command(program: str, *args: str) -> str:
    run = [sys.executable, "-I", "-S", os.path.join(PACKAGE, program), shutil.which("tmux")]
    return shlex.join([*run, *args])


def running_since_before_the_upgrade(tmux: Tmux, directory: Path) -> StandIn:
    """The Session of Task 1, as an earlier version of cdeck launched it."""
    hook_command = earlier_command(
        "session_hook.py", str(tmux.exchange_dir), KEY, "1", str(time.time())
    )
    status_line = earlier_command(
        "session_status_line.py", str(directory), "user,project,local", ""
    )
    hook = {"type": "command", "command": f"{hook_command} >/dev/null 2>&1 || :", "timeout": 5}
    settings = {
        "hooks": {
            name: [{"hooks": [hook]}] for name in ("SessionStart", "UserPromptSubmit", "Stop")
        },
        "statusLine": {"type": "command", "command": f"exec {status_line}"},
    }
    opened = tmux.run(
        *("new-session", "-d", "-s", "task-1", "-c", str(directory), "--"),
        *(str(tmux.claude), "--settings", json.dumps(settings)),
        *(";", "set-option", "-p", "-t", "=task-1:", "@cdeck_claude", "1"),
        *(";", "set-option", "-p", "-t", "=task-1:", "@cdeck_key", KEY),
    )
    assert opened.returncode == 0, opened.stderr
    tmux.record()  # it is running
    return StandIn(directory)


def test_a_session_running_during_an_upgrade_still_reports_its_state_and_exchanges(
    tmux: Tmux, tmp_path: Path
) -> None:
    session = running_since_before_the_upgrade(tmux, project_dir(tmp_path))
    host = tmux.host()

    session.report(session_start(), prompt_submitted("one"))

    [live] = host.live_sessions()
    assert live.reported is not None and live.reported.state == "working"
    assert live.conversation_id == CONVERSATION_ID

    session.report(turn_ended(last_assistant_message="first"))

    [live] = host.live_sessions()
    assert live.reported is not None and live.reported.state == "ready"
    assert list(host.ended_exchanges()) == []

    host.stop(1)

    [exchange] = host.ended_exchanges()
    assert (exchange.task_id, exchange.prompt, exchange.reply) == (1, "one", "first")


def test_a_session_running_during_an_upgrade_still_reports_usage_and_runs_the_users_status_line(
    tmux: Tmux, tmp_path: Path
) -> None:
    user_settings = tmp_path / "claude-config" / "settings.json"
    user_settings.parent.mkdir()
    users = {"type": "command", "command": "cat; echo; echo mine"}
    user_settings.write_text(json.dumps({"statusLine": users}))
    session = running_since_before_the_upgrade(tmux, project_dir(tmp_path))
    report = reported(8, seven_day=limit(20, A_WEEK_ON))

    outcome = session.status_line(report)

    assert outcome == {**SILENT_SUCCESS, "stdout": f"{json.dumps(report)}\nmine\n"}
    [live] = tmux.host().live_sessions()
    assert live.usage is not None
    assert live.usage.context_percentage == 8
    assert live.usage.five_hour is None
    week = live.usage.seven_day
    assert week is not None
    assert week == LimitUse(20, datetime.fromtimestamp(A_WEEK_ON, UTC), week.reported_at)
