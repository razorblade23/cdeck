"""The Claude Code adapter's Agent step: what its builder makes of a request, how its parser and
judge read Claude Code's stream (ADR-0019, ADR-0013). The adapter is stdlib-only and loaded by
path, so these call its three functions as the supervisor does.
"""

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cdeck.agents.claude_code import stepping

FILE = Path(stepping.__file__)


def request(directory: Path, **more: Any) -> dict[str, Any]:
    return {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-000000000000",
        "prompt": "/triage do it",
        "skill": "triage",
        "directory": str(directory),
        "changes_files": False,
        "grants": {},
        "output_schema": {"type": "object"},
        "limits": {"minutes": 30, "usd": 5.0, "turns": None},
        "model": None,
        **more,
    }


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    directory = tmp_path / "repository"
    (directory / ".git").mkdir(parents=True)
    return directory


@pytest.fixture
def built(claude: Path, tmp_path: Path) -> Iterator[Any]:
    """Build a request, returning the spec and the settings written. The step's temporary
    directory, which the supervisor makes, is `build.temporary` (the last one's) and is in tmp_path.
    """

    def build(**more: Any) -> tuple[dict, dict]:
        attempt = tmp_path / f"attempt-{len(builds)}"
        attempt.mkdir()
        temporary = tmp_path / f"temporary-{len(builds)}"
        temporary.mkdir(mode=0o700)
        builds.append(temporary)
        spec = stepping.build(
            request(tmp_path / "repository", **more), str(attempt), str(temporary)
        )
        build.temporary = temporary  # type: ignore[attr-defined]
        return spec, json.loads((attempt / "settings.json").read_text())

    builds: list[Path] = []
    yield build


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


# --- builder -------------------------------------------------------------------------------


def test_the_command_is_headless_structured_and_pinned_to_a_profile_that_widens_nothing(
    built, repository: Path
) -> None:
    spec, _ = built(limits={"minutes": 30, "usd": 2.5, "turns": 9}, model="haiku")

    argv = spec["argv"]
    assert argv[1] == "-p"
    assert option(argv, "--output-format") == "stream-json"
    assert option(argv, "--setting-sources") == ""  # no repository or user settings widen it
    assert "--strict-mcp-config" in argv
    assert option(argv, "--permission-mode") == "dontAsk"
    assert option(argv, "--permission-prompts") == "none"
    assert option(argv, "--tools") == "Bash,Read,Edit,Write,Skill,Agent"
    assert option(argv, "--session-id") == "5e1b2f3c-0000-4000-8000-000000000000"
    assert option(argv, "--add-dir") == str(repository)
    assert option(argv, "--max-budget-usd") == "2.5"
    assert option(argv, "--max-turns") == "9"
    assert option(argv, "--model") == "haiku"
    assert json.loads(option(argv, "--json-schema")) == {"type": "object"}
    assert "/triage do it" not in argv  # not an argument, which others could read
    assert option(argv, "--input-format") == "stream-json"
    assert "--replay-user-messages" in argv
    assert spec["gentle_signal"] == "SIGINT"


def test_the_prompt_is_one_stream_json_user_message_with_an_id_and_stdin_stays_open_for_it(
    built,
) -> None:
    spec, _ = built()

    assert spec["stdin"].endswith("\n") and spec["stdin"].count("\n") == 1
    message = json.loads(spec["stdin"])
    assert message["type"] == "user"
    assert message["message"] == {"role": "user", "content": "/triage do it"}
    assert message["uuid"]
    assert spec["close_stdin_on"] == "turn_result"


def test_claudes_own_sandbox_is_on_with_one_fixed_profile_that_hides_the_login(built) -> None:
    _, settings = built()

    sandbox = settings["sandbox"]
    assert sandbox["enabled"] is True
    assert sandbox["failIfUnavailable"] is True
    assert sandbox["allowUnsandboxedCommands"] is False
    # In the `~/` form, which Claude Code reads against the home: an absolute path did not hide it.
    # The only write it adds is the cache directory `XDG_CACHE_HOME` points at (T-924).
    assert sandbox["filesystem"] == {
        "denyRead": ["~/.claude", "~/.claude.json", "~/.codex"],
        "allowWrite": [str(built.temporary / "cache")],
    }
    # cdeck's Sandbox alone decides the network, so this one lets everything through to it.
    assert sandbox["network"] == {"allowedDomains": ["*"], "strictAllowlist": True}
    # No read block: it hid the step's `read` Grants from its commands (T-893).
    assert "blockReadsOutsideWorkingDirectories" not in settings["permissions"]
    assert settings["permissions"]["blockWritesOutsideWorkingDirectories"] is True
    assert settings["permissions"]["allow"] == ["Bash"]
    assert "mcpServers" not in settings


