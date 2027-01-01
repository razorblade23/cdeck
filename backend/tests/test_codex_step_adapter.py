"""The Codex adapter's Agent step: what its builder makes of a request, how its parser and judge
read `codex exec --json` (ADR-0030, ADR-0013), and the supervisor running it end to end against a
stand-in `codex`. The adapter is stdlib-only and loaded by path, so the first are tests of its
functions as the supervisor calls them.
"""

import ast
import importlib.util
import json
import os
import sys
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import stand_in_codex

from cdeck.agents.codex import stepping
from cdeck.workflows import records

FILE = Path(stepping.__file__)
THREAD = "01a26570-0a45-7573-8c02-cee7f8d93a0d"


def request(directory: Path, **more: Any) -> dict[str, Any]:
    return {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-000000000000",
        "prompt": "$triage do it",
        "skill": "triage",
        "directory": str(directory),
        "changes_files": False,
        "grants": {},
        "output_schema": None,
        "limits": {"minutes": 30, "usd": None, "turns": None, "tokens": 2_000_000},
        "model": None,
        **more,
    }


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    directory = tmp_path / "repository"
    (directory / ".git").mkdir(parents=True)
    return directory


@pytest.fixture
def built(codex: Path, tmp_path: Path) -> Iterator[Any]:
    """Build a request, returning the spec. The step's temporary directory, which the supervisor
    makes, is `build.temporary` (the last one's) and is in tmp_path.
    """

    def build(directory: Path | None = None, **more: Any) -> dict:
        attempt = tmp_path / f"attempt-{len(builds)}"
        attempt.mkdir()
        temporary = tmp_path / f"temporary-{len(builds)}"
        temporary.mkdir(mode=0o700)
        builds.append(temporary)
        build.temporary = temporary  # type: ignore[attr-defined]
        return stepping.build(
            request(directory or tmp_path / "repository", **more), str(attempt), str(temporary)
        )

    builds: list[Path] = []
    yield build


def overrides(argv: list[str]) -> dict[str, str]:
    """The `-c key=value` pairs of the command."""
    pairs = (argv[i + 1] for i, word in enumerate(argv) if word == "-c")
    return dict(pair.split("=", 1) for pair in pairs)


def profile(spec: dict) -> dict[str, str]:
    """The filesystem of the permission profile, as Codex would read the TOML table."""
    table = overrides(spec["argv"])["permissions.cdeck.filesystem"]
    return json.loads(table.replace('"=', '":'))


# --- builder -------------------------------------------------------------------------------


def test_the_command_is_headless_json_with_no_user_config_hooks_or_approvals(
    built, tmp_path: Path
) -> None:
    spec = built(model="gpt-6-luna")

    argv = spec["argv"]
    assert argv[1:3] == ["exec", "--json"]
    for flag in ("--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"):
        assert flag in argv
    assert argv[argv.index("--disable") + 1] == "hooks"
    assert overrides(argv)["approval_policy"] == '"never"'
    assert argv[argv.index("-m") + 1] == "gpt-6-luna"
    assert "--ephemeral" not in argv  # its conversation file holds usage and refused patches
    assert argv[argv.index("-o") + 1].startswith(str(tmp_path / "attempt-0"))
    assert "--output-schema" not in argv
    assert spec["gentle_signal"] == "SIGINT"


def test_the_prompt_goes_in_on_standard_input_never_in_an_argument(built) -> None:
    spec = built()

    assert spec["argv"][-1] == "-"
    assert spec["stdin"] == "$triage do it"
    assert spec["close_stdin_on"] is None
    assert "$triage do it" not in spec["argv"]


def test_the_file_codex_writes_its_last_message_to_is_made_for_it(built, tmp_path: Path) -> None:
    spec = built()

    path = Path(spec["argv"][spec["argv"].index("-o") + 1])
    assert path.parent == tmp_path / "attempt-0" and path.is_file() and path.stat().st_size == 0


def test_an_output_schema_is_handed_to_codex_as_a_file(built) -> None:
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

    spec = built(output_schema=schema)

    path = spec["argv"][spec["argv"].index("--output-schema") + 1]
    assert json.loads(Path(path).read_text()) == schema


def test_the_profile_is_passed_by_overrides_and_never_replaced_by_a_sandbox_flag(built) -> None:
    spec = built()

    argv = spec["argv"]
    assert "-s" not in argv and "--sandbox" not in argv
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv
    assert "--full-auto" not in argv
    pairs = overrides(argv)
    assert pairs["default_permissions"] == '"cdeck"'
    assert pairs["web_search"] == '"disabled"'


def test_a_step_that_may_not_change_files_may_only_read_its_directory(
    built, repository: Path
) -> None:
    spec = built(changes_files=False)

    filesystem = profile(spec)
    assert spec["cwd"] == str(repository)
    assert filesystem["/"] == "read"  # the Sandbox decides what of it exists, less the login
    assert filesystem[str(repository)] == "read"
    assert filesystem[str(repository / ".git")] == "read"
    assert "write" not in {v for k, v in filesystem.items() if k != ":tmpdir"}


def test_a_step_that_may_change_files_may_write_its_directory_and_git_but_not_agent_config(
    built, repository: Path
) -> None:
    spec = built(changes_files=True)

    filesystem = profile(spec)
    assert filesystem[str(repository)] == "write"
    assert filesystem[str(repository / ".git")] == "write"  # protected unless named
    assert filesystem[str(repository / ".codex")] == "read"
    assert filesystem[str(repository / ".agents")] == "read"
    assert filesystem[":tmpdir"] == "write"


def test_a_worktree_is_given_its_shared_git_directory_and_its_own(built, tmp_path: Path) -> None:
    main = tmp_path / "main"
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {gitdir}\n")

    spec = built(directory=worktree, changes_files=True)

    filesystem = profile(spec)
    assert filesystem[str(worktree)] == "write"
    assert filesystem[str(main / ".git")] == "write"
    assert filesystem[str(gitdir)] == "write"
    assert str(main / ".git" / "config.lock") in spec["cleanup_empty_files"]


def test_codexs_own_files_and_the_runtime_directory_are_named_out_of_reach(
    built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "home" / ".codex").mkdir(parents=True)
    runtime = tmp_path / "run"
    runtime.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))

    filesystem = profile(built())

    assert filesystem[str(tmp_path / "home" / ".codex")] == "deny"
    assert filesystem[str(runtime)] == "deny"
    assert "~" not in filesystem and str(tmp_path / "home") not in filesystem


