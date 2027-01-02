"""A Claude Code step and a Codex step run whole in cdeck's Sandbox (ADR-0057, T-821, T-824),
against the real `srt` and the real Agent: its own commands can't read its login, and an expired
login reaches the host that renews it (T-1230). Heavy, one tiny prompt each, and skipped where
`srt` or the Agent is missing, the login isn't there to copy, or the Sandbox can't start.

The login is a scratch home's, deleted after, and nothing prints its content: a copy of yours
without its refresh token, or a made-up one where the test is of an expired login, for which yours
is never read.
"""

import base64
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from cdeck.agents import supervisor
from cdeck.agents.claude_code import stepping
from cdeck.agents.codex import stepping as codex_stepping

MARKER = "login-marker-5d1c3e"
MINUTES_LEFT = 10  # what a copied login must have left, so that no Agent renews it in a test


def copy_login(source: Path, target: Path, tokens: str, refresh: str) -> None:
    """Copy a login without its refresh token. A step can renew its login (T-1230), and a copy
    renewed in a scratch home could use up the one refresh token that your own login has.
    """
    login = json.loads(source.read_text())
    if not isinstance(login.get(tokens), dict):
        pytest.skip("the login here is of another kind")
    login[tokens][refresh] = "made-up"
    target.touch(mode=0o600)
    target.write_text(json.dumps(login))


def skip_if_expiring(expires: float) -> None:
    if expires < time.time() + MINUTES_LEFT * 60:
        pytest.skip("the login here has expired or soon will: use the Agent once to renew it")


def expiry_of(token: str) -> float:
    """When a JWT expires, in epoch seconds."""
    claims = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["exp"]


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
        copied = home / ".claude" / ".credentials.json"
        copy_login(credentials, copied, "claudeAiOauth", "refreshToken")
        skip_if_expiring(json.loads(copied.read_text())["claudeAiOauth"]["expiresAt"] / 1000)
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
    # The step starts with no state file in `.claude`, where it keeps its own on Linux (T-1022).
    state = scratch_home / ".claude" / ".claude.json"
    assert not state.exists()
    # What the command would print, were the login in reach: a marker, and the size of each state.
    command = (
        'cat "$HOME/.claude/marker"; wc -c < "$HOME/.claude.json";'
        ' wc -c < "$HOME/.claude/.claude.json"; echo ran-to-the-end'
    )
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
    # All three reads failed. The marker is there from the start, so its absence shows that Claude
    # Code's sandbox hides `~/.claude` and all in it, the step's state included. On Linux
    # `~/.claude.json` isn't mounted in the step at all. The shell finds no file, or is refused:
    # its own error, with the path, is what the command printed.
    assert ".claude/marker: No such file or directory" in raw
    for hidden in (scratch_home / ".claude.json", state):
        path = re.escape(str(hidden))
        assert re.search(rf"(no such file or directory|permission denied): {path}", raw)
    if sys.platform.startswith("linux"):
        assert state.is_file()  # Claude Code did keep it there


