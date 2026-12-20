"""A Claude Code step run whole in cdeck's Sandbox (ADR-0057, T-821), against the real `srt` and
the real `claude`: its own commands can't read its login. Heavy, one tiny prompt, and skipped
where `srt` or `claude` is missing, the login isn't there to copy, or the Sandbox can't start.

The login is a copy in a scratch home that is deleted after, and nothing prints its content.
"""

import json
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from cdeck.agents import supervisor
from cdeck.agents.claude_code import stepping

MARKER = "login-marker-5d1c3e"


@pytest.fixture
def scratch_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """A home of its own with a copy of the real login and a marker file inside `.claude`."""
    real = Path.home()
    credentials = real / ".claude" / ".credentials.json"
    state = real / ".claude.json"
    if not (credentials.is_file() and state.is_file()):
        pytest.skip("Claude Code has no login here to copy")
    # Not under /tmp, where the Sandbox hides everything from commands whatever the profile says,
    # which would make this test pass for the wrong reason: a home is under /home or the like.
    home = Path(tempfile.mkdtemp(prefix=".whole-home-", dir=Path(__file__).parent))
    try:
        (home / ".claude").mkdir(mode=0o700)
        shutil.copyfile(credentials, home / ".claude" / ".credentials.json")
        shutil.copyfile(state, home / ".claude.json")
        (home / ".claude" / "marker").write_text(MARKER)
        monkeypatch.setenv("HOME", str(home))
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def with_ripgrep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude: str) -> None:
    """`srt` needs a real `rg`. Claude Code's own is a shell function, so one that runs Claude
    Code's bundled ripgrep is put on PATH, as the setup documentation says to have.
    """
    if shutil.which("rg"):
        return
    wrapper = tmp_path / "ripgrep" / "rg"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\nARGV0=rg exec {os.path.realpath(claude)} "$@"\n')
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.heavy
def test_a_command_the_wrapped_claude_code_runs_cannot_read_the_login(
    scratch_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    # What the command would print, were the login in reach: a marker, and the size of the state.
    command = 'cat "$HOME/.claude/marker"; wc -c < "$HOME/.claude.json"; echo ran-to-the-end'
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcd",
        "prompt": f"Use the Bash tool once to run exactly this command, then say done: {command}",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        "limits": {"minutes": 4, "usd": 0.5, "turns": 5},
        "model": "haiku",
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    assert '"name":"Bash"' in raw.replace(" ", "")  # the Agent did run the command
    assert "ran-to-the-end" in raw
    assert MARKER not in raw
