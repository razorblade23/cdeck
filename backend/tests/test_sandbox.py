"""The Sandbox (ADR-0057) by itself: what it gives back for a reach, and, in the heavy test, what
a program wrapped by a real `srt` can and can't reach.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from cdeck import sandbox


def test_an_installed_srt_runs_under_cdecks_node_and_can_read_its_own_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package, bin_directory = tmp_path / "package", tmp_path / "bin"
    (package / "dist").mkdir(parents=True)
    bin_directory.mkdir()
    for program in (package / "dist" / "cli.js", bin_directory / "node"):
        program.write_text("")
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


def test_the_task_files_are_read_only_and_the_grants_are_the_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    (bin_directory / "srt").write_text("")
    (bin_directory / "srt").chmod(0o755)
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
    assert f"{tree}/.claude" in filesystem["denyWrite"]


@pytest.mark.heavy
def test_a_program_in_the_real_srt_sandbox_reaches_only_what_it_was_given(
    tmp_path: Path,
) -> None:
    """Heavy, and needs a real `srt` whose sandbox starts, as none does inside another."""
    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    tree, home, temporary, outside = (tmp_path / n for n in ("tree", "home", "t", "outside"))
    for directory in (tree, home, temporary, outside):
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

    probe = run(":")
    if probe.returncode != 0:
        pytest.skip(f"The sandbox can't start here: {probe.stderr.strip()[-200:]}")
    assert run(f"cat {outside}/secret").returncode != 0
    assert run(f"echo x > {outside}/written").returncode != 0
    assert not (outside / "written").exists()
    assert run("echo x > inside").returncode == 0 and (tree / "inside").exists()
    # No domain is granted, so none is reached.
    refused = run(
        "wget -q -T 10 -O /dev/null http://example.com || curl -sf -m 10 http://example.com"
    )
    assert refused.returncode != 0
