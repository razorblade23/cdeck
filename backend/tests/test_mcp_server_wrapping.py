"""An MCP server of a Claude Code step (ADR-0058, T-827): wrapped by the Sandbox with its own
Grants, written into `--mcp-config`, allowed in the settings, and its reach allowed in the
Agent's outer Sandbox. Fast tests with the stand-in `claude` and `srt`; the real ones are in
`test_mcp_server_sandbox.py`.
"""

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import stand_in_claude

from cdeck import sandbox
from cdeck.agents import supervisor
from cdeck.agents.claude_code import stepping
from cdeck.workflows.mcp_servers import servers_of

SERVER = {
    "name": "kodi",
    "command": ["uv", "run", "kodi-mcp"],
    "env": {"KODI_URL": "http://172.30.0.21:8080"},
    "grants": {"domains": ["172.30.0.21:8080", "pypi.org"], "read": ["/opt/kodi"]},
}


def request(tree: Path, **more: Any) -> dict[str, Any]:
    return {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-000000000000",
        "prompt": "go",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {"domains": ["step.test"]},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 4, "usd": 1, "turns": 2},
        "model": None,
        **more,
    }


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    directory = tmp_path / "tree"
    (directory / ".git").mkdir(parents=True)
    return directory


def run_step(claude: Path, tmp_path: Path, tree: Path, **more: Any) -> Path:
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    (attempt / "request.json").write_text(json.dumps(request(tree, **more)))
    stand_in_claude.script(claude, lines=[])
    supervisor.run(str(attempt), stepping.__file__)
    return attempt


def test_the_servers_a_step_names_are_resolved_with_their_own_grants_only() -> None:
    document = {
        "grants": {
            "net": {"domains": ["a.test"], "web_tools": True, "command_minutes": 9},
            "files": {"read": ["/x"], "unix_sockets": True},
        },
        "mcp_servers": {
            "one": {"command": ["a"], "grants": ["net", "files"], "tools": ["t"]},
            "two": {"command": ["b"]},
        },
    }

    assert servers_of(document, ["one", "gone"]) == [
        {
            "name": "one",
            "command": ["a"],
            "env": {},
            "grants": {"domains": ["a.test"], "read": ["/x"], "unix_sockets": True},
            "tools": ["t"],
        }
    ]
    assert servers_of(document, []) == []


