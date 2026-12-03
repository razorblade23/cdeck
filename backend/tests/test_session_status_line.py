"""The status line command a Session is launched with: running the user's own in its place, and
combining cdeck's settings with a `--settings` of the user's.

The stand-in `claude` runs the commands it was given through `--settings`, in a real tmux on a
private socket.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from git_repository import GitRepositories, git
from hook_events import SILENT_SUCCESS, StandIn, prompt_submitted
from test_session_usage import figures, reported
from test_sync_timer import wait_until
from tmux_server import Tmux, new, project_dir

from cdeck.session_host import ResumedConversation, SessionHostError

REPORT = reported(8)


def write_settings(path: Path, content: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def status_line(command: str, **options: Any) -> dict[str, Any]:
    return {"statusLine": {"type": "command", "command": command, **options}}


def says(word: str, **options: Any) -> dict[str, Any]:
    return status_line(f"echo {word}", **options)


@pytest.fixture
def user_settings(tmp_path: Path) -> Path:
    """The user's settings file, in the `CLAUDE_CONFIG_DIR` the `tmux` fixture sets."""
    return tmp_path / "claude-config" / "settings.json"


def launched(tmux: Tmux, directory: Path, claude_args: str = "") -> StandIn:
    tmux.host(claude_args=claude_args).launch(1, str(directory), new())
    return StandIn(directory)


def shown(session: StandIn) -> str:
    outcome = session.status_line(REPORT)
    assert (outcome["status"], outcome["stderr"]) == (0, "")
    return outcome["stdout"].strip()