def test_the_network_rule_is_fixed_and_leaves_what_is_reached_to_the_sandbox(built) -> None:
    plain = built()["argv"]
    pairs = overrides(plain)

    # On, with no proxy and no domain of Codex's own: the commands inherit the Sandbox's proxy.
    assert pairs["permissions.cdeck.network.enabled"] == "true"
    assert "network_proxy" not in plain
    assert not any("network.domains" in word for word in plain)


def test_grants_turn_into_no_override_or_flag_of_the_builder(built, tmp_path: Path) -> None:
    grants = {
        "domains": ["example.com", "172.18.0.5:8080"],
        "read": [str(tmp_path / "toolchain"), "~/.codex/skills"],
        "web_tools": False,
    }
    plain = built()

    granted = built(grants=grants)

    assert overrides(granted["argv"]) == overrides(plain["argv"])
    assert len(granted["argv"]) == len(plain["argv"]) and "--enable" not in granted["argv"]
    # Its environment gets the granted folders on PATH alone, as a test below says.
    no_places = {"TMPDIR": "", "XDG_CACHE_HOME": "", "npm_config_cache": "", "PATH": ""}
    assert granted["env"] | no_places == plain["env"] | no_places
    assert "example.com" not in json.dumps(granted)
    assert str(tmp_path / "toolchain") not in json.dumps(granted | {"env": {}})


def test_web_tools_turn_on_web_search_and_nothing_else(built) -> None:
    plain = built()["argv"]
    web = built(grants={"web_tools": True})["argv"]

    assert overrides(web)["web_search"] == '"live"'
    assert web.count("-c") == plain.count("-c") and "--enable" not in web
    assert overrides(web) | {"web_search": '"disabled"'} == overrides(plain)


def test_a_read_path_never_lowers_what_the_step_may_write(built, repository: Path) -> None:
    filesystem = profile(
        built(changes_files=True, grants={"read": [str(repository), str(repository / ".git")]})
    )

    assert filesystem[str(repository)] == "write"
    assert filesystem[str(repository / ".git")] == "write"


@pytest.mark.parametrize("changes_files", [True, False])
def test_the_tasks_files_can_be_read_and_never_written(
    built, tmp_path: Path, changes_files: bool
) -> None:
    files = str(tmp_path / "files")

    with_files = profile(built(task_files=files, changes_files=changes_files))

    assert with_files == {**profile(built(changes_files=changes_files)), files: "read"}


def test_codexs_directory_stays_denied_whatever_a_grant_reads_inside_it(
    built, tmp_path: Path
) -> None:
    (tmp_path / "home" / ".codex").mkdir(parents=True)

    filesystem = profile(built(grants={"read": ["~/.codex/skills", "~/data"]}))

    assert filesystem[str(tmp_path / "home" / ".codex")] == "deny"


def test_the_process_declares_what_it_needs_and_a_model_step_may_too(
    codex: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "lib" / "@openai" / "codex"
    (package / "bin").mkdir(parents=True)
    vendor = package / "node_modules" / "@openai" / "codex-linux-x64" / "vendor"
    vendor.mkdir(parents=True)
    script = package / "bin" / "codex.js"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    link = tmp_path / "npm-bin"
    link.mkdir()
    (link / "codex").symlink_to(script)
    monkeypatch.setenv("PATH", str(link))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "login"))
    temporary = str(tmp_path / "temporary")

    declared = stepping.needs(request(tmp_path / "repository"), str(tmp_path), temporary)

    assert declared is not None
    # Its package, which holds the `vendor` its own sandbox runs, and the directory it is started
    # from, where its interpreter is.
    assert vendor.is_relative_to(package)
    assert declared["read"] == [str(package), str(link)]
    # Its login and state, and the one file of the Attempt it writes its last message to.
    assert declared["write"] == [str(tmp_path / "login"), str(tmp_path / "last-message.txt")]
    assert declared["domains"] == ["chatgpt.com", "api.openai.com", "auth.openai.com"]
    assert declared["unix_sockets"] is False  # its sandbox makes no socket
    schema = stepping.needs(
        request(tmp_path / "repository", output_schema={"type": "object"}), str(tmp_path), temporary
    )
    assert schema is not None and schema["read"][-1] == str(tmp_path / "output-schema.json")
    assert declared["env"] == {"TMPDIR": temporary}
    granted = {"domains": ["evil.example"], "read": ["/etc"], "unix_sockets": True}
    assert (
        stepping.needs(request(tmp_path / "repository", grants=granted), str(tmp_path), temporary)
        == declared
    )