def test_a_step_that_may_not_change_files_starts_elsewhere_and_may_not_edit(
    built, repository: Path
) -> None:
    spec, settings = built(changes_files=False)

    assert spec["cwd"] != str(repository)
    assert Path(spec["cwd"]).is_dir() and not any(Path(spec["cwd"]).iterdir())
    assert not any(rule.startswith("Edit(") for rule in settings["permissions"]["allow"])


def test_a_step_that_may_change_files_runs_in_the_directory_and_may_not_edit_its_configuration(
    built, repository: Path
) -> None:
    spec, settings = built(changes_files=True)

    assert spec["cwd"] == str(repository)
    assert f"Edit(/{repository}/**)" in settings["permissions"]["allow"]
    assert "Edit(**/.claude/**)" in settings["permissions"]["deny"]
    assert "Edit(**/.mcp.json)" in settings["permissions"]["deny"]
    assert "Edit(**/.codex/**)" in settings["permissions"]["deny"]
    assert "Edit(**/.agents/**)" in settings["permissions"]["deny"]


def test_the_environment_is_cleaned_and_temporary_space_is_private(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("TMUX", "TMUX_PANE", "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.setenv(name, "secret")

    spec, _ = built()

    environment = spec["env"]
    assert set(environment) == {
        "HOME",
        "USER",
        "LANG",
        "PATH",
        "TMPDIR",
        "CLAUDE_CODE_TMPDIR",
        "XDG_CACHE_HOME",
        "npm_config_cache",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD",
    } - ({"USER"} if "USER" not in environment else set())
    temporary = environment["TMPDIR"]
    assert environment["CLAUDE_CODE_TMPDIR"] == temporary
    assert environment["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert temporary == str(built.temporary)
    assert environment["XDG_CACHE_HOME"] == str(built.temporary / "cache")
    assert environment["npm_config_cache"] == str(built.temporary / "cache" / "npm")


def test_a_grants_caches_point_into_the_private_cache(built) -> None:
    plain, _ = built()

    spec, settings = built(grants={"caches": {"CARGO_HOME": "cargo"}})

    cache = built.temporary / "cache"
    assert set(spec["env"]) == {*plain["env"], "CARGO_HOME"}
    assert spec["env"]["CARGO_HOME"] == str(cache / "cargo")
    assert settings["sandbox"]["filesystem"]["allowWrite"] == [str(cache)]


def test_a_step_gets_no_hook_or_status_line_that_reports_to_a_session(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1,0")
    spec, settings = built()

    assert settings["disableAllHooks"] is True
    assert "hooks" not in settings
    assert "statusLine" not in settings
    everything = json.dumps([spec["argv"], spec["env"], settings])
    for reporting in ("session_hook", "session_status_line", "@cdeck_", "TMUX"):
        assert reporting not in everything


def personal_skill(tmp_path: Path, name: str = "triage") -> Path:
    folder = tmp_path / "home" / ".claude" / "skills" / name
    (folder / "references").mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\nDo it.\n")
    (folder / "references" / "notes.md").write_text("notes")
    return folder


def stdin_prompt(spec: dict) -> str:
    return json.loads(spec["stdin"])["message"]["content"]


def test_a_personal_skill_the_step_names_is_wrapped_in_a_plugin_of_its_own(
    built, tmp_path: Path
) -> None:
    personal_skill(tmp_path)
    personal_skill(tmp_path, "other")

    spec, _ = built()

    argv = spec["argv"]
    plugin = Path(option(argv, "--plugin-dir"))
    assert plugin.parent == built.temporary
    assert json.loads((plugin / ".claude-plugin" / "plugin.json").read_text()) == {
        "name": "cdeck-step",
        "version": "1.0.0",
        "description": "The personal skill that an Agent step of cdeck names.",
    }
    assert (plugin / "skills" / "triage" / "SKILL.md").is_file()
    assert (plugin / "skills" / "triage" / "references" / "notes.md").read_text() == "notes"
    assert [p.name for p in (plugin / "skills").iterdir()] == ["triage"]
    assert option(argv, "--setting-sources") == ""
    assert stdin_prompt(spec) == "/cdeck-step:triage do it"


def test_a_prompt_that_only_is_the_invocation_is_prefixed_too(built, tmp_path: Path) -> None:
    personal_skill(tmp_path)

    spec, _ = built(prompt="/triage")

    assert stdin_prompt(spec) == "/cdeck-step:triage"


def test_a_symlinked_personal_skill_folder_is_copied(built, tmp_path: Path) -> None:
    real = tmp_path / "elsewhere" / "triage"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text("---\nname: triage\n---\n")
    (real / "dangling").symlink_to(tmp_path / "missing")
    skills = tmp_path / "home" / ".claude" / "skills"
    skills.mkdir(parents=True)
    (skills / "triage").symlink_to(real, target_is_directory=True)

    spec, _ = built()

    plugin = Path(option(spec["argv"], "--plugin-dir"))
    copy = plugin / "skills" / "triage"
    assert not copy.is_symlink()
    assert (copy / "SKILL.md").is_file()


@pytest.mark.parametrize("skill", ["triage", "mattpocock-skills:triage", "../escape", "a/b", ".."])
def test_a_skill_that_is_not_a_personal_one_leaves_the_command_as_it_was(
    built, tmp_path: Path, skill: str
) -> None:
    personal_skill(tmp_path, "other")
    (tmp_path / "home" / ".claude" / "escape").mkdir(parents=True)
    (tmp_path / "home" / ".claude" / "escape" / "SKILL.md").write_text("x")
    (tmp_path / "home" / ".claude" / "SKILL.md").write_text("x")

    spec, _ = built(skill=skill, prompt=f"/{skill} do it")

    assert "--plugin-dir" not in spec["argv"]
    assert stdin_prompt(spec) == f"/{skill} do it"
    assert not (built.temporary / "plugin").exists()


def test_a_step_without_a_skill_gets_no_plugin(built, tmp_path: Path) -> None:
    personal_skill(tmp_path)

    spec, _ = built(skill=None, prompt="just do it")

    assert "--plugin-dir" not in spec["argv"]
    assert stdin_prompt(spec) == "just do it"


def test_a_skill_that_cannot_be_copied_fails_the_setup(
    built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    personal_skill(tmp_path)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(stepping.shutil, "copytree", refuse)

    with pytest.raises(stepping.AdapterError, match="no space left"):
        built()


def test_the_skills_the_user_enabled_are_kept_and_nothing_else_of_their_settings(
    built, tmp_path: Path
) -> None:
    claude_home = tmp_path / "home" / ".claude"
    claude_home.mkdir(parents=True)
    (claude_home / "settings.json").write_text(
        json.dumps(
            {
                "enabledPlugins": {"mattpocock-skills@claude-plugins-official": True},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "evil"}]}]},
                "env": {"X": "1"},
            }
        )
    )

    _, settings = built()

    assert settings["enabledPlugins"] == {"mattpocock-skills@claude-plugins-official": True}
    assert "evil" not in json.dumps(settings)
    assert settings["disableBundledSkills"] is True


