"""The Sandbox (ADR-0057) by itself: what it gives back for a reach, and, in the heavy test, what
a program wrapped by a real `srt` can and can't reach.
"""

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import stand_in_claude
from test_whole_agent_sandbox import with_ripgrep

from cdeck import sandbox
from cdeck.agents.claude_code import stepping


@pytest.fixture
def short_temporary() -> Iterator[Path]:
    """The temporary directory of a program in the real Sandbox."""
    # A short one of its own, not in `tmp_path`: `srt` puts its sockets in it, and a socket path
    # has a low length limit.
    directory = tempfile.mkdtemp(prefix="cdeck-srt-")
    try:
        yield Path(directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def require_sandbox(probe: subprocess.CompletedProcess[str]) -> None:
    """Fails the test if the probe shows that the real Sandbox can't start, or skips it inside
    another Sandbox, where a second one may not be able to.
    """
    if probe.returncode == 0:
        return
    reason = f"The sandbox can't start here: {probe.stderr.strip()[-200:]}"
    if os.environ.get("SANDBOX_RUNTIME"):  # `srt` sets it for what it runs
        pytest.skip(reason)
    pytest.fail(reason)


def probed(returncode: int) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, "", "Error: no bridge sockets\n")


@pytest.mark.parametrize("inside", [True, False])
def test_a_sandbox_that_starts_lets_the_test_run(
    monkeypatch: pytest.MonkeyPatch, inside: bool
) -> None:
    if inside:
        monkeypatch.setenv("SANDBOX_RUNTIME", "1")
    else:
        monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)

    require_sandbox(probed(0))


def test_a_sandbox_that_cant_start_inside_another_skips_the_test_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SANDBOX_RUNTIME", "1")

    with pytest.raises((pytest.skip.Exception, pytest.fail.Exception)) as raised:
        require_sandbox(probed(1))

    assert raised.type is pytest.skip.Exception
    assert "Error: no bridge sockets" in str(raised.value)


def test_a_sandbox_that_cant_start_outside_any_other_fails_the_test_with_srts_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)

    with pytest.raises((pytest.skip.Exception, pytest.fail.Exception)) as raised:
        require_sandbox(probed(1))

    assert raised.type is pytest.fail.Exception
    assert "Error: no bridge sockets" in str(raised.value)


@pytest.mark.heavy
def test_an_installed_srt_runs_under_cdecks_node_and_can_read_its_own_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package, bin_directory = tmp_path / "package", tmp_path / "bin"
    (package / "dist").mkdir(parents=True)
    bin_directory.mkdir()
    stand_in_claude.install_srt_programs(bin_directory)
    for program in (package / "dist" / "cli.js", bin_directory / "node"):
        program.write_text('#!/bin/sh\necho "$0"\n')  # a `node` says where it is
        program.chmod(0o755)
    (bin_directory / "srt").symlink_to(package / "dist" / "cli.js")
    monkeypatch.setenv("PATH", str(bin_directory))
    reach = sandbox.reach_of({"directory": str(tmp_path)})

    spec = sandbox.wrap(reach, str(tmp_path), str(tmp_path / "t"))

    assert spec["argv"][:2] == [str(bin_directory / "node"), str(package / "dist" / "cli.js")]
    settings = json.loads((tmp_path / "srt-settings.json").read_text())
    assert str(package) in settings["filesystem"]["allowRead"]

    (bin_directory / "srt").unlink()
    with pytest.raises(sandbox.SandboxError, match="srt is not installed"):
        sandbox.wrap(reach, str(tmp_path), str(tmp_path / "t"))