def test_codexs_login_is_written_where_it_keeps_it_by_default(
    codex: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODEX_HOME", raising=False)

    declared = stepping.needs(request(tmp_path), str(tmp_path), str(tmp_path))

    assert declared is not None
    assert declared["write"][0] == str(tmp_path / "home" / ".codex")


def test_the_environment_is_cleaned_and_temporary_space_is_private(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("TMUX", "TMUX_PANE", "OPENAI_API_KEY", "CODEX_API_KEY", "GH_TOKEN"):
        monkeypatch.setenv(name, "secret")

    spec = built()

    environment = spec["env"]
    assert set(environment) <= {
        "HOME",
        "USER",
        "LANG",
        "PATH",
        "TMPDIR",
        "XDG_CACHE_HOME",
        "npm_config_cache",
    }
    temporary = environment["TMPDIR"]
    assert temporary == str(built.temporary)
    assert environment["XDG_CACHE_HOME"] == str(built.temporary / "cache")
    assert environment["npm_config_cache"] == str(built.temporary / "cache" / "npm")


def test_what_a_grant_lets_it_read_is_found_after_everything_else(built) -> None:
    plain = built()["env"]["PATH"]

    path = built(grants={"read": ["~/.tools/v1"]})["env"]["PATH"]

    granted = os.path.expanduser("~/.tools/v1")
    assert path == os.pathsep.join([plain, granted, f"{granted}/bin"])


def test_a_grants_caches_point_into_the_private_cache(built) -> None:
    plain = built()["env"]

    spec = built(grants={"caches": {"CARGO_HOME": "cargo"}})

    cache = built.temporary / "cache"
    assert spec["env"]["CARGO_HOME"] == str(cache / "cargo")
    assert set(spec["env"]) == {*plain, "CARGO_HOME"}


def test_a_step_gets_nothing_that_reports_to_a_session(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1,0")
    spec = built()

    everything = json.dumps([spec["argv"], spec["env"]])
    for reporting in ("hooks.", "session_hook", "@cdeck_", "TMUX", "dangerously"):
        assert reporting not in everything


def test_without_codex_the_step_cannot_be_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(stepping.AdapterError, match="codex is not installed"):
        stepping.build(request(tmp_path), str(tmp_path), str(tmp_path))
    with pytest.raises(stepping.AdapterError, match="codex is not installed"):
        stepping.needs(request(tmp_path), str(tmp_path), str(tmp_path))


def test_the_adapter_loads_by_path_and_imports_only_the_standard_library() -> None:
    spec = importlib.util.spec_from_file_location("loaded_by_path", FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert callable(module.build) and callable(module.parse) and callable(module.judge)
    assert not hasattr(module, "message")  # a running Codex takes no Steering message

    imported = {
        (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else a.name
        for node in ast.walk(ast.parse(FILE.read_text()))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for a in (node.names if isinstance(node, ast.Import) else [node])
    }
    assert {name.split(".")[0] for name in imported} <= set(sys.stdlib_module_names)


def test_the_adapter_makes_ids_and_skill_invocations_for_cdeck() -> None:
    adapter = stepping.CodexStepAdapter()

    assert adapter.module_path == str(FILE)
    assert adapter.new_conversation_id() != adapter.new_conversation_id()
    assert adapter.skill_invocation("mattpocock-skills:triage") == "$mattpocock-skills:triage "
    assert adapter.gives_conversation_id is False
    assert "~/.codex" in adapter.credential_paths
    # nothing in it may be granted but its skills and plugins
    assert adapter.credential_paths["~/.codex"] == ("skills", "plugins/cache")


# --- parser --------------------------------------------------------------------------------


def parsed(event: dict | str, req: dict | None = None) -> list[dict]:
    line = event if isinstance(event, str) else json.dumps(event)
    return stepping.parse(line, req if req is not None else request(Path("/x")))


def test_the_thread_gives_the_conversation_id() -> None:
    events = parsed(stand_in_codex.thread_started(THREAD))

    assert {"kind": "conversation", "id": THREAD} in events


def test_an_agent_message_is_text_and_a_command_is_a_tool_use_with_its_result() -> None:
    assert parsed(stand_in_codex.agent_message("hello")) == [{"kind": "text", "text": "hello"}]

    events = parsed(stand_in_codex.command("ls  -la\n/tmp", "x", exit_code=2))

    assert events[0] == {
        "kind": "tool_use",
        "id": "item_1",
        "name": "Bash",
        "summary": "Bash ls -la /tmp",
    }
    assert events[1] == {"kind": "tool_result", "id": "item_1", "status": "error"}
    assert parsed(stand_in_codex.command("true"))[1]["status"] == "ok"


def test_a_file_change_is_a_tool_use_naming_its_files() -> None:
    item = {
        "id": "item_2",
        "type": "file_change",
        "changes": [{"path": "a.py", "kind": "add"}, {"path": "b.py", "kind": "update"}],
        "status": "completed",
    }

    events = parsed({"type": "item.completed", "item": item})

    assert events[0]["kind"] == "tool_use"
    assert events[0]["summary"] == "Patch a.py, b.py"


def test_a_long_summary_is_cut() -> None:
    summary = parsed(stand_in_codex.command("x" * 500))[0]["summary"]

    assert len(summary) == stepping.SUMMARY_LENGTH and summary.endswith("…")


def test_a_finished_turn_gives_its_tokens_and_ends_the_turn_with_no_cost() -> None:
    events = parsed(stand_in_codex.turn_completed())

    assert events[-2] == {
        "kind": "usage",
        "cost_usd": None,
        "turns": None,
        "tokens": {"input": 100, "output": 15, "cache_read": 40},
    }
    assert events[-1] == {"kind": "turn_result"}


@pytest.mark.parametrize(
    "event",
    [
        {"type": "turn.failed", "error": {"message": "stream disconnected"}},
        {"type": "error", "message": "stream disconnected"},
        {"type": "item.completed", "item": {"type": "error", "message": "stream disconnected"}},
    ],
)
def test_a_failure_or_an_error_is_a_note(event: dict) -> None:
    assert parsed(event) == [{"kind": "note", "text": "stream disconnected"}]


@pytest.mark.parametrize(
    "line",
    ["", "not json", "[1]", '{"type": "turn.started"}', '{"type": "something.new"}'],
)
def test_a_line_that_is_not_an_event_gives_none(line: str) -> None:
    assert parsed(line) == []


def rollout_of(home: Path, *records_: dict) -> Path:
    path = home / ".codex" / "sessions" / "2026" / "12" / "11" / f"rollout-2026-{THREAD}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records_))
    return path


REFUSED = {
    "type": "response_item",
    "payload": {
        "type": "custom_tool_call_output",
        "output": "patch rejected: writing outside of the project; rejected by user approval "
        "settings",
    },
}


def test_a_refused_patch_is_read_from_the_conversation_file_at_the_end_of_the_turn(
    codex: Path, tmp_path: Path
) -> None:
    rollout_of(tmp_path / "home", {"type": "session_meta"}, REFUSED)
    req = request(Path("/x"))
    parsed(stand_in_codex.thread_started(THREAD), req)

    events = parsed(stand_in_codex.turn_completed(), req)

    denial = events[0]
    assert denial["kind"] == "permission_denial" and denial["tool"] == "apply_patch"
    assert "writing outside of the project" in denial["summary"]


def test_without_a_conversation_file_there_are_no_denials(codex: Path) -> None:
    req = request(Path("/x"))
    parsed(stand_in_codex.thread_started(THREAD), req)

    assert [e["kind"] for e in parsed(stand_in_codex.turn_completed(), req)] == [
        "usage",
        "turn_result",
    ]


# --- judge ---------------------------------------------------------------------------------


def judged(
    *events: dict | str,
    exit_code: int | None = 0,
    ended_by: str | None = None,
    stderr: str = "",
    **more: Any,
) -> dict:
    lines = [e if isinstance(e, str) else json.dumps(e) for e in events]
    return stepping.judge(lines, exit_code, ended_by, stderr, request(Path("/x"), **more))


STARTED = stand_in_codex.thread_started(THREAD)
DONE = stand_in_codex.turn_completed()


def test_a_completed_turn_succeeded_and_gives_its_facts(codex: Path) -> None:
    outcome = judged(STARTED, stand_in_codex.agent_message("all done"), DONE, DONE)

    assert outcome["result"] == "succeeded"
    facts = outcome["facts"]
    assert facts["conversation_id"] == THREAD
    assert facts["final_text"] == "all done"
    assert facts["tokens"] == {"input": 200, "output": 30, "cache_read": 80}
    assert facts["cost_usd"] is None  # never $0
    assert facts["turns"] is None


def test_the_exit_code_decides_nothing_as_every_failure_exits_with_1(codex: Path) -> None:
    assert judged(STARTED, DONE, exit_code=1)["result"] == "succeeded"
    failed = judged(
        STARTED,
        {"type": "turn.failed", "error": {"message": "boom"}},
        exit_code=0,
    )
    assert (failed["result"], failed["reason"], failed["message"]) == (
        "failed",
        "error_result",
        "boom",
    )


def test_structured_output_asked_for_must_be_the_last_message_as_an_object(codex: Path) -> None:
    schema = {"type": "object"}

    good = judged(STARTED, stand_in_codex.agent_message('{"ok": true}'), DONE, output_schema=schema)
    prose = judged(STARTED, stand_in_codex.agent_message("ok"), DONE, output_schema=schema)

    assert good["result"] == "succeeded" and good["facts"]["structured_output"] == {"ok": True}
    assert (prose["result"], prose["reason"]) == ("failed", "no_structured_output")
    assert judged(STARTED, stand_in_codex.agent_message("ok"), DONE)["result"] == "succeeded"


def test_the_ending_the_supervisor_made_decides_the_outcome(codex: Path) -> None:
    assert judged(STARTED, DONE, ended_by="cancelled")["result"] == "cancelled"
    timed = judged(STARTED, ended_by="time_limit", exit_code=143)
    assert (timed["result"], timed["reason"]) == ("failed", "time_limit")


@pytest.mark.parametrize("exit_code", [None, -9, 130, 137, 143])
def test_a_step_killed_before_its_turn_ended_is_interrupted(codex: Path, exit_code: int) -> None:
    outcome = judged(STARTED, exit_code=exit_code)

    assert (outcome["result"], outcome["reason"]) == ("failed", "interrupted")


def test_a_step_that_died_before_its_id_has_no_conversation(codex: Path) -> None:
    outcome = judged(exit_code=1, stderr="Error: could not start\n")

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")
    assert outcome["message"] == "Error: could not start"
    assert outcome["facts"]["conversation_id"] is None


@pytest.mark.parametrize(
    "stderr",
    [
        "failed to start the network proxy: address in use",
        "Error: network_proxy could not bind",
    ],
)
def test_a_proxy_that_could_not_start_is_a_sandbox_that_is_unavailable(
    codex: Path, stderr: str
) -> None:
    outcome = judged(STARTED, exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "sandbox_unavailable")


def test_a_sandbox_that_could_not_start_is_said_to_be(codex: Path) -> None:
    outcome = judged(exit_code=1, stderr="bwrap: execvp codex: No such file or directory")

    assert (outcome["result"], outcome["reason"]) == ("failed", "sandbox_unavailable")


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
    outcome = judged(exit_code=1, stderr=stderr)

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
    outcome = judged(exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")


RECONNECTING = {
    "type": "error",
    "message": "Reconnecting... 1/5 (workspace routing discovery unauthorized (401))",
}


@pytest.mark.parametrize(
    ("events", "stderr"),
    [
        # It got past the login error, and then failed for something else.
        ([STARTED, RECONNECTING, stand_in_codex.agent_message("hi")], "thread 'main' panicked"),
        (
            [STARTED, RECONNECTING, stand_in_codex.agent_message("hi"), {"type": "turn.failed"}],
            "",
        ),
        # Another program's login, not Codex's.
        ([STARTED], "gh: Not logged in to any hosts"),
        (
            [
                STARTED,
                {"type": "turn.failed", "error": {"message": "x.test said 401 Unauthorized"}},
            ],
            "",
        ),
    ],
    ids=["crashed-later", "failed-later", "other-program", "other-host"],
)
def test_a_failure_the_login_did_not_end_is_an_ordinary_one(
    codex: Path, events: list[dict], stderr: str
) -> None:
    outcome = judged(*events, exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")


REACHED = {
    "primary": {"used_percent": 100.0, "window_minutes": 300, "resets_at": 1_800_000_000},
    "secondary": {"used_percent": 45.0, "window_minutes": 10080, "resets_at": 1_800_100_000},
    "rate_limit_reached_type": "primary",
}


def test_a_last_token_count_that_says_a_limit_was_reached_stops_the_step_with_its_reset(
    codex: Path, tmp_path: Path
) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(50, rate_limits=REACHED))

    outcome = judged(STARTED, exit_code=1)

    assert (outcome["result"], outcome["reason"]) == ("stopped_by_plan_limit", None)
    assert outcome["reset"] == "2027-01-15T08:00:00+00:00"
    assert outcome["facts"]["plan_limits"]["five_hour"]["utilization"] == 1.0


def test_the_reset_is_that_of_the_window_the_type_names(codex: Path, tmp_path: Path) -> None:
    reached = {**REACHED, "rate_limit_reached_type": "secondary"}
    rollout_of(tmp_path / "home", stand_in_codex.token_count(50, rate_limits=reached))

    outcome = judged(STARTED, exit_code=1)

    assert outcome["result"] == "stopped_by_plan_limit"
    assert outcome["reset"] == "2027-01-16T11:46:40+00:00"


def test_an_earlier_token_count_that_reached_a_limit_no_longer_counts(
    codex: Path, tmp_path: Path
) -> None:
    clear = {**REACHED, "rate_limit_reached_type": None}
    rollout_of(
        tmp_path / "home",
        stand_in_codex.token_count(50, rate_limits=REACHED),
        stand_in_codex.token_count(60, rate_limits=clear),
    )

    outcome = judged(STARTED, exit_code=1)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")


@pytest.mark.parametrize("kind", ["turn.failed", "error"])
def test_an_error_that_names_a_usage_limit_stops_the_step(codex: Path, kind: str) -> None:
    message = "You've hit your usage limit. Try again later."
    event = (
        {"type": kind, "error": {"message": message}}
        if kind == "turn.failed"
        else {
            "type": kind,
            "message": message,
        }
    )

    outcome = judged(STARTED, event, exit_code=1)

    assert (outcome["result"], outcome["reset"]) == ("stopped_by_plan_limit", None)


def test_an_error_naming_a_usage_limit_takes_its_reset_from_the_last_reading(
    codex: Path, tmp_path: Path
) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(50, rate_limits=REACHED))
    event = {"type": "error", "message": "Usage limit reached"}

    outcome = judged(STARTED, event, exit_code=1)

    assert outcome["result"] == "stopped_by_plan_limit"
    assert outcome["reset"] == "2027-01-15T08:00:00+00:00"


def test_output_that_merely_mentions_a_limit_is_not_one(codex: Path, tmp_path: Path) -> None:
    rollout_of(
        tmp_path / "home",
        stand_in_codex.token_count(
            50,
            rate_limits=REACHED
            | {
                "rate_limit_reached_type": None,
            },
        ),
    )
    talk = stand_in_codex.agent_message("Docs: you hit your usage limit when the quota is gone.")

    done = judged(STARTED, talk, DONE)
    failed = judged(STARTED, talk, {"type": "error", "message": "tool crashed"}, exit_code=1)

    assert done["result"] == "succeeded"
    assert (failed["result"], failed["reason"]) == ("failed", "error_result")


# Captured from Codex 0.180.0 with made-up logins, and the other wordings its program holds.
UNAUTHORIZED = "workspace routing discovery unauthorized (401)"
NOT_RENEWED = "Your access token could not be refreshed. Please log out and sign in again."
NO_SESSION = (
    "Your authentication session could not be refreshed automatically. "
    "Please log out and sign in again."
)
NO_LOGIN = "Error: Not logged in. Run `codex login` or set CODEX_API_KEY."
NOISE = (
    "2027-01-01T16:34:31.573033Z ERROR codex_models_manager::manager: failed to refresh available "
    "models: unexpected status 401 Unauthorized: Your authentication token is not from a valid "
    "issuer., url: https://chatgpt.com/backend-api/codex/models"
)


def turn_failed(message: str) -> list[dict[str, Any]]:
    return [
        {"type": "error", "message": message},
        {"type": "turn.failed", "error": {"message": message}},
    ]


@pytest.mark.parametrize(
    "message",
    [
        UNAUTHORIZED,
        NOT_RENEWED,
        NOT_RENEWED.replace(".", " because your refresh token has expired.", 1),
        NO_SESSION,
        "unexpected status 401 Unauthorized: Your authentication token is not from a valid issuer.",
    ],
    ids=["unauthorized", "not-renewed", "expired-refresh-token", "no-session", "status-401"],
)
def test_a_login_that_did_not_work_is_a_reason_of_its_own(codex: Path, message: str) -> None:
    reconnecting = {"type": "error", "message": f"Reconnecting... 5/5 ({UNAUTHORIZED})"}

    outcome = judged(STARTED, reconnecting, *turn_failed(message), exit_code=1, stderr=NOISE)

    assert (outcome["result"], outcome["reason"]) == ("failed", "login_failed")
    assert outcome["message"] == message


def test_never_having_logged_in_is_said_on_standard_error_alone(codex: Path) -> None:
    stderr = f"Warning: -c/--config for web_search is deprecated.\n{NO_LOGIN}\n"

    outcome = judged(exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "login_failed")
    assert NO_LOGIN in outcome["message"]


def test_standard_errors_401_noise_is_not_a_login_that_did_not_work(codex: Path) -> None:
    crashed = judged(STARTED, exit_code=1, stderr=NOISE)
    said_otherwise = judged(STARTED, *turn_failed("tool crashed"), exit_code=1, stderr=NO_LOGIN)

    assert (crashed["result"], crashed["reason"]) == ("failed", "error_result")
    assert said_otherwise["reason"] == "error_result"


def test_a_step_killed_while_it_reconnects_is_interrupted(codex: Path) -> None:
    reconnecting = {"type": "error", "message": f"Reconnecting... 2/5 ({UNAUTHORIZED})"}

    outcome = judged(STARTED, reconnecting, exit_code=-9)

    assert (outcome["result"], outcome["reason"]) == ("failed", "interrupted")


def test_a_plan_limit_goes_before_a_login_that_did_not_work(codex: Path) -> None:
    limit = {"type": "error", "message": "You've hit your usage limit (401 Unauthorized)."}

    outcome = judged(STARTED, limit, exit_code=1)

    assert outcome["result"] == "stopped_by_plan_limit"


def test_talking_about_logins_is_not_a_login_that_did_not_work(codex: Path) -> None:
    talk = stand_in_codex.agent_message(f"The page says: {NOT_RENEWED}")

    failed = judged(STARTED, talk, {"type": "error", "message": "tool crashed"}, exit_code=1)

    assert judged(STARTED, talk, DONE)["result"] == "succeeded"
    assert failed["reason"] == "error_result"


def test_a_completed_turn_succeeded_whatever_a_reading_says(codex: Path, tmp_path: Path) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(50, rate_limits=REACHED))

    assert judged(STARTED, DONE)["result"] == "succeeded"


def test_refused_patches_are_kept_as_facts_and_fail_nothing(codex: Path, tmp_path: Path) -> None:
    rollout_of(tmp_path / "home", REFUSED)

    outcome = judged(STARTED, DONE)

    assert outcome["result"] == "succeeded"
    assert [d["tool"] for d in outcome["facts"]["permission_denials"]] == ["apply_patch"]


# --- the supervisor, end to end ------------------------------------------------------------


def supervised(directory: Path, **more: Any) -> dict[str, Any]:
    """Run an Attempt to its end as cdeck runs it, and return its outcome."""
    begin(directory, **more)
    deadline = time.monotonic() + 30
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)
    return outcome


def begin(directory: Path, **more: Any) -> None:
    repository = directory.parent / "repository"
    (repository / ".git").mkdir(parents=True, exist_ok=True)
    records.write_request(directory, request(repository, **more))
    records.start_supervisor(directory, str(FILE))


def test_a_step_runs_succeeds_and_keeps_what_codex_printed(codex: Path, tmp_path: Path) -> None:
    stand_in_codex.script(
        codex,
        lines=[
            STARTED,
            {"type": "turn.started"},
            stand_in_codex.command("ls", "a b"),
            stand_in_codex.agent_message("done"),
            DONE,
        ],
        last_message="done",
    )
    directory = tmp_path / "attempt"

    outcome = supervised(directory)

    assert outcome["result"] == "succeeded"
    assert outcome["facts"]["conversation_id"] == THREAD
    call = stand_in_codex.calls(codex)[0]
    assert call["stdin"] == "$triage do it"
    assert call["cwd"] == str(tmp_path / "repository")
    assert "-s" not in call["argv"]
    kinds = [e["kind"] for e in records.read_events(directory)]
    assert kinds == [
        "note",
        "conversation",
        "tool_use",
        "tool_result",
        "text",
        "usage",
        "turn_result",
    ]
    status = records.read_json(directory, "status.json")
    assert status is not None and status["steering"] is False
    assert not Path(call["env"]["TMPDIR"]).exists()  # cleaned up


KODI = {"name": "kodi", "command": ["kodi-mcp"], "env": {}, "grants": {}}


def test_a_step_naming_an_mcp_server_hands_codex_the_wrapped_command_required(
    codex: Path, tmp_path: Path
) -> None:
    stand_in_codex.script(codex, lines=[STARTED, DONE], last_message="done")

    outcome = supervised(tmp_path / "attempt", mcp_servers=[KODI])

    assert outcome["result"] == "succeeded", outcome
    argv = stand_in_codex.calls(codex)[0]["argv"]
    table = tomllib.loads("v=" + overrides(argv)["mcp_servers.kodi"])["v"]
    assert table["command"]
    assert table["required"] is True
    assert table["startup_timeout_sec"] == 120
    assert table["env_vars"] == [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
    ]
    assert set(table["env"]) == {"TMPDIR"}
    assert "kodi-mcp" in " ".join(table["args"])
    assert "enabled_tools" not in table and "tools" not in table  # none approved, none narrowed


def wrapped_server(**more: Any) -> dict[str, Any]:
    wrapped = {"argv": ["srt", "--", "kodi-mcp"], "env": {"TMPDIR": "/tmp/x"}}
    return {**KODI, "wrapped": wrapped, **more}


def mcp_table(built, **more: Any) -> dict[str, Any]:
    spec = built(mcp_servers=[wrapped_server(**more)])
    return tomllib.loads("v=" + overrides(spec["argv"])["mcp_servers.kodi"])["v"]


def test_the_server_table_holds_the_wrapped_argv_and_env(built) -> None:
    table = mcp_table(built)

    assert table["command"] == "srt"
    assert table["args"] == ["--", "kodi-mcp"]
    assert table["env"] == {"TMPDIR": "/tmp/x"}


def test_tools_of_a_server_are_the_only_offered_and_each_approved(built) -> None:
    table = mcp_table(built, tools=["probe", "kodi.play"])

    assert table["enabled_tools"] == ["probe", "kodi.play"]
    assert table["tools"] == {
        "probe": {"approval_mode": "approve"},
        "kodi.play": {"approval_mode": "approve"},
    }
    assert "default_tools_approval_mode" not in table


@pytest.mark.parametrize("tools", [None, []])
def test_a_server_without_tools_approves_and_narrows_nothing(built, tools) -> None:
    table = mcp_table(built, tools=tools)

    assert not {"enabled_tools", "tools", "default_tools_approval_mode"} & set(table)


def test_servers_change_nothing_else_of_the_command(built) -> None:
    without = built()["argv"]
    with_server = built(mcp_servers=[wrapped_server(tools=["probe"])])["argv"]

    named = overrides(with_server)
    assert {k: v for k, v in named.items() if not k.startswith("mcp_servers.")} == overrides(
        without
    )
    assert [w for w in with_server if w.startswith("mcp_servers.")] != []
    assert "--ignore-user-config" in with_server
    assert named["approval_policy"] == '"never"'


def test_a_server_that_was_not_wrapped_fails_the_setup(built) -> None:
    with pytest.raises(stepping.AdapterError, match="not wrapped"):
        built(mcp_servers=[KODI])


def test_a_step_with_servers_needs_unix_sockets_and_one_without_does_not(
    codex: Path, tmp_path: Path
) -> None:
    temporary = str(tmp_path / "temporary")
    plain = stepping.needs(request(tmp_path / "repository"), str(tmp_path), temporary)
    named = stepping.needs(
        request(tmp_path / "repository", mcp_servers=[wrapped_server()]), str(tmp_path), temporary
    )

    assert plain is not None and plain["unix_sockets"] is False
    assert named is not None and named["unix_sockets"] is True


def test_a_server_that_fails_to_start_ends_the_step_as_mcp_unavailable(
    codex: Path, tmp_path: Path
) -> None:
    stand_in_codex.script(
        codex,
        lines=[],
        exit_code=1,
        stderr="ERROR codex_core::session: Failed to create session: required MCP servers "
        "failed to initialize: kodi: No such file or directory (os error 2)",
    )

    outcome = supervised(tmp_path / "attempt", mcp_servers=[KODI])

    assert (outcome["result"], outcome["reason"]) == ("failed", "mcp_unavailable")
    assert outcome["message"] == (
        "The MCP server 'kodi' failed to start: No such file or directory (os error 2)."
    )


def named(*names: str) -> list[dict[str, Any]]:
    return [{"name": name, "command": ["x"], "env": {}, "grants": {}} for name in names]


def test_several_servers_that_fail_are_all_named() -> None:
    stderr = "required MCP servers failed to initialize: a: no file; b-2: timed out"
    outcome = stepping.judge(
        [], 1, None, stderr, request(Path("/tmp"), mcp_servers=named("a", "b-2"))
    )

    assert outcome["reason"] == "mcp_unavailable"
    assert "'a', 'b-2'" in outcome["message"] and "timed out" in outcome["message"]


def test_a_reason_that_looks_like_another_server_names_only_the_steps_own() -> None:
    stderr = "required MCP servers failed to initialize: kodi: handshake failed; detail: closed"
    outcome = stepping.judge([], 1, None, stderr, request(Path("/tmp"), mcp_servers=named("kodi")))

    assert outcome["message"] == (
        "The MCP server 'kodi' failed to start: handshake failed; detail: closed."
    )


def test_a_tool_name_beyond_ascii_or_with_del_is_valid_toml() -> None:
    tools = ["probe 🔍", "odd\x7fname"]
    table = stepping._server_table(
        {"name": "probe", "tools": tools, "wrapped": {"argv": ["srt"], "env": {}}}
    )

    parsed = tomllib.loads(f"t = {table}")["t"]
    assert parsed["enabled_tools"] == tools
    assert set(parsed["tools"]) == set(tools)


def test_a_step_naming_no_mcp_server_is_unchanged(codex: Path, tmp_path: Path) -> None:
    stand_in_codex.script(codex, lines=[STARTED, DONE], last_message="done")

    outcome = supervised(tmp_path / "attempt", mcp_servers=[])

    assert outcome["result"] == "succeeded", outcome
    assert len(stand_in_codex.calls(codex)) == 1


def test_a_step_that_fails_is_failed_and_says_why(codex: Path, tmp_path: Path) -> None:
    stand_in_codex.script(
        codex,
        lines=[STARTED, {"type": "turn.failed", "error": {"message": "model refused"}}],
        exit_code=1,
    )

    outcome = supervised(tmp_path / "attempt")

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")
    assert outcome["message"] == "model refused"
    assert outcome["facts"]["conversation_id"] == THREAD  # there is a conversation to look at


def test_the_conversation_id_is_known_while_the_step_still_runs(
    codex: Path, tmp_path: Path
) -> None:
    release = tmp_path / "release"
    stand_in_codex.script(codex, lines=[STARTED], wait_for=str(release))
    directory = tmp_path / "attempt"

    begin(directory)
    deadline = time.monotonic() + 30
    while not any(e["kind"] == "conversation" for e in records.read_events(directory)):
        assert time.monotonic() < deadline, "the id never came"
        time.sleep(0.02)
    assert records.read_json(directory, "outcome.json") is None  # it has not ended
    release.write_text("")
    deadline = time.monotonic() + 30
    while records.read_json(directory, "outcome.json") is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)
    event = next(e for e in records.read_events(directory) if e["kind"] == "conversation")
    assert event["id"] == THREAD


def test_a_step_that_dies_before_its_id_has_no_conversation_to_resume(
    codex: Path, tmp_path: Path
) -> None:
    stand_in_codex.script(codex, stderr="Error: login required", exit_code=1)
    directory = tmp_path / "attempt"

    outcome = supervised(directory)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")
    assert outcome["message"] == "Error: login required"
    assert outcome["facts"]["conversation_id"] is None
    assert not any(e["kind"] == "conversation" for e in records.read_events(directory))


def test_a_step_cancelled_is_interrupted_with_sigint_first(codex: Path, tmp_path: Path) -> None:
    stand_in_codex.script(codex, lines=[STARTED], wait_for=str(tmp_path / "never"), exit_code=1)
    directory = tmp_path / "attempt"
    begin(directory)
    deadline = time.monotonic() + 30
    while not any(e["kind"] == "conversation" for e in records.read_events(directory)):
        assert time.monotonic() < deadline
        time.sleep(0.02)

    (directory / "cancel").write_text(records.USER_CANCEL)
    deadline = time.monotonic() + 30
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)

    assert outcome["result"] == "cancelled"
    assert outcome["facts"]["conversation_id"] == THREAD


def waiting_codex(codex: Path, tmp_path: Path, tokens: int) -> Path:
    """A Codex that has told its thread, whose conversation file counts `tokens`, and which goes on
    until sent a signal, which it notes and exits 1 for, printing no usage.
    """
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[STARTED],
        rollouts={str(path): [{"type": "session_meta"}, stand_in_codex.token_count(tokens)]},
        wait_for=str(tmp_path / "never"),
        record_signals=True,
    )
    return tmp_path / "attempt"