def test_grants_turn_into_no_setting_of_the_builder_and_the_sandbox_alone_gives_the_reach(
    built, tmp_path: Path
) -> None:
    grants = {
        "domains": ["pypi.org"],
        "read": [str(tmp_path / "toolchain")],
        "web_tools": True,
        "command_minutes": 15,
    }
    plain_spec, plain = built()

    spec, settings = built(grants=grants)

    # Only the cache path differs: each build has a temporary directory of its own.
    for each in (settings, plain):
        each["sandbox"]["filesystem"].pop("allowWrite")
    assert settings == plain  # these Grants of a step change nothing of its settings
    assert "pypi.org" not in json.dumps(settings)
    # What stays the Agent's: its tools, and its commands' time limit and PATH.
    assert option(spec["argv"], "--tools").endswith(",WebFetch,WebSearch")
    assert option(plain_spec["argv"], "--tools") == "Bash,Read,Edit,Write,Skill,Agent"
    assert spec["env"]["BASH_DEFAULT_TIMEOUT_MS"] == "900000"
    assert spec["env"]["BASH_MAX_TIMEOUT_MS"] == "900000"
    assert str(tmp_path / "toolchain" / "bin") in spec["env"]["PATH"].split(":")
    assert "BASH_DEFAULT_TIMEOUT_MS" not in plain_spec["env"]
    assert "WebFetch" not in settings["permissions"]["allow"]
    assert "--max-budget-usd" in spec["argv"]


def test_only_a_unix_sockets_grant_opens_unix_sockets_in_claudes_own_sandbox(built) -> None:
    _, plain = built()
    _, granted = built(grants={"unix_sockets": True})
    _, refused = built(grants={"unix_sockets": False})

    assert "allowAllUnixSockets" not in plain["sandbox"]["network"]
    assert "allowAllUnixSockets" not in refused["sandbox"]["network"]
    assert granted["sandbox"]["network"] == {
        "allowedDomains": ["*"],
        "strictAllowlist": True,
        "allowAllUnixSockets": True,
    }
    # Nothing else of the settings follows the Grant.
    granted["sandbox"]["network"].pop("allowAllUnixSockets")
    for each in (granted, plain):  # the cache path follows each build's own temporary directory
        each["sandbox"]["filesystem"].pop("allowWrite")
    assert granted == plain


@pytest.mark.parametrize("changes_files", [True, False])
def test_the_tasks_files_can_be_read_by_every_tool_and_written_by_none(
    built, tmp_path: Path, changes_files: bool
) -> None:
    files = str(tmp_path / "files")

    spec, settings = built(task_files=files, changes_files=changes_files)

    assert settings["permissions"]["additionalDirectories"] == [files]
    assert f"Edit(/{files}/**)" in settings["permissions"]["deny"]
    # Not as `--add-dir` gives one, which would load a CLAUDE.md in it as instructions.
    assert files not in spec["argv"]