@pytest.mark.skipif(not sandbox.REQUIRED_PROGRAMS[1:], reason="needs bwrap and socat: Linux")
@pytest.mark.parametrize("missing", sandbox.REQUIRED_PROGRAMS)
def test_a_program_that_srt_needs_and_is_not_on_path_is_named_up_front(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    (bin_directory / "srt").write_text("")
    (bin_directory / "srt").chmod(0o755)
    stand_in_claude.install_srt_programs(bin_directory)
    (bin_directory / missing).unlink()
    monkeypatch.setenv("PATH", str(bin_directory))
    reach = sandbox.reach_of({"directory": str(tmp_path)})

    with pytest.raises(sandbox.SandboxError, match=rf"^{missing},"):
        sandbox.wrap(reach, str(tmp_path), str(tmp_path / "t"))


def test_the_task_files_are_read_only_and_the_grants_are_the_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    (bin_directory / "srt").write_text("")
    (bin_directory / "srt").chmod(0o755)
    stand_in_claude.install_srt_programs(bin_directory)
    monkeypatch.setenv("PATH", str(bin_directory))
    tree, files, tools = tmp_path / "tree", tmp_path / "files", tmp_path / "tools"
    request = {
        "directory": str(tree),
        "task_files": str(files),
        "grants": {"domains": ["10.0.0.5:8080"], "read": [str(tools)], "unix_sockets": True},
    }

    sandbox.wrap(sandbox.reach_of(request), str(tmp_path), str(tmp_path / "t"))

    settings = json.loads((tmp_path / "srt-settings.json").read_text())
    assert settings["network"]["allowedDomains"] == ["10.0.0.5:8080"]
    assert settings["network"]["allowAllUnixSockets"] is True
    filesystem = settings["filesystem"]
    assert str(files) in filesystem["allowRead"] and str(files) in filesystem["denyWrite"]
    assert str(tools) in filesystem["allowRead"] and str(tools) not in filesystem["allowWrite"]
    assert str(tree) in filesystem["allowWrite"]
    denied = filesystem["denyWrite"]
    assert f"{tree}/.claude" in denied
    for name in ("commands", "agents"):
        assert denied.index(f"{tree}/.claude/{name}") < denied.index(f"{tree}/.claude")


def test_a_program_gets_a_cache_inside_its_private_temporary_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    (bin_directory / "srt").write_text("")
    (bin_directory / "srt").chmod(0o755)
    stand_in_claude.install_srt_programs(bin_directory)
    monkeypatch.setenv("PATH", str(bin_directory))
    monkeypatch.setenv("XDG_CACHE_HOME", "/home/me/.cache")
    tree, temporary = tmp_path / "tree", tmp_path / "t"
    (tree / ".git").mkdir(parents=True)
    temporary.mkdir()
    reach = sandbox.reach_of({"directory": str(tree), "grants": {}})

    spec = sandbox.wrap(reach, str(tmp_path), str(temporary))

    assert spec["env"]["XDG_CACHE_HOME"] == str(temporary / "cache")
    assert spec["env"]["npm_config_cache"] == str(temporary / "cache" / "npm")

    cached = sandbox.wrap(
        reach, str(tmp_path), str(temporary), caches={"CARGO_HOME": "cargo", "GOMODCACHE": "go/mod"}
    )

    assert cached["env"] == spec["env"] | {
        "CARGO_HOME": str(temporary / "cache" / "cargo"),
        "GOMODCACHE": str(temporary / "cache" / "go" / "mod"),
    }
    # Without `caches`, npm's is the one variable beside those a program always had.
    assert set(spec["env"]) <= {
        "HOME",
        "USER",
        "LANG",
        "PATH",
        "TMPDIR",
        "CLAUDE_CODE_TMPDIR",
        "XDG_CACHE_HOME",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
        "npm_config_cache",
    }


def test_an_agents_needs_are_added_to_its_process_alone_and_a_read_only_step_reads_the_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    (bin_directory / "srt").write_text("")
    (bin_directory / "srt").chmod(0o755)
    stand_in_claude.install_srt_programs(bin_directory)
    monkeypatch.setenv("PATH", str(bin_directory))
    tree = tmp_path / "tree"
    (tree / ".git").mkdir(parents=True)
    request = {"directory": str(tree), "changes_files": False, "grants": {"domains": ["a.test"]}}
    needs = sandbox.needs_of(
        {
            "read": ["/opt/agent"],
            "write": ["/home/me/.agent"],
            "domains": ["api.agent.test"],
            "unix_sockets": True,
            "env": {"TMPDIR": "/t"},
        }
    )

    plain = sandbox.wrap(sandbox.reach_of(request), str(tmp_path), str(tmp_path / "t"))
    plain_settings = json.loads((tmp_path / "srt-settings.json").read_text())
    whole = sandbox.wrap(sandbox.reach_of(request), str(tmp_path), str(tmp_path / "t"), needs)
    settings = json.loads((tmp_path / "srt-settings.json").read_text())

    assert settings["allowNestedUserNamespaces"] is True
    assert settings["network"]["allowedDomains"] == ["a.test", "api.agent.test"]
    assert settings["network"]["allowAllUnixSockets"] is True
    filesystem = settings["filesystem"]
    assert {"/opt/agent", "/home/me/.agent"} <= set(filesystem["allowRead"])
    assert "/home/me/.agent" in filesystem["allowWrite"]
    inside = whole["argv"][whole["argv"].index("cdeck-sandbox") + 1 :]
    assert inside[:2] == ["env", "TMPDIR=/t"]
    # Its start is noted, which tells an Agent that failed from a Sandbox that didn't start.
    assert inside[2:] == [
        "/bin/sh",
        "-c",
        sandbox.NOTE_START,
        "cdeck-started",
        f"{tmp_path}/t/sandbox-started",
    ]
    assert whole["started_file"] == inside[-1] and "started_file" not in plain
    # Not given to a program that is no Agent, or to a read-only step to write in.
    assert "env" in plain and "env" not in whole  # an Agent's environment is its adapter's
    assert "allowNestedUserNamespaces" not in plain_settings
    assert plain_settings["network"]["allowedDomains"] == ["a.test"]
    assert "allowAllUnixSockets" not in plain_settings["network"]
    assert plain["argv"][-1] == "cdeck-sandbox"
    assert str(tree) not in filesystem["allowWrite"] and str(tree) in filesystem["allowRead"]
    assert str(tree / ".git") not in filesystem["allowWrite"]
    assert str(tree / ".git") in filesystem["allowRead"]


@pytest.mark.heavy
def test_a_program_in_the_real_srt_sandbox_reaches_only_what_it_was_given(
    tmp_path: Path, short_temporary: Path
) -> None:
    """Heavy, and needs a real `srt` (see `require_sandbox`)."""
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    tree, home, outside = (tmp_path / n for n in ("tree", "home", "outside"))
    temporary = short_temporary
    for directory in (tree, home, outside):
        directory.mkdir()
    (outside / "secret").write_text("secret")
    reach = sandbox.reach_of({"directory": str(tree), "grants": {}})
    spec = sandbox.wrap(reach, str(home), str(temporary))

    def run(script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*spec["argv"], "sh", "-c", script],
            cwd=tree,
            env=spec["env"],
            capture_output=True,
            text=True,
            timeout=60,
        )

    require_sandbox(run(":"))
    assert run(f"cat {outside}/secret").returncode != 0
    assert run(f"echo x > {outside}/written").returncode != 0
    assert not (outside / "written").exists()
    assert run("echo x > inside").returncode == 0 and (tree / "inside").exists()
    # No domain is granted, so none is reached.
    refused = run(
        "wget -q -T 10 -O /dev/null http://example.com || curl -sf -m 10 http://example.com"
    )
    assert refused.returncode != 0