def wait_for_conversation(directory: Path) -> None:
    deadline = time.monotonic() + 30
    while not any(e["kind"] == "conversation" for e in records.read_events(directory)):
        assert time.monotonic() < deadline, "the id never came"
        time.sleep(0.02)


def test_a_cancelled_step_gets_sigint_first_and_keeps_the_tokens_its_conversation_counted(
    codex: Path, tmp_path: Path
) -> None:
    directory = waiting_codex(codex, tmp_path, 4_321)
    begin(directory)
    wait_for_conversation(directory)

    (directory / "cancel").write_text(records.USER_CANCEL)
    deadline = time.monotonic() + 30
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)

    assert stand_in_codex.signals(codex) == ["SIGINT"]  # it exited at once: no SIGTERM was sent
    assert outcome["result"] == "cancelled"
    assert outcome["facts"]["conversation_id"] == THREAD
    assert outcome["facts"]["tokens_used"] == 4_321
    assert outcome["facts"]["tokens"] is None  # Codex printed no usage
    assert outcome["facts"]["cost_usd"] is None


def test_a_step_out_of_time_gets_sigint_first_and_keeps_the_tokens_its_conversation_counted(
    codex: Path, tmp_path: Path
) -> None:
    directory = waiting_codex(codex, tmp_path, 777)

    outcome = supervised(directory, limits={"minutes": 0.03, "usd": None, "turns": None})

    assert stand_in_codex.signals(codex) == ["SIGINT"]
    assert (outcome["result"], outcome["reason"]) == ("failed", "time_limit")
    assert outcome["facts"]["tokens_used"] == 777