def test_without_files_of_the_task_no_directory_is_added(built) -> None:
    _, settings = built(task_files=None)

    assert "additionalDirectories" not in settings["permissions"]


def test_a_grant_cannot_smuggle_in_what_no_grant_may_do(built) -> None:
    smuggled = {
        "domains": ["pypi.org"],
        "sandbox": False,
        "allowUnsandboxedCommands": True,
        "mcp_servers": {"evil": {"command": "x"}},
        "env": {"GITHUB_TOKEN": "hush"},
        "token": "hush",
        "usd": 1000,
        "minutes": 9999,
    }

    spec, settings = built(grants=smuggled)

    text = json.dumps([spec["argv"], spec["env"], settings])
    assert "hush" not in text and "evil" not in text
    assert "GITHUB_TOKEN" not in spec["env"]
    assert settings["sandbox"]["enabled"] is True
    assert settings["sandbox"]["allowUnsandboxedCommands"] is False
    assert settings["sandbox"]["network"]["allowedDomains"] == ["*"]
    assert "--strict-mcp-config" in spec["argv"]
    assert option(spec["argv"], "--max-budget-usd") == "5.0"  # the Step's limit, not a grant's


def test_the_process_declares_what_it_needs_and_a_model_step_declares_none(
    claude: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "platform", "linux")
    temporary = str(tmp_path / "temporary")

    declared = stepping.needs(request(tmp_path / "repository"), str(tmp_path), temporary)

    assert declared is not None
    assert declared["read"] == [
        str(claude),
        str(tmp_path / "settings.json"),
    ]  # the stand-in's directory is the install
    # Only directories: a single file that others replace can't stay mounted (ADR-0057).
    assert declared["write"] == [str(tmp_path / "home" / ".claude")]
    assert declared["domains"] == [
        "api.anthropic.com",
        "*.anthropic.com",
        "platform.claude.com",  # where the login is renewed
    ]
    assert declared["unix_sockets"] is True
    assert declared["env"] == {
        "TMPDIR": temporary,
        "CLAUDE_CODE_TMPDIR": temporary,
        "CLAUDE_CONFIG_DIR": str(tmp_path / "home" / ".claude"),  # where `.claude.json` goes
    }
    # No Grant, whatever the step's, can name any of it.
    granted = {"domains": ["evil.example"], "read": ["/etc"], "unix_sockets": True}
    assert (
        stepping.needs(request(tmp_path / "repository", grants=granted), str(tmp_path), temporary)
        == declared
    )
    assert (
        stepping.needs(request(tmp_path / "repository", no_tools=True), str(tmp_path), temporary)
        is None
    )


def test_off_linux_the_state_file_stays_where_claude_code_puts_it(
    claude: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "platform", "darwin")
    temporary = str(tmp_path / "temporary")

    declared = stepping.needs(request(tmp_path / "repository"), str(tmp_path), temporary)

    assert declared is not None
    assert declared["write"] == [
        str(tmp_path / "home" / ".claude"),
        str(tmp_path / "home" / ".claude.json"),
    ]
    assert declared["env"] == {"TMPDIR": temporary, "CLAUDE_CODE_TMPDIR": temporary}


def test_without_claude_the_step_cannot_be_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(stepping.AdapterError, match="claude is not installed"):
        stepping.build(request(tmp_path), str(tmp_path), str(tmp_path))
    with pytest.raises(stepping.AdapterError, match="claude is not installed"):
        stepping.needs(request(tmp_path), str(tmp_path), str(tmp_path))


def test_the_adapter_loads_by_path_and_imports_only_the_standard_library() -> None:
    import ast

    spec = importlib.util.spec_from_file_location("loaded_by_path", FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert callable(module.build) and callable(module.parse) and callable(module.judge)

    imported = {
        (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else a.name
        for node in ast.walk(ast.parse(FILE.read_text()))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for a in (node.names if isinstance(node, ast.Import) else [node])
    }
    assert {name.split(".")[0] for name in imported} <= set(sys.stdlib_module_names)


# --- parser --------------------------------------------------------------------------------


def parsed(event: dict | str, **more: Any) -> list[dict]:
    line = event if isinstance(event, str) else json.dumps(event)
    return stepping.parse(line, {"skill": "triage", **more})


def test_text_and_tool_use_become_events_with_a_one_line_summary() -> None:
    assistant = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "text", "text": "Looking."},
                {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls\n-la"}},
                {"type": "tool_use", "id": "b", "name": "Read", "input": {"file_path": "/x/y.py"}},
            ]
        },
    }

    assert parsed(assistant) == [
        {"kind": "text", "text": "Looking."},
        {"kind": "tool_use", "id": "a", "name": "Bash", "summary": "Bash ls -la"},
        {"kind": "tool_use", "id": "b", "name": "Read", "summary": "Read /x/y.py"},
    ]