def test_a_server_is_wrapped_with_its_own_reach_and_the_directory_stays_read_only(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    scratch = tmp_path / "server-0"

    wrapped = sandbox.wrap_server(SERVER, str(tree), str(scratch))

    settings = json.loads((scratch / "srt-settings.json").read_text())
    filesystem = settings["filesystem"]
    assert settings["network"]["allowedDomains"] == ["172.30.0.21:8080", "pypi.org"]
    assert "allowNestedUserNamespaces" not in settings
    # The directory, though the step changes files, is read only; its private temporary is not.
    assert str(tree) not in filesystem["allowWrite"] and str(tree) in filesystem["allowRead"]
    assert str(tree / ".git") not in filesystem["allowWrite"]
    assert filesystem["allowWrite"] == [str(scratch / "tmp")]
    assert "/opt/kodi" in filesystem["allowRead"]
    argv = wrapped["argv"]
    # The command follows `env`, set after `srt`, with a home and a temporary directory of its own.
    assert argv[argv.index("cdeck-sandbox") + 1 : argv.index("cdeck-sandbox") + 4] == [
        "env",
        "-C",
        str(tree),
    ]
    assert argv[-3:] == SERVER["command"]
    assert "KODI_URL=http://172.30.0.21:8080" in argv
    assert f"HOME={scratch / 'tmp' / 'home'}" in argv
    assert f"TMPDIR={scratch / 'tmp'}" in argv
    # The server's `srt` is a node process outside its Sandbox: it gets only its `TMPDIR`.
    assert wrapped["env"] == {"TMPDIR": str(scratch / "tmp")}


def test_a_server_gets_a_cache_of_its_own_in_its_private_temporary_directory(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    scratch = tmp_path / "server-0"

    wrapped = sandbox.wrap_server(SERVER, str(tree), str(scratch))

    cache = scratch / "tmp" / "cache"
    assert cache.is_dir() and cache.stat().st_mode & 0o777 == 0o700
    assert f"XDG_CACHE_HOME={cache}" in wrapped["argv"]
    npm = cache / "npm"
    assert npm.is_dir() and npm.stat().st_mode & 0o777 == 0o700
    assert f"npm_config_cache={npm}" in wrapped["argv"]


def test_a_server_does_not_inherit_the_variables_of_the_steps_caches(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    server = {**SERVER, "env": {"GOMODCACHE": "/srv/go"}}
    request = {
        "directory": str(tree),
        "mcp_servers": [server],
        "grants": {"caches": {"CARGO_HOME": "cargo", "GOMODCACHE": "go"}},
    }
    adapter = SimpleNamespace(TAKES_MCP_SERVERS=True)

    wrapped = supervisor._with_wrapped_servers(adapter, request, str(tmp_path), str(tmp_path))

    argv = wrapped["mcp_servers"][0]["wrapped"]["argv"]
    started = argv[argv.index("cdeck-sandbox") + 1 : -len(SERVER["command"])]
    inherited = {"PATH": os.environ["PATH"], "CARGO_HOME": "/step/cargo", "GOMODCACHE": "/step/go"}
    seen = subprocess.run(
        [*started, "env"], env=inherited, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert not [line for line in seen if line.startswith("CARGO_HOME=")]
    assert "GOMODCACHE=/srv/go" in seen  # the server's own `env` still counts


@pytest.mark.usefixtures("claude")  # for the stand-in `srt` beside it
def test_a_servers_env_never_reaches_the_env_of_its_srt(tree: Path, tmp_path: Path) -> None:
    server = {
        **SERVER,
        "env": {"NODE_OPTIONS": "--require /x.js", "LD_PRELOAD": "/x.so", "KODI_URL": "u"},
    }
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    wrapped = sandbox.wrap_server(server, str(tree), str(scratch))

    assert set(wrapped["env"]) == {"TMPDIR"}
    # Set after `srt`, inside the server's Sandbox.
    assert "NODE_OPTIONS=--require /x.js" in wrapped["argv"]
    assert "LD_PRELOAD=/x.so" in wrapped["argv"]


def test_an_adapter_that_cannot_start_servers_refuses_a_step_that_names_them() -> None:
    named = {"mcp_servers": [{"name": "kodi", "command": ["x"]}], "directory": "/tmp"}
    plain = SimpleNamespace(__file__="/agents/ollama/stepping.py")
    reasoned = SimpleNamespace(MCP_UNSUPPORTED="Codex is not supported yet")

    with pytest.raises(supervisor.McpUnavailable, match="'kodi'.*ollama"):
        supervisor._with_wrapped_servers(plain, named, "/tmp", "/tmp")  # type: ignore[arg-type]
    with pytest.raises(supervisor.McpUnavailable, match="Codex is not supported yet"):
        supervisor._with_wrapped_servers(reasoned, named, "/tmp", "/tmp")  # type: ignore[arg-type]


def test_a_step_with_servers_writes_mcp_config_and_allows_their_tools(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    attempt = run_step(claude, tmp_path, tree, mcp_servers=[SERVER])

    (call,) = stand_in_claude.calls(claude)
    argv = call["argv"]
    assert "--strict-mcp-config" in argv  # `.mcp.json` and the user's own stay ignored
    config_path = argv[argv.index("--mcp-config") + 1]
    assert config_path == str(attempt / "mcp.json")
    assert (attempt / "mcp.json").stat().st_mode & 0o077 == 0
    server = json.loads((attempt / "mcp.json").read_text())["mcpServers"]["kodi"]
    assert server["type"] == "stdio"
    assert server["command"] == sandbox_argv_head(claude)
    assert server["args"][-3:] == SERVER["command"]
    assert "KODI_URL" not in server["env"]  # set after `srt`, inside the server's Sandbox
    assert server["env"]["TMPDIR"].endswith("/server-0/tmp")  # the server's own, for its srt
    assert "mcp__kodi__*" in call["settings"]["permissions"]["allow"]
    assert "Bash" in call["settings"]["permissions"]["allow"]


def test_a_servers_tools_list_narrows_what_the_step_may_call(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    run_step(
        claude,
        tmp_path,
        tree,
        mcp_servers=[
            {**SERVER, "tools": ["status", "rpc"]},
            {**SERVER, "name": "other", "tools": None},
        ],
    )

    (call,) = stand_in_claude.calls(claude)
    allow = call["settings"]["permissions"]["allow"]
    assert "mcp__kodi__status" in allow
    assert "mcp__kodi__rpc" in allow
    assert "mcp__kodi__*" not in allow
    assert "mcp__other__*" in allow  # no `tools:`: all of them


def sandbox_argv_head(claude: Path) -> str:
    """What starts a wrapped server: the stand-in `srt`, which the Sandbox found on PATH."""
    return str(claude / "srt")


def test_the_outer_sandbox_allows_what_the_servers_reach_and_what_srt_inside_needs(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    run_step(claude, tmp_path, tree, mcp_servers=[SERVER])

    outer = stand_in_claude.sandboxed(claude)[-1]  # the Agent's: the servers' srt is never run
    settings = outer["settings"]
    assert {"172.30.0.21:8080", "pypi.org", "step.test", "api.anthropic.com"} <= set(
        settings["network"]["allowedDomains"]
    )
    reads = settings["filesystem"]["allowRead"]
    assert "/opt/kodi" in reads
    assert str(claude / "srt") in reads and str(claude / "rg") in reads
    assert str(tmp_path / "attempt" / "mcp.json") in reads
    assert str(tree) in settings["filesystem"]["allowWrite"]  # the step's own reach is as it was


def test_a_step_without_servers_is_what_it_was(claude: Path, tmp_path: Path, tree: Path) -> None:
    attempt = run_step(claude, tmp_path, tree)

    (call,) = stand_in_claude.calls(claude)
    assert "--mcp-config" not in call["argv"]
    assert call["settings"]["permissions"]["allow"] == ["Bash", f"Edit(/{tree}/**)"]
    assert not (attempt / "mcp.json").exists()
    settings = stand_in_claude.sandboxed(claude)[-1]["settings"]
    assert settings["network"]["allowedDomains"] == [
        "step.test",
        "api.anthropic.com",
        "*.anthropic.com",
        "platform.claude.com",
    ]
    assert str(claude / "srt") not in settings["filesystem"]["allowRead"]


def test_a_server_that_cannot_be_wrapped_stops_the_step_before_the_agent_runs(
    claude: Path, tmp_path: Path, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (claude / "srt").unlink()
    monkeypatch.setenv("PATH", str(claude))  # no other srt
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    (attempt / "request.json").write_text(json.dumps(request(tree, mcp_servers=[SERVER])))

    supervisor.run(str(attempt), stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    assert outcome["reason"] == "mcp_unavailable", outcome
    assert "kodi" in outcome["message"] and "srt" in outcome["message"]
    assert stand_in_claude.calls(claude) == []


def stream_with(*statuses: tuple[str, str]) -> list[dict[str, Any]]:
    init = stand_in_claude.init()
    init["mcp_servers"] = [{"name": n, "status": s, "source": "dynamic"} for n, s in statuses]
    return [init, stand_in_claude.result({"outcome": "x"})]


def outcome_of(claude: Path, tmp_path: Path, tree: Path, lines: list, **more: Any) -> dict:
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    (attempt / "request.json").write_text(json.dumps(request(tree, **more)))
    stand_in_claude.script(claude, lines=lines)
    supervisor.run(str(attempt), stepping.__file__)
    return json.loads((attempt / "outcome.json").read_text())


def test_a_server_the_init_message_reports_failed_ends_the_step_as_mcp_unavailable(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    lines = stream_with(("kodi", "failed"))

    outcome = outcome_of(claude, tmp_path, tree, lines, mcp_servers=[SERVER])

    assert (outcome["result"], outcome["reason"]) == ("failed", "mcp_unavailable")
    assert "kodi" in outcome["message"] and "failed" in outcome["message"]


def test_a_server_the_init_message_does_not_report_is_not_connected(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    outcome = outcome_of(claude, tmp_path, tree, stream_with(), mcp_servers=[SERVER])

    assert outcome["reason"] == "mcp_unavailable"
    assert "kodi" in outcome["message"]


def test_a_step_whose_servers_are_all_connected_goes_on(
    claude: Path, tmp_path: Path, tree: Path
) -> None:
    lines = stream_with(("kodi", "connected"))

    outcome = outcome_of(claude, tmp_path, tree, lines, mcp_servers=[SERVER])

    assert outcome["result"] == "succeeded", outcome


@pytest.mark.heavy
def test_a_dispatched_step_gets_the_servers_it_names_with_their_own_grants_in_its_request(
    client, session_host, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
    from test_agent_step_runs import succeeds
    from test_projects import make_project
    from test_tasks import make_task
    from workflow_helpers import write_workflow

    from cdeck.workflows import records

    project = make_project(client, tmp_path, "mine")
    text = TRIAGE_LOCAL.replace(
        "    changes_files: false\n",
        "    changes_files: false\n    grants: [step]\n    mcp_servers: [kodi, other]\n",
    ).replace(
        "steps:\n",
        "grants:\n  step: {{domains: [step.test], web_tools: true, command_minutes: 5}}\n"
        "  net: {{domains: [kodi.test], read: [/opt/kodi], unix_sockets: true}}\n"
        "mcp_servers:\n"
        "  kodi: {{command: [uv, run, kodi], env: {{URL: 'http://kodi.test'}}, grants: [net]}}\n"
        "  other: {{command: [x]}}\n"
        "  unused: {{command: [y]}}\n"
        "steps:\n",
    )
    write_workflow(workflows, "triage", text, projects="mine")
    task_id = make_task(client, project["id"], "a")["id"]
    succeeds(claude)

    run = finished(client, dispatched(client, task_id, "triage")["id"])

    request = records.read_json(attempt_directory(run), "request.json")
    kodi, other = request["mcp_servers"]
    assert kodi == {
        "name": "kodi",
        "command": ["uv", "run", "kodi"],
        "env": {"URL": "http://kodi.test"},
        # The server's own Grants only; the step's are not added.
        "grants": {"domains": ["kodi.test"], "read": ["/opt/kodi"], "unix_sockets": True},
        "tools": None,
    }
    assert other["grants"] == {"domains": [], "read": [], "unix_sockets": False}
    assert request["grants"]["domains"] == ["step.test"]
    assert "wrapped" not in kodi  # in memory only: the supervisor adds it, `request.json` stays
    (call,) = stand_in_claude.calls(claude)
    assert "--mcp-config" in call["argv"]
    assert {"mcp__kodi__*", "mcp__other__*"} <= set(call["settings"]["permissions"]["allow"])