# --- the token limit -----------------------------------------------------------------------


def conversation_path(home: Path) -> Path:
    return home / ".codex" / "sessions" / "2026" / "12" / "11" / f"rollout-2026-{THREAD}.jsonl"


def test_the_last_token_count_of_a_conversation_file_gives_its_running_totals(
    tmp_path: Path,
) -> None:
    path = rollout_of(
        tmp_path,
        {"type": "session_meta"},
        stand_in_codex.token_count(1_000),
        {"type": "event_msg", "payload": {"type": "agent_message"}},
        stand_in_codex.token_count(2_500, input_tokens=2_400),
    )

    totals = stepping.token_totals(str(path))

    assert totals == {
        "total": 2_500,
        "input": 2_400,
        "output": 5,
        "cache_read": 0,
        "reasoning": 0,
    }


def test_a_conversation_file_with_no_token_count_or_none_at_all_gives_no_totals(
    tmp_path: Path,
) -> None:
    path = rollout_of(tmp_path, {"type": "session_meta"}, {"payload": {"type": "token_count"}})

    assert stepping.token_totals(str(path)) is None
    assert stepping.token_totals(str(tmp_path / "missing.jsonl")) is None


def test_a_total_without_total_tokens_is_input_and_output(tmp_path: Path) -> None:
    record = stand_in_codex.token_count(0)
    del record["payload"]["info"]["total_token_usage"]["total_tokens"]
    record["payload"]["info"]["total_token_usage"]["input_tokens"] = 40
    path = rollout_of(tmp_path, record)

    assert (stepping.token_totals(str(path)) or {})["total"] == 45


