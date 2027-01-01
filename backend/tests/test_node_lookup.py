"""Which `node` the Sandbox runs `srt` with, where the `node` on cdeck's PATH is a version manager's
shim (T-1211), and what a step fails as when `srt` never gets to its Agent. The `srt` here is a
script that `node` runs, as npm installs it, and both nodes are stand-ins: no test needs Node or a
version manager.
"""

import json
import os
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import stand_in_claude
import stand_in_codex

from cdeck import sandbox
from cdeck.agents import supervisor
from cdeck.agents.claude_code import stepping as claude_code
from cdeck.agents.codex import stepping as codex_code

pytestmark = pytest.mark.heavy

# Runs a script, as `node` does (in Python, as the stand-in `srt` is), and says where it is.
NODE = """#!{python}
import os, sys
if sys.argv[1] == "-p":
    print(os.path.realpath(__file__))
else:
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""
# Finds a version only if there is a real `node` on PATH too, as mise's does.
SHIM = """#!/bin/sh
IFS=:
for directory in $PATH; do
  [ "$directory" != "{here}" ] && [ -x "$directory/node" ] && exec "$directory/node" "$@"
done
echo "shim ERROR No version is set for shim: node" >&2
exit 1
"""
SERVER = {"name": "kodi", "command": ["kodi-mcp"], "env": {}, "grants": {}}


def program(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


@pytest.fixture
def real_node(tmp_path: Path) -> Path:
    return program(tmp_path / "node-26" / "bin" / "node", NODE.format(python=sys.executable))


@pytest.fixture
def stand_ins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The directory of a stand-in `claude`, `codex` and an `srt` that is a script of `node`."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    directory = stand_in_codex.install(stand_in_claude.install(tmp_path / "stand-ins" / "bin"))
    (directory / "srt").rename(directory / "srt.js")
    (directory / "srt").symlink_to(directory / "srt.js")
    return directory


def put_on_path(monkeypatch: pytest.MonkeyPatch, *directories: Path) -> None:
    monkeypatch.setenv("PATH", os.pathsep.join([*map(str, directories), "/usr/bin", "/bin"]))


@pytest.fixture
def shimmed(
    tmp_path: Path, stand_ins: Path, real_node: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """The stand-ins, with a shim ahead of the real `node` on cdeck's PATH."""
    shims = tmp_path / "shims"
    program(shims / "node", SHIM.replace("{here}", str(shims)))
    put_on_path(monkeypatch, shims, real_node.parent, stand_ins)
    return stand_ins


def outcome_of(adapter: ModuleType, tmp_path: Path, **more: Any) -> dict[str, Any]:
    """The outcome of a step that has no Grant for Node, run by the supervisor."""
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    (tree / ".git").mkdir(parents=True)
    attempt.mkdir()
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-000000000000",
        "prompt": "go",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 1, "usd": None, "turns": None, "tokens": None},
        "model": None,
        **more,
    }
    (attempt / "request.json").write_text(json.dumps(request))
    supervisor.run(str(attempt), adapter.__file__)
    return json.loads((attempt / "outcome.json").read_text())


def test_a_claude_code_step_starts_with_a_shim_first_on_path(shimmed: Path, tmp_path: Path) -> None:
    stand_in_claude.script(shimmed, lines=[stand_in_claude.init(), stand_in_claude.result()])

    outcome = outcome_of(claude_code, tmp_path)

    assert outcome["result"] == "succeeded", outcome
    [agent] = stand_in_claude.calls(shimmed)
    # Its own environment is as it was: neither the shim nor the real `node` is on its PATH.
    assert str(tmp_path / "shims") not in agent["env"]["PATH"]
    assert str(tmp_path / "node-26") not in agent["env"]["PATH"]


def test_a_codex_step_starts_with_a_shim_first_on_path_and_may_read_the_real_node(
    shimmed: Path, tmp_path: Path, real_node: Path
) -> None:
    stand_in_codex.script(
        shimmed, lines=[stand_in_codex.thread_started(), stand_in_codex.turn_completed()]
    )

    outcome = outcome_of(codex_code, tmp_path)

    assert outcome["result"] == "succeeded", outcome
    [whole] = stand_in_codex.sandboxed(shimmed)
    assert str(real_node.parent) in whole["settings"]["filesystem"]["allowRead"]


def test_verify_commands_run_with_a_shim_first_on_path(shimmed: Path, tmp_path: Path) -> None:
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    request = {
        "directory": str(tree),
        "grants": {},
        "commands": [{"run": "echo fine", "dir": "."}],
        "seconds": 30,
    }
    (attempt / "verify-request.json").write_text(json.dumps(request))

    supervisor.verify(str(attempt), claude_code.__file__)

    outcome = json.loads((attempt / "verify-outcome.json").read_text())
    assert outcome["commands"][0]["exit_code"] == 0, outcome
    assert outcome["commands"][0]["output"] == "fine"