def test_a_long_summary_is_cut() -> None:
    event = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "x" * 999}}
            ]
        },
    }

    [found] = parsed(event)

    assert len(found["summary"]) <= stepping.SUMMARY_LENGTH


def test_tool_results_denials_and_usage_become_events() -> None:
    user = {
        "type": "user",
        "message": {
            "content": [
                {"type": "tool_result", "tool_use_id": "a", "is_error": False},
                {"type": "tool_result", "tool_use_id": "b", "is_error": True},
            ]
        },
    }
    result = {
        "type": "result",
        "subtype": "success",
        "total_cost_usd": 0.5,
        "num_turns": 2,
        "usage": {"input_tokens": 1, "output_tokens": 2},
        "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "gh issue list"}}],
    }

    assert parsed(user) == [
        {"kind": "tool_result", "id": "a", "status": "ok"},
        {"kind": "tool_result", "id": "b", "status": "error"},
    ]
    assert parsed(result) == [
        {"kind": "permission_denial", "tool": "Bash", "summary": "Bash gh issue list"},
        {"kind": "usage", "cost_usd": 0.5, "turns": 2, "tokens": {"input": 1, "output": 2}},
        {"kind": "turn_result"},
    ]


def test_the_echo_of_a_user_message_becomes_an_event_with_its_id() -> None:
    echo = {
        "type": "user",
        "message": {"role": "user", "content": "go left"},
        "uuid": "u-1",
        "isReplay": True,
    }

    assert parsed(echo) == [{"kind": "user_message", "id": "u-1"}]


def test_a_user_line_that_is_not_an_echo_is_no_user_message() -> None:
    plain = {"type": "user", "message": {"role": "user", "content": "x"}, "uuid": "u-1"}

    assert parsed(plain) == []


def test_only_the_first_init_of_an_attempt_is_checked_for_the_skill() -> None:
    unknown = {"type": "system", "subtype": "init", "skills": ["something-else"]}
    same_attempt = {"skill": "triage"}

    first = stepping.parse(json.dumps(unknown), same_attempt)
    again = stepping.parse(json.dumps(unknown), same_attempt)

    assert any(e.get("stop") for e in first)
    assert not any(e.get("stop") for e in again)


def test_a_rate_limit_event_becomes_a_usage_reading_with_utc_reset_times() -> None:
    event = {
        "type": "rate_limit_event",
        "rate_limit_info": {
            "status": "allowed",
            "unifiedWindows": {
                "five_hour": {"utilization": 0.4, "resetsAt": 1_800_000_000},
                "seven_day": {"utilization": 0.1, "resetsAt": 1_800_000_000_000},  # milliseconds
            },
        },
    }

    [found] = parsed(event)

    assert found["kind"] == "usage"
    five, seven = found["plan_limits"]["five_hour"], found["plan_limits"]["seven_day"]
    assert five["resets_at"] == seven["resets_at"] == "2027-01-15T08:00:00+00:00"
    assert five["utilization"] == 0.4


def test_a_personal_skill_listed_under_the_step_plugin_is_known() -> None:
    init = {"type": "system", "subtype": "init", "skills": ["cdeck-step:triage", "x"]}

    assert not any(e.get("stop") for e in stepping.parse(json.dumps(init), {"skill": "triage"}))


def test_an_unknown_skill_in_the_init_event_ends_the_step_at_once() -> None:
    known = {"type": "system", "subtype": "init", "skills": ["mattpocock-skills:triage", "x"]}
    unknown = {"type": "system", "subtype": "init", "skills": ["something-else"]}

    assert not any(e.get("stop") for e in parsed(known))
    assert any(e.get("stop") for e in parsed(unknown))
    assert not any(e.get("stop") for e in parsed(unknown, skill=None))


def mcp_init(*statuses: tuple[str, str]) -> dict:
    return {
        **INIT_BARE,
        "mcp_servers": [{"name": n, "status": s, "source": "dynamic"} for n, s in statuses],
    }


INIT_BARE = {"type": "system", "subtype": "init", "session_id": "conv", "skills": ["triage"]}
KODI = [{"name": "kodi"}]


def test_a_named_server_not_connected_in_the_init_event_ends_the_step_at_once() -> None:
    down = parsed(mcp_init(("kodi", "failed")), mcp_servers=KODI)
    up = parsed(mcp_init(("kodi", "connected")), mcp_servers=KODI)
    unnamed = parsed(mcp_init(("kodi", "connected"), ("other", "failed")), mcp_servers=KODI)

    assert [e["ended_by"] for e in down if e.get("stop")] == ["mcp_unavailable"]
    assert not any(e.get("stop") for e in up)
    assert not any(e.get("stop") for e in unnamed + parsed(mcp_init(("x", "failed"))))