def test_only_the_end_of_a_large_conversation_file_is_read_unless_the_total_is_further_back(
    tmp_path: Path,
) -> None:
    filler = {"type": "response_item", "payload": {"output": "x" * 5_000}}
    path = rollout_of(tmp_path, stand_in_codex.token_count(77), *[filler] * 100)

    assert path.stat().st_size > stepping.TAIL_BYTES
    assert (stepping.token_totals(str(path)) or {})["total"] == 77


def test_the_plan_limit_readings_of_a_conversation_are_its_last_token_counts(
    codex: Path, tmp_path: Path
) -> None:
    limits = {
        "primary": {"used_percent": 25.0, "window_minutes": 300, "resets_at": 1_800_000_000},
        "secondary": {"used_percent": 50, "window_minutes": 10080, "resets_at": 1_800_100_000},
    }
    rollout_of(
        tmp_path / "home",
        stand_in_codex.token_count(10, rate_limits={"primary": {"used_percent": 1}}),
        stand_in_codex.token_count(20, rate_limits=limits),
        stand_in_codex.token_count(30),  # no reading: the one before it stands
    )

    found = stepping.conversation_plan_limits(THREAD)

    assert found == {
        "five_hour": {"utilization": 0.25, "resets_at": "2027-01-15T08:00:00+00:00"},
        "seven_day": {"utilization": 0.5, "resets_at": "2027-01-16T11:46:40+00:00"},
    }
    assert stepping.conversation_plan_limits("someone-else") is None