def test_an_mcp_servers_nested_srt_gets_the_real_node_and_may_read_it(
    shimmed: Path, tmp_path: Path, real_node: Path
) -> None:
    init = stand_in_claude.init()
    init["mcp_servers"] = [{"name": "kodi", "status": "connected", "source": "dynamic"}]
    stand_in_claude.script(shimmed, lines=[init, stand_in_claude.result()])

    outcome = outcome_of(claude_code, tmp_path, mcp_servers=[SERVER])

    assert outcome["result"] == "succeeded", outcome
    entry = json.loads((tmp_path / "attempt" / "mcp.json").read_text())["mcpServers"]["kodi"]
    assert entry["command"] == str(real_node)
    [whole] = stand_in_claude.sandboxed(shimmed)
    reads = whole["settings"]["filesystem"]["allowRead"]
    assert str(real_node.parent.parent) in reads
    assert str(tmp_path) not in reads  # what holds the shim's directory


def test_a_real_node_first_on_path_is_used_also_through_a_link(
    stand_ins: Path, tmp_path: Path, real_node: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "links" / "node"
    link.parent.mkdir()
    link.symlink_to(real_node)
    reach = sandbox.reach_of({"directory": str(tmp_path)})

    for found in (real_node, link):
        put_on_path(monkeypatch, found.parent, stand_ins)
        spec = sandbox.wrap(reach, str(tmp_path), str(tmp_path / "t"))
        assert spec["argv"][:2] == [str(real_node), str(stand_ins / "srt.js")]


@pytest.mark.parametrize(
    ("script", "said"),
    [
        ("echo 'shim ERROR No version is set' >&2; exit 1", "shim ERROR No version is set"),
        ("echo installing", "installing"),  # succeeds, and names no program
        ("echo 'asking the network' >&2; sleep 60", "asking the network"),
    ],
    ids=["fails", "names-nothing", "hangs"],
)
def test_a_node_that_cant_be_asked_fails_the_step_and_says_which_and_what_to_do(
    stand_ins: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, said: str
) -> None:
    loaded = supervisor._load_sandbox()
    monkeypatch.setattr(loaded, "NODE_SECONDS", 1.0)
    monkeypatch.setattr(supervisor, "_load_sandbox", lambda: loaded)
    node = program(tmp_path / "shims" / "node", f"#!/bin/sh\n{script}\n")
    put_on_path(monkeypatch, node.parent, stand_ins)
    started = time.monotonic()

    outcome = outcome_of(claude_code, tmp_path)

    assert outcome["reason"] == "sandbox_unavailable", outcome
    for part in (str(node), said, "Put a real node on cdeck's PATH"):
        assert part in outcome["message"]
    assert stand_in_claude.calls(stand_ins) == []
    assert time.monotonic() - started < 20


def test_with_an_mcp_server_a_node_that_cant_be_asked_is_a_server_that_cant_be_contained(
    stand_ins: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = program(tmp_path / "shims" / "node", "#!/bin/sh\necho 'no version' >&2; exit 1\n")
    put_on_path(monkeypatch, node.parent, stand_ins)

    outcome = outcome_of(claude_code, tmp_path, mcp_servers=[SERVER])

    assert outcome["reason"] == "mcp_unavailable", outcome  # as without `srt` (ADR-0057)
    for part in (str(node), "no version", "Put a real node on cdeck's PATH"):
        assert part in outcome["message"]
    assert stand_in_claude.calls(stand_ins) == []


@pytest.mark.parametrize("adapter", [claude_code, codex_code], ids=["claude-code", "codex"])
def test_an_srt_that_ends_before_the_agent_starts_is_a_sandbox_that_could_not_be_used(
    shimmed: Path, tmp_path: Path, adapter: ModuleType
) -> None:
    # Words that name no sandbox, so that only the Agent's not having started tells.
    stand_in_claude.script(shimmed, sandbox_error="SyntaxError: Unexpected token 'with'")

    outcome = outcome_of(adapter, tmp_path)

    assert outcome["reason"] == "sandbox_unavailable", outcome
    assert "Unexpected token" in outcome["message"]


@pytest.mark.parametrize("adapter", [claude_code, codex_code], ids=["claude-code", "codex"])
def test_an_agent_that_started_and_failed_without_a_word_on_stdout_is_still_an_error_result(
    shimmed: Path, tmp_path: Path, adapter: ModuleType
) -> None:
    stand_in_claude.script(shimmed, stderr="Invalid API key", exit_code=1)

    outcome = outcome_of(adapter, tmp_path)

    assert outcome["reason"] == "error_result", outcome
    assert "Invalid API key" in outcome["message"]