def test_the_users_status_line_gets_the_same_input_and_environment(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    given, environment = tmp_path / "given", tmp_path / "environment"
    command = f'cat > {given}; echo "$COLUMNS $LINES $LC_ALL ${{LC_CTYPE-unset}}" > {environment}'
    write_settings(user_settings, status_line(command))
    session = launched(tmux, project_dir(tmp_path))
    report = '{"context_window": null,\n "x": "é"}\n\n'

    session.status_line(report, COLUMNS="123", LINES="45", LC_ALL="C", LC_CTYPE="")

    assert given.read_text() == report
    assert environment.read_text() == "123 45 C \n"


def test_the_users_output_and_exit_status_reach_claude_unchanged(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    command = "printf '\\033[31mred\\033[0m\\n  two  '; echo why >&2; exit 3"
    write_settings(user_settings, status_line(command))
    session = launched(tmux, project_dir(tmp_path))

    outcome = session.status_line(REPORT)

    assert outcome == {"status": 3, "stdout": "\x1b[31mred\x1b[0m\n  two  ", "stderr": "why\n"}


def test_a_report_is_recorded_before_the_users_status_line_runs(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    recorded = tmp_path / "recorded"
    command = f"tmux -L {tmux.socket} show-options -pv -t =task-1: @cdeck_usage > {recorded}"
    write_settings(user_settings, status_line(command))
    session = launched(tmux, project_dir(tmp_path))

    session.status_line(REPORT)

    assert json.loads(recorded.read_text())["context"] == 8


@pytest.mark.parametrize("data", ["not JSON", ""])
def test_the_users_status_line_runs_even_if_the_report_cannot_be_recorded(
    tmux: Tmux, tmp_path: Path, user_settings: Path, data: str
) -> None:
    write_settings(user_settings, says("mine"))
    session = launched(tmux, project_dir(tmp_path))

    assert session.status_line(data)["stdout"] == "mine\n"
    assert session.status_line(REPORT, TMUX="/nowhere/socket,1,0")["stdout"] == "mine\n"


def test_the_status_line_takes_the_users_other_options(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    write_settings(user_settings, says("mine", padding=2, refreshInterval=5))
    launched(tmux, project_dir(tmp_path))

    setting = tmux.settings()["statusLine"]

    assert (setting["type"], setting["padding"], setting["refreshInterval"]) == ("command", 2, 5)
    assert "mine" not in setting["command"]


@pytest.mark.parametrize(
    "option",
    [{"padding": "2"}, {"refreshInterval": 0}, {"hideVimModeIndicator": "yes"}],
    ids=["padding", "refresh-interval", "vim-indicator"],
)
def test_an_option_claude_code_would_refuse_passes_the_whole_file_over(
    tmux: Tmux, tmp_path: Path, user_settings: Path, option: dict[str, Any]
) -> None:
    directory = project_dir(tmp_path)
    write_settings(user_settings, says("user"))
    write_settings(directory / ".claude" / "settings.json", says("project", **option))

    session = launched(tmux, directory)

    assert shown(session) == "user"
    assert set(tmux.settings()["statusLine"]) == {"type", "command"}


def test_the_options_come_from_the_config_directory_claude_gets_from_tmux(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    other = tmp_path / "other-config"
    write_settings(user_settings, says("cdecks", padding=1))
    write_settings(other / "settings.json", says("servers", padding=7))
    tmux.run("new-session", "-d", "-s", "mine", "sleep 60")
    tmux.run("set-environment", "-g", "CLAUDE_CONFIG_DIR", str(other))

    session = launched(tmux, project_dir(tmp_path))

    assert tmux.settings()["statusLine"]["padding"] == 7
    assert shown(session) == "servers"


def test_with_no_status_line_of_the_users_nothing_is_printed(tmux: Tmux, tmp_path: Path) -> None:
    session = launched(tmux, project_dir(tmp_path))

    assert session.status_line(REPORT) == SILENT_SUCCESS
    assert set(tmux.settings()["statusLine"]) == {"type", "command"}


def test_edits_to_the_users_status_line_apply_to_a_running_session(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    session = launched(tmux, project_dir(tmp_path))
    assert shown(session) == ""

    write_settings(user_settings, says("first"))
    assert shown(session) == "first"

    write_settings(user_settings, says("second"))
    assert shown(session) == "second"


def test_a_projects_settings_come_before_the_users_and_local_ones_before_those(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    directory = project_dir(tmp_path)
    session = launched(tmux, directory)
    write_settings(user_settings, says("user"))
    assert shown(session) == "user"

    write_settings(directory / ".claude" / "settings.json", says("project"))
    assert shown(session) == "project"

    write_settings(directory / ".claude" / "settings.local.json", says("local"))
    assert shown(session) == "local"


@pytest.mark.parametrize(
    "broken",
    [
        "{oops",
        "[]",
        {"permissions": {}},
        {"statusLine": None},
        {"statusLine": {"type": "command"}},
        {"statusLine": "echo no"},
    ],
    ids=["malformed", "not-object", "no-status-line", "null", "no-command", "not-a-setting"],
)
def test_a_settings_file_without_a_usable_status_line_is_passed_over(
    tmux: Tmux, tmp_path: Path, user_settings: Path, broken: object
) -> None:
    directory = project_dir(tmp_path)
    write_settings(user_settings, says("user"))
    write_settings(directory / ".claude" / "settings.local.json", broken)

    assert shown(launched(tmux, directory)) == "user"


def test_settings_above_the_working_directory_are_not_the_projects(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    directory = project_dir(tmp_path)
    write_settings(user_settings, says("user"))
    write_settings(directory / ".claude" / "settings.json", says("above"))
    (directory / "sub").mkdir()

    assert shown(launched(tmux, directory / "sub")) == "user"


def test_a_worktree_takes_the_local_settings_of_the_main_checkout_over_its_own(
    tmux: Tmux, tmp_path: Path
) -> None:
    main = tmp_path / "main"
    GitRepositories().make_repository(main)
    worktree = tmp_path / "worktree"
    git(main, "worktree", "add", "--quiet", str(worktree))
    session = launched(tmux, worktree)
    write_settings(worktree / ".claude" / "settings.json", says("project"))
    write_settings(worktree / ".claude" / "settings.local.json", says("own"))
    assert shown(session) == "own"

    write_settings(main / ".claude" / "settings.local.json", says("main"))

    assert shown(session) == "main"


def test_a_subdirectory_of_a_repository_takes_the_local_settings_at_its_top(
    tmux: Tmux, tmp_path: Path
) -> None:
    main = tmp_path / "main"
    GitRepositories().make_repository(main)
    (main / "sub").mkdir()
    write_settings(main / ".claude" / "settings.local.json", says("top"))

    assert shown(launched(tmux, main / "sub")) == "top"


def test_only_the_setting_sources_claude_is_told_to_load_are_looked_at(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    directory = project_dir(tmp_path)
    write_settings(user_settings, says("user"))
    write_settings(directory / ".claude" / "settings.json", says("project"))

    assert shown(launched(tmux, directory, "--setting-sources user,local")) == "user"


@pytest.mark.parametrize("form", ["inline", "file", "joined"])
def test_a_settings_argument_of_the_users_is_combined_with_cdecks(
    tmux: Tmux, tmp_path: Path, user_settings: Path, form: str
) -> None:
    directory = project_dir(tmp_path)
    marker = tmp_path / "users-hook"
    theirs = {
        "model": "opus",
        "hooks": {
            "UserPromptSubmit": [{"hooks": [hook(f"touch {marker}")]}],
            "PreToolUse": [{"hooks": [hook("true")]}],
        },
        **says("flag", padding=1),
    }
    if form == "inline":
        args = f"--settings '{json.dumps(theirs)}'"
    else:
        write_settings(directory / "mine.json", theirs)
        args = "--settings mine.json" if form == "file" else "--settings=mine.json"
    write_settings(user_settings, says("user"))
    write_settings(directory / ".claude" / "settings.local.json", says("local"))
    tmux.host(claude_args=f"--verbose {args}").launch(1, str(directory), new())
    session = StandIn(directory)

    settings = tmux.settings()
    assert tmux.record()["argv"][-1] == "--verbose"
    assert not any("--settings" in word for word in tmux.record()["argv"])
    assert settings["model"] == "opus"
    assert "PreToolUse" in settings["hooks"]
    assert settings["statusLine"]["padding"] == 1
    assert shown(session) == "flag"
    wait_until(session.send(prompt_submitted()).exists)
    assert marker.exists()  # their hook ran, as did cdeck's
    [live] = tmux.host().live_sessions()
    assert live.reported is not None and figures(live.usage)[0] == 8


def hook(command: str) -> dict[str, Any]:
    return {"type": "command", "command": command, "timeout": 5}


@pytest.mark.parametrize(
    "content",
    [None, "{oops", "[]", '{"hooks": 3}', '{"hooks": {"Stop": {}}}'],
    ids=["missing", "malformed", "not-object", "odd-hooks", "odd-event"],
)
def test_a_settings_argument_that_cannot_be_added_to_fails_the_launch(
    tmux: Tmux, tmp_path: Path, content: str | None
) -> None:
    directory = project_dir(tmp_path)
    if content is not None:
        write_settings(directory / "mine.json", content)

    with pytest.raises(SessionHostError, match="--settings"):
        tmux.host(claude_args="--settings mine.json").launch(1, str(directory), new())

    assert tmux.session_names() == []


def test_a_resumed_conversation_gets_the_status_line_too(
    tmux: Tmux, tmp_path: Path, user_settings: Path
) -> None:
    write_settings(user_settings, says("mine"))
    directory = project_dir(tmp_path)
    tmux.host().launch(1, str(directory), ResumedConversation("abc"))

    assert shown(StandIn(directory)) == "mine"


def test_settings_combined_from_a_file_are_kept_where_only_the_user_can_read_them(
    tmux: Tmux, tmp_path: Path
) -> None:
    directory = project_dir(tmp_path)
    write_settings(directory / "mine.json", {"env": {"TOKEN": "secret"}})

    launched(tmux, directory, "--settings mine.json")

    tmux.record()
    [saved] = saved_settings(tmux)
    assert saved.stat().st_mode & 0o777 == 0o600
    assert tmux.settings()["env"] == {"TOKEN": "secret"}
    assert "secret" not in (tmux.claude.parent / "record.json").read_text()


def saved_settings(tmux: Tmux) -> list[Path]:
    return sorted((tmux.exchange_dir.parent / "settings").iterdir())


def test_the_combined_settings_of_ended_sessions_are_removed_by_a_later_launch(
    tmux: Tmux, tmp_path: Path
) -> None:
    directory = project_dir(tmp_path)
    write_settings(directory / "mine.json", {})
    host = tmux.host(claude_args="--settings mine.json")
    host.launch(1, str(directory), new())
    [ended] = saved_settings(tmux)
    host.launch(2, str(directory), new())
    live = set(saved_settings(tmux)) - {ended}
    host.stop(1)
    for path in saved_settings(tmux):
        os.utime(path, (0, 0))  # long since written

    host.launch(3, str(directory), new())

    left = set(saved_settings(tmux))
    assert ended not in left
    assert live < left and len(left) == 2