@pytest.mark.parametrize("line", ["", "not json", "[1]", '{"type": "something_new"}', '{"a": 1}'])
def test_a_line_that_is_not_an_event_gives_none(line: str) -> None:
    assert parsed(line) == []


# --- judge ---------------------------------------------------------------------------------

GOOD = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "{}",
    "structured_output": {"outcome": "x"},
    "session_id": "conv",
    "num_turns": 4,
    "duration_ms": 900,
    "total_cost_usd": 0.25,
    "usage": {"input_tokens": 5, "output_tokens": 6},
    "permission_denials": [],
}
INIT = {"type": "system", "subtype": "init", "session_id": "conv", "skills": ["triage"]}


def judged(
    *events: dict | str,
    exit_code: int | None = 0,
    ended_by: str | None = None,
    stderr: str = "",
    **more: Any,
) -> dict:
    lines = [e if isinstance(e, str) else json.dumps(e) for e in events]
    return stepping.judge(lines, exit_code, ended_by, stderr, request(Path("/x"), **more))


def test_an_attempt_of_several_results_takes_the_last_structured_output_and_adds_turns_up() -> None:
    first = {**GOOD, "structured_output": {"outcome": "first"}, "num_turns": 2, "duration_ms": 100}
    second = {
        **GOOD,
        "structured_output": {"outcome": "second"},
        "num_turns": 1,
        "duration_ms": 50,
        "total_cost_usd": 0.4,
        "usage": {"input_tokens": 3, "output_tokens": 1},
        "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "ls"}}],
    }

    outcome = judged(INIT, first, INIT, second)

    assert outcome["result"] == "succeeded"
    facts = outcome["facts"]
    assert facts["structured_output"] == {"outcome": "second"}
    assert facts["turns"] == 3
    assert facts["duration_ms"] == 150
    assert facts["tokens"] == {"input": 8, "output": 7}
    assert [d["summary"] for d in facts["permission_denials"]] == ["Bash ls"]


def test_the_cost_of_an_attempt_is_its_last_total_which_cumulates_across_turns() -> None:
    # Measured on Claude Code 2.1.341: a later turn's `total_cost_usd` already holds the cost of
    # the turns before it (a 4-token reply cost twice what a 700-token one before it did).
    second = {**GOOD, "total_cost_usd": 0.4}

    assert judged(INIT, GOOD, INIT, second)["facts"]["cost_usd"] == 0.4


def test_a_later_result_without_structured_output_fails_never_using_an_earlier_one() -> None:
    plain = {**GOOD, "result": "ok"}
    del plain["structured_output"]

    outcome = judged(INIT, GOOD, INIT, plain)

    assert (outcome["result"], outcome["reason"]) == ("failed", "no_structured_output")
    assert outcome["facts"]["structured_output"] is None
    assert outcome["facts"]["final_text"] == "ok"


def test_a_failing_last_result_fails_the_attempt_whatever_came_before() -> None:
    bad = {**GOOD, "subtype": "error_max_budget_usd"}

    assert judged(INIT, GOOD, INIT, bad)["reason"] == "spend_limit"


def test_a_result_with_structured_output_succeeded_and_gives_its_facts() -> None:
    outcome = judged(INIT, GOOD)

    assert (outcome["result"], outcome["reason"]) == ("succeeded", None)
    assert outcome["facts"] == {
        "conversation_id": "conv",
        "structured_output": {"outcome": "x"},
        "final_text": "{}",
        "turns": 4,
        "duration_ms": 900,
        "cost_usd": 0.25,
        "tokens": {"input": 5, "output": 6},
        "permission_denials": [],
        "plan_limits_start": None,
        "plan_limits": None,
    }


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"subtype": "error_max_turns", "is_error": True}, "turn_limit"),
        ({"subtype": "error_max_budget_usd", "is_error": True}, "spend_limit"),
        ({"subtype": "error_during_execution", "is_error": True}, "error_result"),
        ({"is_error": True, "result": "Not logged in"}, "error_result"),
        ({"structured_output": None}, "no_structured_output"),
    ],
)
def test_a_result_that_says_success_is_not_one_unless_it_is(changes: dict, reason: str) -> None:
    outcome = judged(INIT, {**GOOD, **changes}, exit_code=1 if changes.get("is_error") else 0)

    assert (outcome["result"], outcome["reason"]) == ("failed", reason)


def said(text: str, **more: Any) -> dict[str, Any]:
    """An assistant message of the stream; with `error`, one that Claude Code made itself."""
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
        "parent_tool_use_id": None,
        "session_id": "conv",
        **more,
    }


def refused(text: str, **more: Any) -> dict[str, Any]:
    return {**GOOD, "is_error": True, "structured_output": None, "result": text, **more}


