"""Verify commands (ADR-0052): what an Agent step with `verify:` runs after its Attempt, and how
their result ends the step. The stand-in Agents commit the file `bad`, and the stand-in `codex` and
`srt` run what they are told to sandbox with no sandbox; the real ones are tried in the last tests.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, retry_run
from sqlmodel import Session, select
from test_asking import answer
from test_codex_step_adapter import THREAD
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.git import GitCli
from cdeck.workflows import verifying
from cdeck.workflows.models import Attempt

NOT_BAD = "! test -f bad"


@pytest.fixture
def git(tmp_path: Path) -> GitCli:
    """The real git, so that what the stand-in commits and leaves is what cdeck sees."""
    return GitCli(tmp_path / "data" / "worktrees")


def flow(*commands: str, more: str = "", verify: str = "", required: str = "outcome") -> str:
    listed = "".join(f"        - run: '{c}'\n" for c in commands)
    return f"""\
version: 1
projects: [mine]
agent: codex
steps:
  - id: build
    type: agent
    prompt: Build it.
    output:
      type: object
      required: [{required}]
      properties:
        outcome: {{enum: [done, blocked]}}
        question: {{type: string}}
{more}    verify:
{verify}      commands:
{listed}"""


def acts(codex: Path, output: str = '{"outcome": "done"}', **scenario) -> None:
    scenario.setdefault("commit", {"bad": "x"})
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message(output),
            stand_in_codex.turn_completed(),
        ],
        **scenario,
    )


def start(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    repository = tmp_path / "mine"
    repository.mkdir()
    identity = ["-c", "user.name=a", "-c", "user.email=a@b"]
    for args in (["init", "-b", "main"], ["commit", "--allow-empty", "-m", "start"]):
        subprocess.run(["git", *identity, *args], cwd=repository, check=True, capture_output=True)
    project = make_project(client, repository)
    updated(client, project["id"], parallel_sessions=True)
    write_workflow(workflows, "build", text.replace("[mine]", f"[{project['name']}]"))
    task = make_task(client, project["id"], "Build")
    return dispatched(client, task["id"], "build")


def run_flow(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    return finished(client, start(client, tmp_path, workflows, text)["id"], timeout=60)


def only_attempt(run: dict) -> dict:
    [attempt] = run["steps"][0]["attempts"]
    return attempt


def stored(client: TestClient) -> Attempt:
    with Session(client.app.state.engine) as db:
        return db.exec(select(Attempt)).one()


def test_commands_that_pass_let_the_step_succeed_with_the_attempts_output(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)

    run = run_flow(client, tmp_path, workflows, flow("test -f bad", "echo fine"))

    assert run["state"] == "completed", run
    assert run["steps"][0]["output"] == {"outcome": "done"}
    attempt = only_attempt(run)
    assert attempt["state"] == "succeeded"
    assert attempt["verification"]["passed"] is True
    assert attempt["verification"]["uncommitted"] == []
    assert attempt["verification"]["commands"][1] == {
        "run": "echo fine",
        "dir": ".",
        "exit_code": 0,
        "timed_out": False,
        "output": "fine",
    }
    assert stored(client).verification == attempt["verification"]
    [probe, *calls] = stand_in_codex.sandboxed(codex)
    assert len(calls) == 2
    assert probe["argv"][0] == "sandbox"
    assert not probe["env"]["CODEX_HOME"].endswith(".codex")


def test_a_failing_command_fails_the_step_after_every_command_ran(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    acts(codex)

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, "echo after"))

    assert run["state"] == "failed"
    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed"
    assert f"`{NOT_BAD}`" in step["failure_message"]
    assert "echo after" not in step["failure_message"]
    checked = only_attempt(run)["verification"]
    assert checked["passed"] is False
    assert [c["output"] for c in checked["commands"]] == ["", "after"]
    assert client.get("/api/desk").json()["needs_you"]
    wait_until(lambda: len(push_sender.sent) >= 1)
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409


def test_uncommitted_and_untracked_files_fail_the_step_and_are_listed(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(
        codex,
        commit={".gitignore": "ignored\n", "kept": "1"},
        write={"kept": "2", "new": "x", "ignored": "x"},
    )

    run = run_flow(client, tmp_path, workflows, flow("true"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed"
    assert "uncommitted files" in step["failure_message"]
    assert sorted(only_attempt(run)["verification"]["uncommitted"]) == ["kept", "new"]


def test_commands_past_the_time_limit_are_timed_out(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(verifying, "MINUTE_SECONDS", 1.0)
    acts(codex)
    text = flow("sleep 30", "echo never", verify="      minutes: 1\n")

    run = run_flow(client, tmp_path, workflows, text)

    commands = only_attempt(run)["verification"]["commands"]
    assert [c["timed_out"] for c in commands] == [True, True]
    assert [c["exit_code"] for c in commands] == [None, None]
    assert commands[1]["output"] == ""
    assert "(timed out)" in run["steps"][0]["failure_message"]


def test_a_directory_that_is_not_there_fails_that_command(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)

    run = run_flow(client, tmp_path, workflows, flow("true") + "          dir: gone\n")

    [command] = only_attempt(run)["verification"]["commands"]
    assert command["output"] == "directory not found: gone"
    assert run["steps"][0]["failure_reason"] == "verify_failed"


def test_output_keeps_the_last_200_lines_and_about_20_kb_in_all(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    wide = "seq -f %099g 0 299"

    run = run_flow(client, tmp_path, workflows, flow("seq 300", wide, "echo last"))

    first, second, third = only_attempt(run)["verification"]["commands"]
    assert first["output"].splitlines() == [str(n) for n in range(101, 301)]
    assert second["output"].endswith("299")
    assert len(first["output"]) + len(second["output"]) == 20 * 1024
    assert third == {**third, "run": "echo last", "exit_code": 0, "output": ""}


def test_output_that_asks_is_not_verified_until_the_answered_attempt(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    ask = "    ask: {when: {outcome: [blocked]}, questions: question}\n"
    acts(codex, '{"outcome": "blocked", "question": "Which?"}')

    run = run_flow(
        client, tmp_path, workflows, flow(NOT_BAD, more=ask, required="outcome, question")
    )

    assert run["state"] == "asking", run
    assert only_attempt(run)["verification"] is None
    assert stand_in_codex.sandboxed(codex) == []

    acts(codex, '{"outcome": "done", "question": ""}', commit={"other": "x"})
    assert answer(client, run, "That one.").status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["steps"][0]["failure_reason"] == "verify_failed"
    assert done["steps"][0]["attempts"][1]["verification"]["passed"] is False


@pytest.mark.parametrize(
    ("output", "more", "reason", "scenario"),
    [
        ("{}", "", "output_not_matching_schema", {}),
        ('{"outcome": "blocked"}', "    fails_on: {outcome: [blocked]}\n", "fails_on", {}),
        (
            '{"outcome": "done"}',
            "",
            "nested_configuration_changed",
            {"write": {"sub/.mcp.json": "x"}},
        ),
    ],
)
def test_an_earlier_failure_wins_and_nothing_is_verified(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
    output: str,
    more: str,
    reason: str,
    scenario: dict,
) -> None:
    acts(codex, output, **scenario)

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, more=more))

    assert run["steps"][0]["failure_reason"] == reason
    assert only_attempt(run)["verification"] is None
    assert stand_in_codex.sandboxed(codex) == []


def waiting_commands(tmp_path: Path) -> str:
    """A command that notes each start, and ends once `gate` is there."""
    return f"echo go >> {tmp_path}/goes; while [ ! -f {tmp_path}/gate ]; do sleep 0.05; done"


def goes(tmp_path: Path) -> int:
    path = tmp_path / "goes"
    return len(path.read_text().splitlines()) if path.exists() else 0


def wait_for_goes(client: TestClient, tmp_path: Path, count: int) -> None:
    def started() -> bool:
        client.app.state.runs.look()
        return goes(tmp_path) >= count

    wait_until(started, 30)


def test_cancel_stops_the_commands_and_cancels_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    run = start(client, tmp_path, workflows, flow(waiting_commands(tmp_path)))
    wait_for_goes(client, tmp_path, 1)
    during = get_run(client, run["id"])
    assert during["steps"][0]["state"] == "running"
    assert only_attempt(during)["can_steer"] is False
    assert only_attempt(during)["can_extend"] is False

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    done = get_run(client, run["id"])
    assert done["state"] == "cancelled"
    assert done["steps"][0]["state"] == "cancelled"
    outcome = Path(stored(client).directory) / "verify-outcome.json"
    wait_until(outcome.exists, 30)
    assert "cancelled" in outcome.read_text()


def test_a_restart_while_the_commands_run_starts_them_again(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    run = start(client, tmp_path, workflows, flow(waiting_commands(tmp_path)))
    wait_for_goes(client, tmp_path, 1)

    client.app.state.runs.instance = "started again"  # as a fresh cdeck has one of its own
    wait_for_goes(client, tmp_path, 2)
    (tmp_path / "gate").touch()

    done = finished(client, run["id"], timeout=60)
    assert done["state"] == "completed", done
    assert goes(tmp_path) == 2


def test_a_restart_after_the_commands_finished_reads_their_result(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    (tmp_path / "gate").touch()
    run = start(client, tmp_path, workflows, flow(waiting_commands(tmp_path)))
    wait_for_goes(client, tmp_path, 1)

    client.app.state.runs.instance = "started again"

    assert finished(client, run["id"], timeout=60)["state"] == "completed"
    assert goes(tmp_path) == 1


def test_a_sandbox_that_cannot_start_runs_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex, sandbox_error="bwrap: no namespaces")

    run = run_flow(client, tmp_path, workflows, flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_unavailable"
    assert "bwrap: no namespaces" in step["failure_message"]
    assert not (tmp_path / "ran").exists()
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409
    acts(codex, commit={"again": "x"})
    assert retry_run(client, run["id"]).status_code == 200
    assert finished(client, run["id"], timeout=60)["state"] == "completed"


def claude_acts(claude: Path, **scenario) -> None:
    scenario.setdefault("commit", {"bad": "x"})
    lines = [stand_in_claude.init(), stand_in_claude.result({"outcome": "done"})]
    stand_in_claude.script(claude, lines=lines, **scenario)


def claude_flow(*commands: str, more: str = "") -> str:
    return flow(*commands, more=more).replace("agent: codex", "agent: claude-code")


def test_a_claude_code_steps_commands_run_in_a_sandbox_with_the_steps_grants(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_acts(claude)
    text = claude_flow("test -f bad", "echo fine", more="    grants: [web]\n").replace(
        "steps:\n", "grants:\n  web:\n    domains: [example.com]\nsteps:\n"
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    checked = only_attempt(run)["verification"]
    assert checked["passed"] is True
    assert [c["output"] for c in checked["commands"]] == ["", "fine"]
    [probe, *calls] = stand_in_claude.sandboxed(claude)
    assert len(calls) == 2
    [agent] = stand_in_claude.calls(claude)
    worktree = agent["argv"][agent["argv"].index("--add-dir") + 1]
    settings = probe["settings"]
    assert settings["network"] == {
        "allowedDomains": ["example.com"],
        "deniedDomains": [],
        "strictAllowlist": True,
    }
    filesystem = settings["filesystem"]
    common = str(tmp_path / "mine" / ".git")
    assert {worktree, common} <= set(filesystem["allowWrite"])
    assert str(tmp_path / "home") in filesystem["denyRead"]
    assert f"{worktree}/.claude" in filesystem["denyWrite"]
    assert probe["env"]["CLAUDE_CODE_TMPDIR"] in filesystem["allowWrite"]


def test_a_claude_code_step_fails_to_verify_until_a_retry_fixes_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_acts(claude)
    run = run_flow(client, tmp_path, workflows, claude_flow("grep -q fixed bad", "echo after"))

    assert run["steps"][0]["failure_reason"] == "verify_failed", run
    assert [c["output"] for c in only_attempt(run)["verification"]["commands"]] == ["", "after"]
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409

    claude_acts(claude, commit={"other": "x"})
    assert retry_run(client, run["id"]).status_code == 200
    run = finished(client, run["id"], timeout=60)
    assert run["steps"][0]["failure_reason"] == "verify_failed", run

    claude_acts(claude, commit={"bad": "fixed"})
    assert retry_run(client, run["id"]).status_code == 200
    run = finished(client, run["id"], timeout=60)

    assert run["state"] == "completed", run
    assert [a["verification"]["passed"] for a in run["steps"][0]["attempts"]] == [
        False,
        False,
        True,
    ]


def test_a_claude_code_sandbox_that_cannot_start_runs_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_acts(claude, sandbox_error="bwrap: no namespaces")

    run = run_flow(client, tmp_path, workflows, claude_flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_unavailable", run
    assert "bwrap: no namespaces" in step["failure_message"]
    assert not (tmp_path / "ran").exists()
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409


def test_an_installed_srt_runs_under_cdecks_node_and_can_read_its_own_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cdeck.agents.claude_code import stepping

    package, bin_directory = tmp_path / "package", tmp_path / "bin"
    (package / "dist").mkdir(parents=True)
    bin_directory.mkdir()
    for program in (package / "dist" / "cli.js", bin_directory / "node"):
        program.write_text("")
        program.chmod(0o755)
    (bin_directory / "srt").symlink_to(package / "dist" / "cli.js")
    monkeypatch.setenv("PATH", str(bin_directory))

    spec = stepping.sandbox({"directory": str(tmp_path)}, str(tmp_path), str(tmp_path / "t"))

    assert spec["argv"][:2] == [str(bin_directory / "node"), str(package / "dist" / "cli.js")]
    settings = json.loads((tmp_path / "srt-settings.json").read_text())
    assert str(package) in settings["filesystem"]["allowRead"]

    (bin_directory / "srt").unlink()
    with pytest.raises(stepping.AdapterError, match="srt is not installed"):
        stepping.sandbox({"directory": str(tmp_path)}, str(tmp_path), str(tmp_path / "t"))


def verified_for_real(supervisor, stepping, tmp_path: Path) -> dict:
    """What came of commands that reach outside and inside the tree, in the adapter's sandbox."""
    worktree, attempt, outside = tmp_path / "tree", tmp_path / "attempt", tmp_path / "outside"
    for directory in (worktree, attempt, outside):
        directory.mkdir()
    (outside / "secret").write_text("secret")
    commands = [f"cat {outside}/secret", f"echo x > {outside}/written", "echo x > inside"]
    request = {
        "directory": str(worktree),
        "grants": {},
        "commands": [{"run": c, "dir": "."} for c in commands],
        "seconds": 60,
    }
    (attempt / "verify-request.json").write_text(json.dumps(request))

    supervisor.verify(str(attempt), stepping.__file__)

    return json.loads((attempt / "verify-outcome.json").read_text())