@pytest.mark.heavy
def test_a_tree_with_a_claude_directory_and_no_commands_or_agents_starts_in_the_real_srt_sandbox(
    tmp_path: Path, short_temporary: Path
) -> None:
    """`srt` denies `.claude/commands` and `.claude/agents` itself; with `.claude` read-only
    already it could not place them, and bwrap failed with a read-only file system.
    """
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    tree, home = (tmp_path / n for n in ("tree", "home"))
    temporary = short_temporary
    for directory in (tree, home):
        directory.mkdir()
    spec = sandbox.wrap(
        sandbox.reach_of({"directory": str(tree), "grants": {}}), str(home), str(temporary)
    )

    def run(script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*spec["argv"], "sh", "-c", script],
            cwd=tree,
            env=spec["env"],
            capture_output=True,
            text=True,
            timeout=60,
        )

    # Probed in a tree without `.claude`, so that the failure under test is not taken for no start.
    require_sandbox(run(":"))
    (tree / ".claude" / "skills").mkdir(parents=True)
    started = run(":")
    assert started.returncode == 0, started.stderr
    assert run("echo x > .claude/x").returncode != 0
    assert run("echo x > .claude/commands/x").returncode != 0
    assert run("echo x > .claude/agents").returncode != 0
    assert sorted(entry.name for entry in (tree / ".claude").iterdir()) == ["skills"]


