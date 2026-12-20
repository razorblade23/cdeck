"""An MCP server of a step, wrapped and started under the real `srt` (ADR-0058, T-827). Heavy,
and skipped where `srt` can't start. One test is Claude-free: a tiny stdio server answers a tool
call and shows what it cannot do. The other runs the real Claude Code whole in the Sandbox with
one tiny prompt, and has it call a tool of that server, which fetches a throwaway HTTP server on
a granted address: the nested `srt`'s traffic going through the outer one's proxy.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import stand_in_claude  # noqa: F401  (keeps the import order of the sibling heavy tests)
from test_sandbox import listeners  # noqa: F401  (a fixture)
from test_whole_agent_sandbox import (  # noqa: F401
    scratch_codex_home,
    scratch_home,
    with_ripgrep,
)

from cdeck import sandbox
from cdeck.agents import supervisor
from cdeck.agents.claude_code import stepping
from cdeck.agents.codex import stepping as codex_stepping

PYTHON = "/usr/bin/python3"

# A stdio MCP server in a few lines: `probe` tries to write in the directory it runs in, and to
# fetch `PROBE_URL` and `PROBE_OTHER_URL` through the proxy that its Sandbox gives it.
SERVER = r"""
import json, os, sys, time, urllib.request

def fetch(url):
    if not url:
        return None
    try:
        return urllib.request.urlopen(url, timeout=10).read().decode()
    except Exception as error:
        return "failed: " + type(error).__name__

def probe():
    try:
        open("written-by-the-server", "w").write("x")
        wrote = True
    except OSError:
        wrote = False
    return {"wrote": wrote, "cwd": os.getcwd(), "home": os.environ.get("HOME"),
            "granted": fetch(os.environ.get("PROBE_URL")),
            "other": fetch(os.environ.get("PROBE_OTHER_URL"))}

for line in sys.stdin:
    message = json.loads(line)
    method, id_ = message.get("method"), message.get("id")
    if id_ is None:
        continue
    if method == "initialize":
        time.sleep(float(os.environ.get("PROBE_DELAY", "0")))
        result = {"protocolVersion": message["params"]["protocolVersion"],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "probe", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "probe", "description": "Probe what the server can reach.",
                             "inputSchema": {"type": "object", "properties": {}}}]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": json.dumps(probe())}]}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": id_, "result": result}), flush=True)