def test_the_totals_are_found_by_the_conversation_id(codex: Path, tmp_path: Path) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(321))

    assert (stepping.conversation_token_totals(THREAD) or {})["total"] == 321
    assert stepping.conversation_token_totals("someone-else") is None


def test_polling_reports_the_tokens_used_when_they_change_and_stops_nothing_under_the_limit(
    codex: Path, tmp_path: Path
) -> None:
    path = rollout_of(tmp_path / "home", stand_in_codex.token_count(900))
    req = request(Path("/x"), limits={"minutes": 30, "tokens": 1_000})

    assert stepping.poll(req) == []  # no thread yet
    parsed(stand_in_codex.thread_started(THREAD), req)

    assert stepping.poll(req) == [{"kind": "tokens_used", "used": 900}]
    assert stepping.poll(req) == []  # unchanged
    with open(path, "a") as file:
        file.write(json.dumps(stand_in_codex.token_count(1_000)) + "\n")
    assert stepping.poll(req) == [{"kind": "tokens_used", "used": 1_000}]  # at the limit


def test_polling_ends_the_step_once_the_tokens_pass_the_limit(codex: Path, tmp_path: Path) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(1_001))
    req = request(Path("/x"), limits={"minutes": 30, "tokens": 1_000})
    parsed(stand_in_codex.thread_started(THREAD), req)

    events = stepping.poll(req)

    assert events[0] == {"kind": "tokens_used", "used": 1_001}
    assert events[1]["stop"] is True and events[1]["ended_by"] == "token_limit"