@pytest.mark.heavy
def test_a_program_in_the_real_srt_sandbox_makes_a_nested_namespace_only_with_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, short_temporary: Path
) -> None:
    """Heavy, and needs a real `srt` (see `require_sandbox`) and `rg` on PATH."""
    claude = shutil.which("claude")
    if shutil.which("srt") is None or shutil.which("unshare") is None:
        pytest.skip("srt or unshare is not installed")
    if claude:
        with_ripgrep(tmp_path, monkeypatch, claude)
    tree, temporary = tmp_path / "tree", short_temporary
    homes = {name: tmp_path / name for name in ("plain", "whole")}  # each has its own settings
    for directory in (tree, *homes.values()):
        directory.mkdir()
    reach = sandbox.reach_of({"directory": str(tree)})
    plain = sandbox.wrap(reach, str(homes["plain"]), str(temporary))
    whole = sandbox.wrap(reach, str(homes["whole"]), str(temporary), sandbox.needs_of({}))

    def run(spec: dict, script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*spec["argv"], "sh", "-c", script],
            cwd=tree,
            env=plain["env"],
            capture_output=True,
            text=True,
            timeout=60,
        )

    require_sandbox(run(plain, ":"))
    assert run(whole, "unshare -Ur true").returncode == 0
    assert run(plain, "unshare -Ur true").returncode != 0


# Stands for Claude Code in the Sandbox: each shell command is a `bwrap` of its own inside, which
# hides the login paths that are there. It runs one, waits for the test, and runs one again.
NESTED_COMMANDS = """
command() {
    hide=
    for path in "$HOME/.claude" "$HOME/.claude.json" "$HOME/.codex"; do
        if [ -d "$path" ]; then hide="$hide --tmpfs $path"
        elif [ -e "$path" ]; then hide="$hide --ro-bind /dev/null $path"
        fi
    done
    bwrap --ro-bind / / $hide true
}
command || exit
touch "$1/ready"
tries=0
while [ ! -e "$1/replaced" ]; do
    tries=$((tries + 1))
    [ "$tries" -lt 600 ] || exit 3
    sleep 0.1
done
command
"""