"""


def require_srt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    claude = shutil.which("claude")
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    if claude:
        with_ripgrep(tmp_path, monkeypatch, claude)
    elif shutil.which("rg") is None:
        pytest.skip("no real rg")


@pytest.mark.heavy
def test_a_wrapped_server_answers_a_tool_call_and_cannot_write_or_reach_beyond_its_grants(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    listeners: tuple[str, int, int],  # noqa: F811
) -> None:
    require_srt(tmp_path, monkeypatch)
    address, granted, ungranted = listeners
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "server.py").write_text(SERVER)
    server = {
        "command": [PYTHON, "server.py"],
        "env": {
            "PROBE_URL": f"http://{address}:{granted}/",
            "PROBE_OTHER_URL": f"http://{address}:{ungranted}/",
        },
        "grants": {"domains": [f"{address}:{granted}"]},
    }
    # A step that changes files: the server still may not write its directory.
    # Short, as `srt` makes its sockets in it, and a socket's path has a low length limit.
    scratch = tempfile.mkdtemp(prefix="cdeck-step-")
    wrapped = sandbox.wrap_server(server, str(tree), scratch)
    process = subprocess.Popen(
        wrapped["argv"],
        cwd=tree,
        # As the Agent starts it, with the `env` of its MCP configuration.
        env={**os.environ, **wrapped["env"]},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    def call(id_: int, method: str, params: dict) -> dict:
        assert process.stdin and process.stdout
        request = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        return json.loads(process.stdout.readline())

    try:
        try:
            call(1, "initialize", {"protocolVersion": "2024-11-05"})
        except json.JSONDecodeError:
            pytest.skip(f"The sandbox can't start here: {process.stderr.read()[-200:]}")  # type: ignore[union-attr]
        reply = call(2, "tools/call", {"name": "probe", "arguments": {}})
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()  # type: ignore[union-attr]

    answer = json.loads(reply["result"]["content"][0]["text"])
    assert answer["granted"] == "granted"
    assert answer["other"] is not None and "ungranted" not in answer["other"]
    assert answer["wrote"] is False
    assert not (tree / "written-by-the-server").exists()
    assert answer["cwd"] == str(tree)
    assert answer["home"] != os.path.expanduser("~")


@pytest.mark.heavy
def test_claude_code_whole_in_the_sandbox_calls_a_tool_of_its_nested_server_that_fetches(
    scratch_home: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    listeners: tuple[str, int, int],  # noqa: F811,
) -> None:
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    address, granted, ungranted = listeners
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    (tree / "server.py").write_text(SERVER)
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcd",
        "prompt": "Call the tool probe of the MCP server probe once, then say done.",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 4, "usd": 0.5, "turns": 5},
        "model": "haiku",
        "mcp_servers": [
            {
                "name": "probe",
                "command": [PYTHON, "server.py"],
                "env": {
                    "PROBE_URL": f"http://{address}:{granted}/",
                    "PROBE_OTHER_URL": f"http://{address}:{ungranted}/",
                },
                "grants": {"domains": [f"{address}:{granted}"], "read": [], "unix_sockets": False},
                "tools": None,
            }
        ],
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    assert "mcp__probe__probe" in raw  # the Agent called the tool of the nested server
    # What the server answered, which the stream holds as the tool's result.
    assert '\\"granted\\":\\"granted\\"' in raw.replace(" ", ""), raw[-1500:]
    assert '\\"wrote\\":false' in raw.replace(" ", "")
    assert not (tree / "written-by-the-server").exists()
    assert "ungranted" not in raw.replace("PROBE_OTHER", "")


@pytest.mark.heavy
def test_codex_whole_in_the_sandbox_calls_a_tool_of_its_nested_server_that_fetches(
    scratch_codex_home: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    listeners: tuple[str, int, int],  # noqa: F811
) -> None:
    """The same, for Codex (T-831): the server is `required`, and its one tool is approved by
    `tools:`, as Codex runs with `approval_policy="never"` and would refuse it otherwise.
    """
    codex, srt = shutil.which("codex"), shutil.which("srt")
    if codex is None or srt is None:
        pytest.skip("codex or srt is not installed")
    require_srt(tmp_path, monkeypatch)
    address, granted, ungranted = listeners
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    (tree / "server.py").write_text(SERVER)
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcf",
        "prompt": "Call the tool probe of the MCP server probe once, then say done.",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 4, "usd": None, "turns": None, "tokens": 200_000},
        "model": None,
        "mcp_servers": [
            {
                "name": "probe",
                "command": [PYTHON, "server.py"],
                "env": {
                    "PROBE_URL": f"http://{address}:{granted}/",
                    "PROBE_OTHER_URL": f"http://{address}:{ungranted}/",
                },
                "grants": {"domains": [f"{address}:{granted}"], "read": [], "unix_sockets": False},
                "tools": ["probe"],
            }
        ],
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), codex_stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["reason"] != "mcp_unavailable", (outcome, stderr[-500:])
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    squeezed = raw.replace(" ", "")
    assert '"type":"mcp_tool_call"' in squeezed  # the Agent called the tool of the nested server
    assert '\\"granted\\":\\"granted\\"' in squeezed, raw[-1500:]
    assert '\\"wrote\\":false' in squeezed
    assert not (tree / "written-by-the-server").exists()
    assert '\\"other\\":\\"failed:' in squeezed  # the ungranted address was refused
    assert "ungranted" not in raw.replace("PROBE_OTHER", "")


@pytest.mark.heavy
def test_claude_code_waits_for_a_nested_server_that_is_slow_to_start(
    scratch_home: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A server that answers `initialize` after 40 s, longer than Claude Code waits by default,
    is `connected` in the `init` message: the step sets `MCP_TIMEOUT` (T-833).
    """
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    (tree / "server.py").write_text(SERVER)
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abce",
        "prompt": "Say done. Do not call any tool.",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 4, "usd": 0.5, "turns": 3},
        "model": "haiku",
        "mcp_servers": [
            {
                "name": "probe",
                "command": [PYTHON, "server.py"],
                "env": {"PROBE_DELAY": "40"},
                "grants": {"domains": [], "read": [], "unix_sockets": False},
                "tools": None,
            }
        ],
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["reason"] != "mcp_unavailable", (outcome, stderr[-500:])
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    init = next(
        json.loads(line) for line in raw.splitlines() if '"subtype":"init"' in line.replace(" ", "")
    )
    assert [(s["name"], s["status"]) for s in init["mcp_servers"]] == [("probe", "connected")]