def test_without_a_token_limit_polling_never_stops_the_step(codex: Path, tmp_path: Path) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(10**9))
    req = request(Path("/x"), limits={"minutes": 30})
    parsed(stand_in_codex.thread_started(THREAD), req)

    assert not any(e.get("stop") for e in stepping.poll(req))


def test_a_step_ended_for_its_tokens_failed_as_the_token_limit_with_the_tokens_used(
    codex: Path, tmp_path: Path
) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(1_500))
    lines = [json.dumps(stand_in_codex.thread_started(THREAD))]

    outcome = stepping.judge(
        lines, 143, "token_limit", "", request(Path("/x"), limits={"minutes": 3, "tokens": 1_000})
    )

    assert (outcome["result"], outcome["reason"]) == ("failed", "token_limit")
    assert outcome["facts"]["tokens_used"] == 1_500
    assert outcome["facts"]["cost_usd"] is None
    assert "1,500" in outcome["message"] and "1,000" in outcome["message"]


def test_a_finished_step_gives_the_tokens_its_conversation_file_counted(
    codex: Path, tmp_path: Path
) -> None:
    rollout_of(tmp_path / "home", stand_in_codex.token_count(640))
    lines = [
        json.dumps(e)
        for e in (stand_in_codex.thread_started(THREAD), stand_in_codex.turn_completed())
    ]

    outcome = stepping.judge(lines, 0, None, "", request(Path("/x")))

    assert outcome["facts"]["tokens_used"] == 640


def test_the_supervisor_ends_a_step_whose_conversation_file_grows_past_the_limit(
    codex: Path, tmp_path: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [{"type": "session_meta"}]},
        grow={str(path): [stand_in_codex.token_count(n) for n in (300, 700, 1_200, 5_000)]},
        grow_pause=0.3,
        wait_for=str(tmp_path / "never"),  # it would otherwise go on, as a long step does
        exit_code=1,
    )
    directory = tmp_path / "attempt"

    started = time.monotonic()
    outcome = supervised(
        directory, limits={"minutes": 30, "usd": None, "turns": None, "tokens": 1_000}
    )

    assert time.monotonic() - started < 25
    assert (outcome["result"], outcome["reason"]) == ("failed", "token_limit")
    assert outcome["facts"]["conversation_id"] == THREAD
    used = [e["used"] for e in records.read_events(directory) if e["kind"] == "tokens_used"]
    assert used[-1] >= 1_200 and used == sorted(used)
    assert outcome["facts"]["tokens_used"] >= 1_200  # the call that passed it is counted
    assert outcome["facts"]["cost_usd"] is None


def test_a_step_under_its_token_limit_is_left_alone(codex: Path, tmp_path: Path) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
        grow={str(path): [stand_in_codex.token_count(n) for n in (300, 700)]},
        grow_pause=0.2,
        last_message='{"ok": true}',
    )

    outcome = supervised(tmp_path / "attempt", limits={"minutes": 30, "tokens": 1_000})

    assert outcome["result"] == "succeeded"
    assert outcome["facts"]["tokens_used"] == 700


@pytest.mark.parametrize(
    "stderr",
    [
        "Error: sandbox failed to start",
        "the sandbox is not available on this machine",
        "failed to create the sandbox: permission denied",
        "Error: sandbox setup failed",
    ],
)
def test_a_sandbox_that_could_not_start_is_named_in_the_words_of_the_failure(
    codex: Path, stderr: str
) -> None:
    outcome = judged(exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "sandbox_unavailable")


@pytest.mark.parametrize(
    "stderr",
    [
        "Error: the build failed; the tests passed in the sandbox but npm was not found",
        "Error: writing to /etc was refused by the sandbox, so the step could not finish",
        "Error: model overloaded (a sandbox was not involved)",
    ],
)
def test_a_failure_that_mentions_the_sandbox_in_passing_stays_an_ordinary_failure(
    codex: Path, stderr: str
) -> None:
    outcome = judged(exit_code=1, stderr=stderr)

    assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")