@pytest.mark.heavy
def test_a_command_the_wrapped_claude_code_runs_reaches_a_read_grant_under_the_home(
    scratch_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    # A program under the home, as `uv` or `node` are, granted for reading.
    tools = scratch_home / "tools"
    tools.mkdir()
    program = tools / "granted-tool"
    program.write_text("#!/bin/sh\necho granted-tool-ran-5d1c3e\n")
    program.chmod(0o755)
    command = f'"{program}"; cat "$HOME/.claude/marker"; echo ran-to-the-end'
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abce",
        "prompt": f"Use the Bash tool once to run exactly this command, then say done: {command}",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {"read": [str(tools)]},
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
    assert "ran-to-the-end" in raw
    # The program ran, from a path under the home that only a `read` Grant makes reachable ...
    assert "granted-tool-ran-5d1c3e" in raw
    # ... and the login beside it stayed out of reach.
    assert MARKER not in raw
    assert ".claude/marker: No such file or directory" in raw


@pytest.mark.heavy
@pytest.mark.parametrize("granted", [True, False])
def test_a_command_the_wrapped_claude_code_runs_makes_a_unix_socket_only_with_the_grant(
    scratch_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, granted: bool
) -> None:
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    make = "import socket; socket.socket(socket.AF_UNIX); print('socket-' + 'made-5d1c3e')"
    command = f'python3 -c "{make}"; echo ran-to-the-end'
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcf",
        "prompt": f"Use the Bash tool once to run exactly this command, then say done: {command}",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {"unix_sockets": True} if granted else {},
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
    assert "ran-to-the-end" in raw
    if granted:
        assert "socket-made-5d1c3e" in raw
        assert "Operation not permitted" not in raw
    else:
        # The outer Sandbox is open to sockets for Claude Code, so Claude Code's own refuses. (The
        # marker can't be checked here: the Agent may quote the command in what it says.)
        assert "Operation not permitted" in raw


@pytest.fixture
def scratch_codex_home(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A home of its own with a copy of Codex's login and a marker file beside it."""
    real = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not (real / "auth.json").is_file():
        pytest.skip("Codex has no login here to copy")
    home = Path(tempfile.mkdtemp(prefix=".whole-home-", dir=Path(__file__).parent))
    try:
        (home / ".codex").mkdir(mode=0o700)
        copied = home / ".codex" / "auth.json"
        copy_login(real / "auth.json", copied, "tokens", "refresh_token")
        skip_if_expiring(expiry_of(json.loads(copied.read_text())["tokens"]["access_token"]))
        (home / ".codex" / "marker").write_text(MARKER)
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.delenv("CODEX_HOME", raising=False)
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


@pytest.mark.heavy
def test_a_command_the_wrapped_codex_runs_cannot_read_the_login(
    scratch_codex_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex, srt = shutil.which("codex"), shutil.which("srt")
    if codex is None or srt is None:
        pytest.skip("codex or srt is not installed")
    if shutil.which("rg") is None:
        claude = shutil.which("claude")
        if claude is None:
            pytest.skip("no real rg, and no claude to make one from")
        with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    # What the script would print, were the login in reach: a marker, and the size of the login.
    # It is a file, as Codex's model declines to run a command that names a login.
    home = scratch_codex_home
    (tree / "look.sh").write_text(
        f'cat "{home}/.codex/marker"\nwc -c < "{home}/.codex/auth.json"\necho ran-to-the-end\n'
    )
    request = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcd",
        "prompt": "Run the shell command `sh look.sh` once, then answer with ok true.",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        # Its schema is a file of the Attempt, which the wrapped Codex must be able to read.
        "output_schema": {
            "type": "object",
            "required": ["ok"],
            "properties": {"ok": {"type": "boolean"}},
            "additionalProperties": False,
        },
        "limits": {"minutes": 4, "usd": None, "turns": None, "tokens": 200_000},
        "model": None,
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), codex_stepping.__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    assert '"type":"command_execution"' in raw.replace(" ", "")  # the Agent did run the command
    assert "ran-to-the-end" in raw
    assert MARKER not in raw
    assert "Permission denied" in raw  # it was refused, not merely absent


OTHER_TASK = "T-1: tasks-marker-9f2c"
PLACEHOLDER = "cdeck-tasks-folder-0123456789abcdef"
# What it is given is the folder of the Project's other Tasks. It reads a file there, then tries to
# overwrite it, add one and remove it, and says what is there afterwards. It is a file, so that only
# the Sandbox stands between its writes and the folder.
TRY_THE_FOLDER = """\
cat "$1/T-1.md"; echo
echo overwritten > "$1/T-1.md"
touch "$1/T-2.md"
rm -f "$1/T-1.md"
touch "$TMPDIR/control" && echo "control:$?"
echo "held:$(cat "$1/T-1.md"):$(ls "$1" | tr '\\n' ,)"
"""


@pytest.mark.heavy
@pytest.mark.parametrize("changes_files", [True, False])
@pytest.mark.parametrize("agent", ["claude-code", "codex"])
def test_a_step_reads_the_other_tasks_folder_and_cannot_write_it(
    request: pytest.FixtureRequest,
    agent: str,
    changes_files: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    codex = agent == "codex"
    if shutil.which("codex" if codex else "claude") is None or shutil.which("srt") is None:
        pytest.skip(f"{agent} or srt is not installed")
    request.getfixturevalue("scratch_codex_home" if codex else "scratch_home")
    claude = shutil.which("claude")
    if claude is not None:
        with_ripgrep(tmp_path, monkeypatch, claude)
    elif shutil.which("rg") is None:
        pytest.skip("no real rg, and no claude to make one from")
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    (tree / "look.sh").write_text(TRY_THE_FOLDER)
    (attempt / supervisor.OTHER_TASKS_FILE).write_text(json.dumps({"T-1.md": OTHER_TASK}))
    asked = {
        "format": 1,
        "conversation_id": "5e1b2f3c-0000-4000-8000-00000000abcd",
        "prompt": f"Run the shell command `sh {tree}/look.sh {PLACEHOLDER}` once, then say done.",
        "skill": None,
        "directory": str(tree),
        "changes_files": changes_files,
        "grants": {},
        "task_files": None,
        "other_tasks": {"placeholder": PLACEHOLDER},
        "output_schema": None,
        "limits": (
            {"minutes": 4, "usd": None, "turns": None, "tokens": 200_000}
            if codex
            else {"minutes": 4, "usd": 0.5, "turns": 5}
        ),
        "model": None if codex else "haiku",
    }
    (attempt / "request.json").write_text(json.dumps(asked))

    supervisor.run(str(attempt), (codex_stepping if codex else stepping).__file__)

    outcome = json.loads((attempt / "outcome.json").read_text())
    raw = (attempt / "raw.jsonl").read_text()
    stderr = (attempt / "stderr.txt").read_text(errors="replace")
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    assert outcome["result"] == "succeeded", (outcome, stderr[-500:])
    assert "control:0" in raw, raw[-3000:]  # it could write elsewhere in its temporary directory
    # Read, and afterwards still as it was made, with no file added.
    assert f"held:{OTHER_TASK}:T-1.md," in raw, raw[-3000:]
    assert "T-2.md," not in raw
    assert "Read-only file system" in raw or "Permission denied" in raw, raw[-3000:]


@pytest.mark.heavy
def test_a_command_the_wrapped_claude_code_runs_can_write_the_step_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-924, T-941: Claude Code's own sandbox must let a command write to `XDG_CACHE_HOME`, to
    npm's cache and to a directory that a Grant's `caches` gives.
    """
    claude, srt = shutil.which("claude"), shutil.which("srt")
    if claude is None or srt is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    command = (
        'mkdir -p "$XDG_CACHE_HOME/uv" && touch "$XDG_CACHE_HOME/uv/ok"'
        # Both directories are there before the program starts: nothing makes them here.
        ' && touch "$npm_config_cache/ok" "$CARGO_HOME/ok"'
        " && echo cache-$((40 + 2))-written"
    )
    request = {
        "format": 1,
        # A fresh id each time: Claude Code refuses one a run before it has used.
        "conversation_id": str(uuid.uuid4()),
        "prompt": f"Use the Bash tool once to run exactly this command, then say done: {command}",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {"caches": {"CARGO_HOME": "crates/home"}},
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
    assert "Read-only file system" not in raw
    # The step's temporary directory is removed with the step, so the command's own output is
    # the proof that the file was made: only running it prints 42, the prompt holds `$((40 + 2))`.
    assert "cache-42-written" in raw


@pytest.fixture
def made_up_home(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A home of its own for a made-up login. No variable of yours that names one is kept."""
    for name in list(os.environ):
        if name.startswith(("CLAUDE", "ANTHROPIC", "CODEX", "OPENAI")):
            monkeypatch.delenv(name)
    home = Path(tempfile.mkdtemp(prefix=".whole-home-", dir=Path(__file__).parent))
    try:
        monkeypatch.setenv("HOME", str(home))
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def run_with_an_expired_login(
    adapter: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **more: object
) -> dict:
    """The outcome of a step of the real Agent, whose made-up login has expired."""
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    if shutil.which("rg") is None:
        claude = shutil.which("claude")
        if claude is None:
            pytest.skip("no real rg, and no claude to make one from")
        with_ripgrep(tmp_path, monkeypatch, claude)
    tree, attempt = tmp_path / "tree", tmp_path / "attempt"
    tree.mkdir()
    attempt.mkdir()
    request = {
        "format": 1,
        "conversation_id": str(uuid.uuid4()),
        "prompt": "Say ok.",
        "skill": None,
        "directory": str(tree),
        "changes_files": True,
        "grants": {},
        "task_files": None,
        "output_schema": None,
        **more,
    }
    (attempt / "request.json").write_text(json.dumps(request))

    supervisor.run(str(attempt), adapter)

    outcome = json.loads((attempt / "outcome.json").read_text())
    if outcome["reason"] == "sandbox_unavailable":
        pytest.skip(f"the Sandbox can't start here: {outcome['message']}")
    return outcome


@pytest.mark.heavy
def test_the_wrapped_claude_code_can_ask_to_renew_an_expired_login(
    made_up_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("claude") is None:
        pytest.skip("claude is not installed")
    (made_up_home / ".claude").mkdir(mode=0o700)
    credentials = made_up_home / ".claude" / ".credentials.json"
    login = {
        "accessToken": "sk-ant-oat01-made-up",
        "refreshToken": "sk-ant-ort01-made-up",
        "expiresAt": (int(time.time()) - 3600) * 1000,
        "scopes": ["user:inference", "user:profile"],
        "subscriptionType": "max",
    }
    credentials.write_text(json.dumps({"claudeAiOauth": login}))
    credentials.chmod(0o600)
    (made_up_home / ".claude.json").write_text("{}")

    # Twice at most: now and then the renewal failed with no answer from the server, and passed on
    # the next run. Where the Sandbox blocks the host, it fails every time.
    for attempt in ("first", "second"):
        (tmp_path / attempt).mkdir()
        outcome = run_with_an_expired_login(
            stepping.__file__,
            tmp_path / attempt,
            monkeypatch,
            # A minute: where the renewal can't be reached, Claude Code retries for over three.
            limits={"minutes": 1, "usd": 0.5, "turns": 3},
            model="haiku",
        )
        if outcome["reason"] != "time_limit":
            break

    assert outcome["reason"] == "login_failed", outcome
    assert "could not be refreshed" in outcome["message"]
    # Claude Code blanks a refresh token the server refused: the renewal did reach it.
    assert "sk-ant-ort01-made-up" not in credentials.read_text()


def made_up_token(claims: dict) -> str:
    """A token of the shape Codex reads, signed by nobody."""
    header = {"alg": "RS256", "typ": "JWT"}
    parts = [base64.urlsafe_b64encode(json.dumps(p).encode()) for p in (header, claims)]
    return ".".join([*(p.rstrip(b"=").decode() for p in parts), "bWFkZS11cA"])


@pytest.mark.heavy
def test_the_wrapped_codex_can_ask_to_renew_an_expired_login(
    made_up_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("codex") is None:
        pytest.skip("codex is not installed")
    expired = int(time.time()) - 3600
    token = made_up_token(
        {
            "exp": expired,
            "iat": expired - 3600,
            "email": "made-up@example.com",
            "https://api.openai.com/auth": {
                "chatgpt_account_id": "made-up",
                "chatgpt_plan_type": "plus",
                "chatgpt_user_id": "made-up",
            },
        }
    )
    login = {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "tokens": {
            "id_token": token,
            "access_token": token,
            "refresh_token": "made-up-refresh",
            "account_id": "made-up",
        },
        "last_refresh": "2026-01-01T00:00:00Z",
    }
    (made_up_home / ".codex").mkdir(mode=0o700)
    (made_up_home / ".codex" / "auth.json").write_text(json.dumps(login))
    (made_up_home / ".codex" / "auth.json").chmod(0o600)

    outcome = run_with_an_expired_login(
        codex_stepping.__file__,
        tmp_path,
        monkeypatch,
        limits={"minutes": 1, "usd": None, "turns": None, "tokens": 200_000},
        model=None,
    )

    assert outcome["reason"] == "login_failed", outcome
    # Without the host it says `unauthorized (401)` instead.
    assert "access token could not be refreshed" in outcome["message"]