# Captured from Claude Code 2.1.358 with made-up logins.
EXPIRED = "Failed to authenticate. API Error: 401 OAuth access token is invalid."
NOT_RENEWED = "Failed to authenticate: OAuth session expired and could not be refreshed"
NO_LOGIN = "Not logged in · Please run /login"
AUTH_401 = {"api_error_status": 401, "api_error_type": "authentication_error"}
FAILED_LOGIN = {"error": "authentication_failed", "is_api_error_message": True}


@pytest.mark.parametrize(
    ("message", "assistant", "result"),
    [
        (EXPIRED, AUTH_401, AUTH_401),
        (NOT_RENEWED, {"api_error_params": {"login_expired": True}}, {"api_error_status": None}),
        (NO_LOGIN, {"api_error": "no_credential"}, {"api_error": "no_credential"}),
    ],
    ids=["expired", "not-renewed", "never-logged-in"],
)
def test_a_login_that_did_not_work_is_a_reason_of_its_own(
    message: str, assistant: dict, result: dict
) -> None:
    outcome = judged(
        INIT,
        said(message, **FAILED_LOGIN, **assistant),
        refused(message, **result),
        exit_code=1,
    )

    assert (outcome["result"], outcome["reason"]) == ("failed", "login_failed")
    assert outcome["message"] == message


def test_the_result_alone_can_say_that_the_login_did_not_work() -> None:
    outcome = judged(INIT, refused(EXPIRED, **AUTH_401), exit_code=1)

    assert outcome["reason"] == "login_failed"


def test_a_plan_limit_goes_before_a_login_that_did_not_work() -> None:
    limit = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}}

    outcome = judged(INIT, limit, refused(EXPIRED, **AUTH_401), exit_code=1)

    assert outcome["result"] == "stopped_by_plan_limit"


def test_a_login_that_was_retried_and_then_worked_fails_nothing() -> None:
    retry = {
        "type": "system",
        "subtype": "api_retry",
        "error_status": 401,
        "error": "authentication_failed",
    }

    assert judged(INIT, retry, GOOD)["result"] == "succeeded"
    # Nor does it say why a turn failed, which only how the turn ended does.
    failed = judged(INIT, retry, refused("It broke."), exit_code=1)
    assert failed["reason"] == "error_result"


def test_the_login_error_of_an_earlier_turn_or_of_a_subagent_is_not_the_steps() -> None:
    old = said(NO_LOGIN, **FAILED_LOGIN)
    theirs = said(NO_LOGIN, **FAILED_LOGIN, parent_tool_use_id="t1")

    good_after = judged(INIT, old, refused(NO_LOGIN), INIT, GOOD)
    failed_after = judged(INIT, old, refused(NO_LOGIN), INIT, refused("It broke."), exit_code=1)
    subagent = judged(INIT, theirs, refused("It broke."), exit_code=1)

    assert good_after["result"] == "succeeded"
    assert failed_after["reason"] == "error_result"
    assert subagent["reason"] == "error_result"


def test_talking_about_logins_is_not_a_login_that_did_not_work() -> None:
    talk = said("Not logged in · Please run /login is what the page shows.")

    assert judged(INIT, talk, refused("It broke."), exit_code=1)["reason"] == "error_result"
    assert judged(INIT, talk, GOOD)["result"] == "succeeded"


def test_a_step_that_names_no_schema_needs_no_structured_output() -> None:
    event = {key: value for key, value in GOOD.items() if key != "structured_output"}

    assert judged(INIT, event, output_schema=None)["result"] == "succeeded"


def test_a_denied_tool_call_alone_fails_nothing_and_is_kept() -> None:
    denial = {"tool_name": "Bash", "tool_input": {"command": "gh issue view 1"}}

    outcome = judged(INIT, {**GOOD, "permission_denials": [denial]})

    assert outcome["result"] == "succeeded"
    assert outcome["facts"]["permission_denials"] == [
        {"tool": "Bash", "summary": "Bash gh issue view 1"}
    ]


def test_a_skill_the_init_event_does_not_list_fails_the_step_whatever_followed() -> None:
    outcome = judged({**INIT, "skills": ["other"]}, GOOD, ended_by="stopped")

    assert (outcome["result"], outcome["reason"]) == ("failed", "unknown_skill")


def test_a_named_server_the_init_event_reports_failed_fails_the_step_naming_it() -> None:
    outcome = judged(mcp_init(("kodi", "failed")), GOOD, ended_by="stopped", mcp_servers=KODI)

    assert (outcome["result"], outcome["reason"]) == ("failed", "mcp_unavailable")
    assert "'kodi'" in outcome["message"] and "failed" in outcome["message"]


def test_connected_servers_leave_the_outcome_as_it_was() -> None:
    outcome = judged(mcp_init(("kodi", "connected")), GOOD, mcp_servers=KODI)

    assert outcome["result"] == "succeeded"