@pytest.mark.heavy
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="bwrap is Linux only")
@pytest.mark.parametrize("state_file_mounted", [False, True], ids=["needs", "single-file-mount"])
def test_commands_of_a_claude_code_step_still_run_after_the_state_file_is_replaced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    short_temporary: Path,
    state_file_mounted: bool,
) -> None:
    """Heavy, and needs a real `srt` (see `require_sandbox`), and `claude` for where it is
    installed: it is not run. With the state file mounted on its own, as it was, the commands
    fail, which shows that the test catches that (T-1022).
    """
    claude = shutil.which("claude")
    if shutil.which("srt") is None or claude is None:
        pytest.skip("claude or srt is not installed")
    with_ripgrep(tmp_path, monkeypatch, claude)
    # Not under /tmp, where the Sandbox hides everything whatever is mounted.
    home = Path(tempfile.mkdtemp(prefix=".whole-home-", dir=Path(__file__).parent))
    try:
        (home / ".claude").mkdir(mode=0o700)
        states = [home / ".claude.json", home / ".claude" / ".claude.json"]
        for state in states:
            state.write_text("{}")
        monkeypatch.setenv("HOME", str(home))
        tree, settings, signals = tmp_path / "tree", tmp_path / "settings", short_temporary
        tree.mkdir()
        settings.mkdir()
        declared = stepping.needs({"directory": str(tree)}, str(settings), str(signals))
        assert declared is not None
        if state_file_mounted:
            declared["write"] = [*declared["write"], str(states[0])]
            del declared["env"]["CLAUDE_CONFIG_DIR"]
        reach = sandbox.reach_of({"directory": str(tree)})
        env = sandbox.wrap(reach, str(settings), str(signals))["env"]
        spec = sandbox.wrap(reach, str(settings), str(signals), sandbox.needs_of(declared))

        program = subprocess.Popen(
            [*spec["argv"], "sh", "-c", NESTED_COMMANDS, "commands", str(signals)],
            cwd=tree,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 60
            while not (signals / "ready").exists() and program.poll() is None:
                assert time.monotonic() < deadline, "the first command did not finish"
                time.sleep(0.05)
            if program.poll() is not None:  # it ended before it was ready: nothing was replaced
                _, stderr = program.communicate()
                require_sandbox(subprocess.CompletedProcess([], program.returncode, "", stderr))
                pytest.fail(f"the program ended before the state file was replaced: {stderr}")
            for state in states:
                new = state.with_name("new-state")
                new.write_text("{}")
                new.replace(state)
            (signals / "replaced").touch()
            _, stderr = program.communicate(timeout=90)
        finally:
            program.kill()
            program.wait()

        if state_file_mounted:
            assert program.returncode != 0
            assert "Can't bind mount /oldroot/dev/null on /newroot" in stderr
            assert ".claude.json: Unable to mount source on destination" in stderr
        else:
            assert program.returncode == 0, stderr
    finally:
        shutil.rmtree(home, ignore_errors=True)


@pytest.mark.heavy
def test_the_program_is_started_by_a_wrapper_that_narrows_no_proxy_to_loopback(
    tmp_path: Path,
) -> None:
    """`srt` overwrites `NO_PROXY` with the private ranges, so cdeck sets it inside (ADR-0057)."""
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    reach = sandbox.reach_of({"directory": str(tmp_path)})

    argv = sandbox.wrap(reach, str(tmp_path), str(tmp_path / "t"))["argv"]

    assert argv[-4:] == ["/bin/sh", "-c", sandbox.NARROW_NO_PROXY, "cdeck-sandbox"]
    assert argv[-5] == "--"
    assert "NO_PROXY=localhost,127.0.0.1,::1" in sandbox.NARROW_NO_PROXY


@pytest.fixture
def listeners() -> Iterator[tuple[str, int, int]]:
    """Two local HTTP servers on this machine's non-loopback address, which serve 'granted' and
    'ungranted'. Skips where there is no such address.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # no packet is sent
            address = probe.getsockname()[0]
        except OSError:
            pytest.skip("This machine has no non-loopback address")
    if address.startswith("127."):
        pytest.skip("This machine has no non-loopback address")
    servers = []
    for body in (b"granted", b"ungranted"):
        handler = type(
            "Handler",
            (http.server.BaseHTTPRequestHandler,),
            {
                "do_GET": lambda self, body=body: (
                    self.send_response(200),
                    self.end_headers(),
                    self.wfile.write(body),
                ),
                "log_message": lambda *args: None,
            },
        )
        servers.append(http.server.ThreadingHTTPServer((address, 0), handler))
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield address, servers[0].server_address[1], servers[1].server_address[1]
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


@pytest.mark.heavy
def test_a_program_in_the_real_srt_sandbox_reaches_a_granted_ip_and_port_and_no_other(
    tmp_path: Path, listeners: tuple[str, int, int], short_temporary: Path
) -> None:
    """Heavy, and needs a real `srt` (see `require_sandbox`) and `rg` on PATH."""
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    address, granted, ungranted = listeners
    tree, home = (tmp_path / n for n in ("tree", "home"))
    temporary = short_temporary
    for directory in (tree, home):
        directory.mkdir()
    reach = sandbox.reach_of(
        {"directory": str(tree), "grants": {"domains": [f"{address}:{granted}"]}}
    )
    spec = sandbox.wrap(reach, str(home), str(temporary))

    def run(script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*spec["argv"], "sh", "-c", script],
            cwd=tree,
            env=spec["env"],
            capture_output=True,
            text=True,
            timeout=60,
        )

    require_sandbox(run(":"))
    # Whatever cdeck's environment says, `NO_PROXY` inside holds loopback only.
    assert run("echo $NO_PROXY").stdout.strip() == "localhost,127.0.0.1,::1"
    assert run("echo $no_proxy").stdout.strip() == "localhost,127.0.0.1,::1"
    reached = run(f"curl -sf -m 10 http://{address}:{granted}/")
    assert reached.returncode == 0 and reached.stdout == "granted"
    refused = run(f"curl -sf -m 10 http://{address}:{ungranted}/")
    assert refused.returncode != 0 and "ungranted" not in refused.stdout