def assert_only_the_tree_was_reached(outcome: dict, tmp_path: Path) -> None:
    read, write, inside = outcome["commands"]
    assert read["exit_code"] != 0 and "secret" not in read["output"].split()
    assert not (tmp_path / "outside" / "written").exists()
    assert inside["exit_code"] == 0 and (tmp_path / "tree" / "inside").exists()


@pytest.mark.heavy
def test_the_real_codex_sandbox_refuses_what_is_not_granted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Heavy, and needs a real `codex` whose sandbox starts, as none does inside another."""
    from cdeck.agents import supervisor
    from cdeck.agents.codex import stepping

    codex = shutil.which("codex")
    if codex is None:
        pytest.skip("codex is not installed")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    outcome = verified_for_real(supervisor, stepping, tmp_path)
    if "unavailable" in outcome:
        pytest.skip(f"The sandbox can't start here: {outcome['unavailable']}")
    assert_only_the_tree_was_reached(outcome, tmp_path)


@pytest.mark.heavy
def test_the_real_srt_sandbox_refuses_what_is_not_granted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Heavy, and needs a real `srt` whose sandbox starts, as none does inside another."""
    from cdeck.agents import supervisor
    from cdeck.agents.claude_code import stepping

    if shutil.which("srt") is None:
        pytest.skip("srt is not installed")
    outcome = verified_for_real(supervisor, stepping, tmp_path)
    if "unavailable" in outcome:
        pytest.skip(f"The sandbox can't start here: {outcome['unavailable']}")
    assert_only_the_tree_was_reached(outcome, tmp_path)