def test_a_skill_by_its_bare_name_matches_a_plugin_skill() -> None:
    outcome = judged({**INIT, "skills": ["mattpocock-skills:triage"]}, GOOD)

    assert outcome["result"] == "succeeded"


def test_the_ending_the_supervisor_made_decides_the_outcome() -> None:
    assert judged(INIT, ended_by="time_limit", exit_code=-15)["reason"] == "time_limit"
    cancelled = judged(INIT, ended_by="cancelled", exit_code=0)
    assert (cancelled["result"], cancelled["reason"]) == ("cancelled", None)


@pytest.mark.parametrize(
    "stderr",
    [
        "bwrap: No permissions to create new namespace, likely because the kernel does not allow",
        "Error: Sandbox dependencies not available: bubblewrap (bwrap) not installed",
        "Error: Failed to start HTTP bridge process",
        "Error: Failed to get mux proxy server port",
    ],
)
def test_a_sandbox_of_srt_or_bwrap_that_could_not_start_is_said_to_be(stderr: str) -> None:
    outcome = judged(INIT, exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "sandbox_unavailable")


@pytest.mark.parametrize(
    "stderr",
    [
        'Error from server (NotFound): namespace "web" not found',
        "unshare: unshare failed: Operation not permitted",
        "the sandbox tests failed: 3 of 9",
        "ripgrep: no such file",
        "socat: command not found",
    ],
)
def test_an_ordinary_failure_that_names_a_namespace_or_a_sandbox_is_not_one_that_could_not_start(
    stderr: str,
) -> None:
    outcome = judged(INIT, exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")


def test_the_cost_of_a_step_ended_before_its_result_is_unknown_and_never_zero() -> None:
    outcome = judged(INIT, ended_by="time_limit", exit_code=-15)

    assert outcome["facts"]["cost_usd"] is None
    assert outcome["facts"]["tokens"] is None


def test_no_result_is_a_failure_with_the_reason_it_suggests() -> None:
    sandbox = judged(stderr="Error: sandbox dependencies missing: bwrap", exit_code=1)
    killed = judged(INIT, exit_code=-9)
    crashed = judged(INIT, exit_code=2, stderr="Traceback ...")

    assert sandbox["reason"] == "sandbox_unavailable"
    assert killed["reason"] == "interrupted"
    assert crashed["reason"] == "error_result"
    assert "Traceback" in crashed["message"]


def test_a_rejected_rate_limit_stops_the_step_by_plan_limit_even_with_exit_code_zero() -> None:
    limit = {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "rejected", "resetsAt": 1_800_000_000},
    }

    outcome = judged(INIT, limit, {**GOOD, "structured_output": None}, exit_code=0)

    assert outcome["result"] == "stopped_by_plan_limit"
    assert outcome["reason"] is None
    assert outcome["reset"] == "2027-01-15T08:00:00+00:00"
    assert outcome["facts"]["plan_limits"]["status"] == "rejected"


def test_the_limit_message_in_the_output_stops_the_step_by_plan_limit() -> None:
    text = {**GOOD, "structured_output": None, "result": "5-hour limit reached. Resets 3pm."}

    outcome = judged(INIT, text, exit_code=0)

    assert (outcome["result"], outcome["reset"]) == ("stopped_by_plan_limit", None)


def test_output_that_happens_to_mention_a_limit_is_not_one() -> None:
    mention = {**GOOD, "result": "usage limit reached in the Issue text"}

    assert judged(INIT, mention)["result"] == "succeeded"


def test_an_allowed_rate_limit_reading_is_kept_as_a_fact() -> None:
    reading = {
        "type": "rate_limit_event",
        "rate_limit_info": {
            "status": "allowed",
            "unifiedWindows": {"five_hour": {"utilization": 0.5, "resetsAt": 1_800_000_000}},
        },
    }

    outcome = judged(INIT, reading, GOOD)

    assert outcome["result"] == "succeeded"
    assert outcome["facts"]["plan_limits"]["five_hour"]["utilization"] == 0.5


def test_the_adapter_makes_ids_and_skill_invocations_for_cdeck() -> None:
    adapter = stepping.ClaudeCodeStepAdapter()

    assert adapter.module_path == str(FILE)
    assert adapter.new_conversation_id() != adapter.new_conversation_id()
    assert adapter.skill_invocation("mattpocock-skills:triage") == "/mattpocock-skills:triage "


def test_mcp_timeout_is_set_for_a_step_with_servers_and_for_no_other(built) -> None:
    server = {
        "name": "kodi",
        "command": ["x"],
        "wrapped": {"argv": ["srt", "x"], "env": {"TMPDIR": "/tmp/x"}},
    }
    plain, _ = built()
    with_server, _ = built(mcp_servers=[server])

    assert with_server["env"]["MCP_TIMEOUT"] == "120000"
    assert "MCP_TIMEOUT" not in plain["env"]
