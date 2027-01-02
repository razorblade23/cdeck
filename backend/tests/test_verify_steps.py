"""Verify commands (ADR-0052): what an Agent step with `verify:` runs after its Attempt, and how
their result ends the step. The stand-in Agents commit the file `bad`, and the stand-in `codex` and
`srt` run what they are told to sandbox with no sandbox; the real ones are tried in the last tests.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, models_given, retry_run, run_approval
from sqlmodel import Session, select
from test_asking import answer
from test_codex_step_adapter import THREAD
from test_gate_steps import answer as answer_gate
from test_projects import make_project
from test_queue_order import ranked, task_of_kind
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from track_helpers import project_of
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck import sandbox
from cdeck.board.models import Task
from cdeck.board.pull_request_body import default_body
from cdeck.git import GitCli
from cdeck.workflows import verifying
from cdeck.workflows.models import Attempt

NOT_BAD = "! test -f bad"
API = ("api.anthropic.com", "*.anthropic.com", "platform.claude.com")
CODEX_API = ("chatgpt.com", "api.openai.com", "auth.openai.com")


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


def part(output: dict, **scenario) -> dict:
    """What one call of the stand-in does, in a `sequence`."""
    lines = [
        stand_in_codex.thread_started(THREAD),
        stand_in_codex.agent_message(json.dumps(output)),
        stand_in_codex.turn_completed(),
    ]
    return {"lines": lines, **scenario}


WORK = part({"outcome": "done", "summary": "Built the thing."}, commit={"bad": "x"})


def gives(outcome: str = "fixed", summary: str = "Fixed it.", questions: str = "") -> dict:
    return {"outcome": outcome, "summary": summary, "questions": questions}


def plays(codex: Path, *parts: dict) -> None:
    stand_in_codex.script(codex, sequence=list(parts))


def start(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    text: str,
    model: str | None = None,
    notes: dict[str, str] | None = None,
) -> dict:
    repository = tmp_path / "mine"
    repository.mkdir()
    identity = ["-c", "user.name=a", "-c", "user.email=a@b"]
    for args in (["init", "-b", "main"], ["commit", "--allow-empty", "-m", "start"], ["tag", "v1"]):
        subprocess.run(["git", *identity, *args], cwd=repository, check=True, capture_output=True)
    project = make_project(client, repository)
    updated(client, project["id"], parallel_sessions=True)
    write_workflow(workflows, "build", text.replace("[mine]", f"[{project['name']}]"))
    task = make_task(client, project["id"], "Build")
    for category, note in (notes or {}).items():
        body = {"text": note, "category": category}
        url = f"/api/tasks/{task['id']}/notes"
        client.post(url, json=body, headers={"X-Cdeck-Author": "agent"}).raise_for_status()
    return dispatched(client, task["id"], "build", model=model)


def run_flow(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    return finished(client, start(client, tmp_path, workflows, text)["id"], timeout=60)


def only_attempt(run: dict) -> dict:
    [attempt] = run["steps"][0]["attempts"]
    return attempt


def work_attempt(run: dict) -> dict:
    """The first of the step's Attempts, where Verify rounds may have followed it."""
    return run["steps"][0]["attempts"][0]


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
    [whole, probe, *calls] = stand_in_codex.sandboxed(codex)  # the Agent itself runs in one too
    assert len(calls) == 2
    worktree = stand_in_codex.calls(codex)[0]["cwd"]
    filesystem = probe["settings"]["filesystem"]
    assert worktree in filesystem["allowWrite"]
    assert probe["settings"]["network"]["allowedDomains"] == []
    assert "CODEX_HOME" not in probe["env"]
    assert "allowNestedUserNamespaces" not in probe["settings"]  # the Agent's needs are not theirs
    assert whole["settings"]["network"]["allowedDomains"] == list(CODEX_API)


def test_a_codex_steps_commands_run_in_the_sandbox_with_the_steps_grants(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    text = flow("echo fine", more="    grants: [web]\n").replace(
        "steps:\n", "grants:\n  web:\n    domains: [example.com]\nsteps:\n"
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    [whole, probe, _call] = stand_in_codex.sandboxed(codex)
    assert probe["settings"]["network"]["allowedDomains"] == ["example.com"]
    assert whole["settings"]["network"]["allowedDomains"] == ["example.com", *CODEX_API]
    assert "sandbox" not in [c["argv"][:1][0] for c in stand_in_codex.calls(codex) if c["argv"]]


def test_a_failing_command_fails_the_step_after_every_command_ran(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    plays(codex, WORK, part(gives("cannot_fix")))

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, "echo after"))

    assert run["state"] == "failed"
    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed"
    assert step["can_accept"] is False
    assert f"`{NOT_BAD}`" in step["failure_message"]
    assert "echo after" not in step["failure_message"]
    checked = work_attempt(run)["verification"]
    assert checked["passed"] is False
    assert [c["output"] for c in checked["commands"]] == ["", "after"]
    assert client.get("/api/desk").json()["needs_you"]
    wait_until(lambda: len(push_sender.sent) >= 1)
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409


def test_uncommitted_and_untracked_files_fail_the_step_and_are_listed(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    work = part(
        {"outcome": "done"},
        commit={".gitignore": "ignored\n", "kept": "1"},
        write={"kept": "2", "new": "x", "ignored": "x"},
    )
    plays(codex, work, part(gives("cannot_fix")))

    run = run_flow(client, tmp_path, workflows, flow("true"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed"
    assert "uncommitted files" in step["failure_message"]
    assert sorted(work_attempt(run)["verification"]["uncommitted"]) == ["kept", "new"]


def test_commands_past_the_time_limit_are_timed_out(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(verifying, "MINUTE_SECONDS", 1.0)
    plays(codex, WORK, part(gives("cannot_fix")))
    text = flow("sleep 30", "echo never", verify="      minutes: 1\n")

    run = run_flow(client, tmp_path, workflows, text)

    commands = work_attempt(run)["verification"]["commands"]
    assert [c["timed_out"] for c in commands] == [True, True]
    assert [c["exit_code"] for c in commands] == [None, None]
    assert commands[1]["output"] == ""
    assert "(timed out)" in run["steps"][0]["failure_message"]


def test_a_directory_that_is_not_there_fails_that_command(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives("cannot_fix")))

    run = run_flow(client, tmp_path, workflows, flow("true") + "          dir: gone\n")

    [command] = work_attempt(run)["verification"]["commands"]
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
    assert len(stand_in_codex.sandboxed(codex)) == 1  # the Agent's own, and no command's

    answered = part({"outcome": "done", "question": ""}, commit={"other": "x"})
    plays(codex, answered, answered, part(gives("cannot_fix")))  # the first was played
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
    assert len(stand_in_codex.sandboxed(codex)) == 1  # the Agent's own, and no command's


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
    # The Agent's own Sandbox, the first call, starts; the one for the commands does not.
    acts(codex, sandbox_error="bwrap: no namespaces", sandbox_error_from_call=2)

    run = run_flow(client, tmp_path, workflows, flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_unavailable"
    assert "bwrap: no namespaces" in step["failure_message"]
    assert not (tmp_path / "ran").exists()
    assert step["can_accept"] is False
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
    [whole, probe, *calls] = stand_in_claude.sandboxed(claude)  # the Agent itself runs in one too
    assert len(calls) == 2
    assert "allowNestedUserNamespaces" not in probe["settings"]  # the Agent's needs are not theirs
    assert whole["settings"]["network"]["allowedDomains"] == ["example.com", *API]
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


def claude_part(output: dict, **scenario) -> dict:
    """What one call of the stand-in `claude` does, in a `sequence`."""
    return {"lines": [stand_in_claude.init(), stand_in_claude.result(output)], **scenario}


CLAUDE_WORK = claude_part({"outcome": "done"}, commit={"bad": "x"})


def test_a_claude_code_steps_verify_round_fixes_what_failed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    sequence = [CLAUDE_WORK, claude_part(gives(), commit={"bad": "fixed"})]
    stand_in_claude.script(claude, sequence=sequence)

    run = run_flow(client, tmp_path, workflows, claude_flow("grep -q fixed bad", "echo after"))

    assert run["state"] == "completed", run
    assert run["steps"][0]["output"] == {"outcome": "done"}
    assert rounds_of(run) == [None, {"number": 1, "rounds": 2}]
    first, second = attempts_of(run)
    assert [c["output"] for c in first["verification"]["commands"]] == ["", "after"]
    assert first["verification"]["passed"] is False
    assert second["verification"]["passed"] is True
    prompt = stand_in_claude.calls(claude)[1]["stdin"]
    assert "grep -q fixed bad" in prompt and "Fix only what failed" in prompt


def test_a_verify_round_is_given_the_notes_the_step_asks_for(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    sequence = [CLAUDE_WORK, claude_part(gives(), commit={"bad": "fixed"})]
    stand_in_claude.script(claude, sequence=sequence)
    text = claude_flow("grep -q fixed bad", more="    notes: [brief]\n")
    notes = {"brief": "what to build", "report": "what was done"}

    run = finished(client, start(client, tmp_path, workflows, text, notes=notes)["id"], timeout=60)

    assert run["state"] == "completed", run
    prompt = stand_in_claude.calls(claude)[1]["stdin"]
    assert "what to build" in prompt and "what was done" not in prompt
    assert "Not shown: 1 report" in prompt


def test_a_claude_code_steps_commands_that_fail_every_round_fail_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    fixes = [claude_part(gives(), commit={name: "x"}) for name in ("one", "two")]
    stand_in_claude.script(claude, sequence=[CLAUDE_WORK, *fixes])

    run = run_flow(client, tmp_path, workflows, claude_flow("grep -q fixed bad"))

    assert run["steps"][0]["failure_reason"] == "verify_failed", run
    assert [r and r["number"] for r in rounds_of(run)] == [None, 1, 2]
    assert len(stand_in_claude.calls(claude)) == 3


def test_a_claude_code_verify_sandbox_that_cannot_start_runs_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # The Agent's own Sandbox, the first call, starts; the one for the commands does not.
    claude_acts(claude, sandbox_error="bwrap: no namespaces", sandbox_error_from_call=2)

    run = run_flow(client, tmp_path, workflows, claude_flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_unavailable", run
    assert "bwrap: no namespaces" in step["failure_message"]
    assert not (tmp_path / "ran").exists()
    assert client.post(f"/api/runs/{run['id']}/accept", json={}).status_code == 409


def test_a_claude_code_steps_whole_command_runs_in_the_sandbox_with_its_needs_and_theirs_do_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_acts(claude)
    text = claude_flow("echo fine", more="    grants: [web]\n").replace(
        "steps:\n", "grants:\n  web:\n    domains: [example.com]\n    read: [/opt/tool]\nsteps:\n"
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    [whole, _probe, command] = stand_in_claude.sandboxed(claude)
    [agent] = stand_in_claude.calls(claude)
    # The Agent is run by the Sandbox: its command follows the Sandbox's, with its own `TMPDIR`.
    tail = whole["argv"][whole["argv"].index("--") + 1 :]
    assert tail[:3] == ["/bin/sh", "-c", sandbox.NARROW_NO_PROXY]
    assert tail[4] == "env" and tail[5].startswith("TMPDIR=") and "-p" in tail
    assert agent["env"]["TMPDIR"] == agent["env"]["CLAUDE_CODE_TMPDIR"]
    # With the step's Grants as its reach and the Agent's needs on top.
    settings = whole["settings"]
    assert settings["allowNestedUserNamespaces"] is True
    assert settings["network"]["allowAllUnixSockets"] is True
    assert settings["network"]["allowedDomains"] == ["example.com", *API]
    assert "/opt/tool" in settings["filesystem"]["allowRead"]
    assert str(tmp_path / "home" / ".claude") in settings["filesystem"]["allowWrite"]
    state = str(tmp_path / "home" / ".claude.json")  # mounted on its own only off Linux
    assert (state in settings["filesystem"]["allowWrite"]) is (sys.platform != "linux")
    # A Verify command gets the same Grants and none of that.
    for key in ("allowNestedUserNamespaces",):
        assert key not in command["settings"]
    assert command["settings"]["network"] == {
        "allowedDomains": ["example.com"],
        "deniedDomains": [],
        "strictAllowlist": True,
    }
    assert str(tmp_path / "home" / ".claude") not in command["settings"]["filesystem"]["allowWrite"]
    assert "env" not in command["argv"]


def test_a_claude_code_step_whose_sandbox_cannot_start_never_runs_the_agent(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_acts(claude, sandbox_error="bwrap: no namespaces")

    run = run_flow(client, tmp_path, workflows, claude_flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "sandbox_unavailable", run
    assert "bwrap: no namespaces" in step["failure_message"]
    assert stand_in_claude.calls(claude) == [] and not (tmp_path / "ran").exists()


def test_a_claude_code_step_without_srt_fails_naming_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claude_acts(claude)
    (claude / "srt").unlink()
    monkeypatch.setenv("PATH", f"{claude}:/usr/bin:/bin")  # where a real `srt` isn't

    run = run_flow(client, tmp_path, workflows, claude_flow("echo fine"))

    step = run["steps"][0]
    assert step["failure_reason"] == "sandbox_unavailable", run
    assert "srt is not installed" in step["failure_message"]
    assert stand_in_claude.calls(claude) == []


def verified_for_real(supervisor, stepping, tmp_path: Path) -> dict:
    """What came of commands that reach outside and inside the tree, in the Sandbox."""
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


def test_the_verify_commands_get_a_private_cache_directory_in_their_temporary_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cdeck.agents import supervisor

    attempt = tmp_path / "attempt"
    attempt.mkdir()
    request = {"grants": {"caches": {"CARGO_HOME": "crates/home"}}}
    (attempt / "verify-request.json").write_text(json.dumps(request))
    seen: dict = {}

    def sandbox(request: dict, home: str, temporary: str) -> dict:
        seen["temporary"] = temporary
        return {}

    def commands(directory: str, request: dict, spec: dict, scope: object) -> dict:
        cache = Path(seen["temporary"]) / "cache"
        seen["mode"] = cache.stat().st_mode & 0o777
        seen["made"] = [(cache / "npm").is_dir(), (cache / "crates" / "home").is_dir()]
        return {}

    monkeypatch.setattr(supervisor, "_sandbox", sandbox)
    monkeypatch.setattr(supervisor, "_verify_commands", commands)

    supervisor.verify(str(attempt), "unused")

    assert seen["mode"] == 0o700
    assert seen["made"] == [True, True]


def assert_only_the_tree_was_reached(outcome: dict, tmp_path: Path) -> None:
    read, write, inside = outcome["commands"]
    assert read["exit_code"] != 0 and "secret" not in read["output"].split()
    assert not (tmp_path / "outside" / "written").exists()
    assert inside["exit_code"] == 0 and (tmp_path / "tree" / "inside").exists()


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


def attempts_of(run: dict) -> list[dict]:
    return run["steps"][0]["attempts"]


def rounds_of(run: dict) -> list[dict | None]:
    return [a["verify_round"] for a in attempts_of(run)]


def test_a_verify_round_fixes_what_failed_and_the_work_attempts_output_stands(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives(), remove=["bad"]))

    run = run_flow(client, tmp_path, workflows, flow(f"echo the-tail; {NOT_BAD}", "echo fine"))

    assert run["state"] == "completed", run
    assert run["steps"][0]["output"] == {"outcome": "done", "summary": "Built the thing."}
    assert rounds_of(run) == [None, {"number": 1, "rounds": 2}]
    first, second = attempts_of(run)
    assert first["verification"]["passed"] is False
    assert second["verification"]["passed"] is True
    assert second["state"] == "succeeded"
    _, call = stand_in_codex.calls(codex)
    prompt = call["stdin"]
    assert "Build" in prompt
    assert "Built the thing." in prompt
    assert f"echo the-tail; {NOT_BAD}" in prompt
    assert "Directory: `.`" in prompt
    assert "Exit code: 1" in prompt
    assert "\nthe-tail\n" in prompt
    assert "Fix only what failed" in prompt
    assert "Never change the Verify commands' configuration" in prompt
    assert "Do not ask questions" in prompt
    assert "echo fine" not in prompt
    assert "Build it." not in prompt


def test_commands_that_fail_every_round_fail_the_step_once_the_rounds_are_spent(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(
        codex,
        WORK,
        part(gives(summary="First try."), commit={"one": "1"}),
        part(gives(summary="Second try."), commit={"two": "2"}),
        part(gives(summary="Third try."), commit={"three": "3"}),
    )

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, verify="      rounds: 3\n"))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed", run
    assert f"`{NOT_BAD}`" in step["failure_message"]
    assert [r and r["number"] for r in rounds_of(run)] == [None, 1, 2, 3]
    assert client.get("/api/desk").json()["needs_you"]
    last = stand_in_codex.calls(codex)[-1]["stdin"]
    assert "Second try." in last and "Built the thing." not in last


@pytest.mark.parametrize(
    "output", [gives("cannot_fix", "It can't be."), gives(questions="Which way?")]
)
def test_a_round_that_cannot_fix_or_asks_fails_the_step_at_once(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, output: dict
) -> None:
    plays(codex, WORK, part(output, remove=["bad"]))

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))

    step = run["steps"][0]
    assert step["failure_reason"] == "verify_failed", run
    assert f"`{NOT_BAD}`" in step["failure_message"]
    assert (output["questions"] or output["summary"]) in step["failure_message"]
    assert len(attempts_of(run)) == 2
    assert attempts_of(run)[1]["verification"] is None


def test_a_round_that_commits_nothing_and_still_fails_ends_the_rounds(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives()))

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))

    assert run["steps"][0]["failure_reason"] == "verify_failed", run
    assert len(attempts_of(run)) == 2


def test_the_rounds_prompt_holds_what_you_said(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives(), remove=["bad"]))
    gate = "steps:\n  - {id: ok, type: gate, message: Go, answers: [go, stop]}\n"
    run = start(client, tmp_path, workflows, flow(NOT_BAD).replace("steps:\n", gate))
    assert answer_gate(client, run["id"], "go", "Keep the name.").status_code == 200

    ended = finished(client, run["id"], timeout=60)

    assert ended["state"] == "completed", ended
    prompt = stand_in_codex.calls(codex)[1]["stdin"]
    assert "What the user said during this Run" in prompt
    assert "Note at Gate ok (go): Keep the name." in prompt


def test_uncommitted_files_are_listed_in_the_rounds_prompt(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    work = {**WORK, "commit": {"kept": "1"}, "write": {"kept": "2", "stray": "x"}}
    plays(codex, work, part(gives(), commit={"stray": "x", "kept": "2"}))

    run = run_flow(client, tmp_path, workflows, flow("true"))

    assert run["state"] == "completed", run
    prompt = stand_in_codex.calls(codex)[1]["stdin"]
    assert "- kept\n" in prompt and "- stray\n" in prompt


def test_the_blocks_model_is_the_rounds(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives(), remove=["bad"]))

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, verify="      model: cheap-one\n"))

    assert run["state"] == "completed", run
    work, fix = stand_in_codex.calls(codex)
    assert "cheap-one" not in work["argv"]
    assert fix["argv"][fix["argv"].index("-m") + 1] == "cheap-one"
    assert attempts_of(run)[1]["model"] == "cheap-one"


def test_a_verify_round_uses_the_thinking_level_of_its_step(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives(), remove=["bad"]))

    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD, more="    thinking: high\n"))

    assert run["state"] == "completed", run
    work, fix = stand_in_codex.calls(codex)
    assert 'model_reasoning_effort="high"' in work["argv"]
    assert 'model_reasoning_effort="high"' in fix["argv"]
    assert [a["thinking"] for a in attempts_of(run)] == ["high", "high"]


def test_a_verify_round_of_a_step_that_keeps_its_model_ignores_the_dispatch_choice(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    sequence = [CLAUDE_WORK, claude_part(gives(), commit={"bad": "fixed"})]
    stand_in_claude.script(claude, sequence=sequence)
    text = claude_flow("grep -q fixed bad", more="    model: haiku\n    keep_model: true\n")

    started = start(client, tmp_path, workflows, text, model="opus")
    run = finished(client, started["id"], timeout=60)

    assert run["state"] == "completed", run
    assert models_given(claude) == ["haiku", "haiku"]


def test_the_attempt_an_answer_starts_has_all_rounds_again(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    ask = "    ask: {when: {outcome: [blocked]}, questions: question}\n"
    plays(
        codex,
        part({"outcome": "blocked", "question": "Which?"}, commit={"bad": "x"}),
        part({"outcome": "done", "question": ""}, commit={"a": "1"}),
        part(gives(), commit={"b": "2"}),
    )
    text = flow(NOT_BAD, more=ask, required="outcome, question", verify="      rounds: 1\n")
    run = run_flow(client, tmp_path, workflows, text)
    assert run["state"] == "asking", run

    assert answer(client, run, "That one.").status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["steps"][0]["failure_reason"] == "verify_failed", done
    assert rounds_of(done) == [None, None, {"number": 1, "rounds": 1}]


def commit_removal_of_bad(codex: Path) -> None:
    """Fix the branch by hand, as in a Session."""
    worktree = stand_in_codex.calls(codex)[0]["cwd"]
    identity = ["-c", "user.name=a", "-c", "user.email=a@b"]
    for command in (["rm", "-q", "bad"], ["commit", "-m", "by hand"]):
        subprocess.run(["git", *identity, *command], cwd=worktree, check=True)


def accept(client: TestClient, run: dict) -> int:
    body = {"approved": run_approval(client, run["id"])}
    return client.post(f"/api/runs/{run['id']}/accept", json=body).status_code


def test_a_retry_after_the_branch_was_fixed_verifies_with_no_agent(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives("cannot_fix")))
    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))
    assert run["steps"][0]["failure_reason"] == "verify_failed", run
    commit_removal_of_bad(codex)

    assert retry_run(client, run["id"]).status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["state"] == "completed", done
    assert done["steps"][0]["output"] == {"outcome": "done", "summary": "Built the thing."}
    assert len(stand_in_codex.calls(codex)) == 2
    assert len(attempts_of(done)) == 2
    last = attempts_of(done)[-1]
    assert (last["state"], last["reason"]) == ("succeeded", None)
    assert last["verification"]["passed"] is True


def test_a_retry_that_still_fails_has_every_round_again(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    fixes = [part(gives(), commit={name: "x"}) for name in ("one", "two", "three", "four")]
    plays(codex, WORK, *fixes)
    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))
    assert run["steps"][0]["failure_reason"] == "verify_failed", run

    assert retry_run(client, run["id"]).status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["steps"][0]["failure_reason"] == "verify_failed", done
    assert [r and r["number"] for r in rounds_of(done)] == [None, 1, 2, 1, 2]


def test_a_retry_after_another_failure_verifies_the_new_work_with_every_round(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(
        codex,
        WORK,
        {"exit_code": 1},
        part({"outcome": "done"}, commit={"again": "x"}),
        part(gives(), commit={"one": "1"}),
        part(gives(), commit={"two": "2"}),
    )
    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))
    assert run["steps"][0]["failure_reason"] == "error_result", run

    assert retry_run(client, run["id"]).status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["steps"][0]["failure_reason"] == "verify_failed", done
    assert [r and r["number"] for r in rounds_of(done)] == [None, 1, None, 1, 2]
    assert "Build it." in stand_in_codex.calls(codex)[2]["stdin"]


@pytest.mark.parametrize("fixes", [True, False])
def test_accepting_a_round_that_moved_a_tag_verifies_again(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, fixes: bool
) -> None:
    changes = {"remove": ["bad"]} if fixes else {"commit": {"one": "1"}}
    plays(
        codex,
        WORK,
        part(gives(), tags=["v1"], **changes),
        part(gives(), remove=["bad"]),
    )
    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))
    step = run["steps"][0]
    assert (step["failure_reason"], step["can_accept"]) == ("refs_changed", True), run

    assert accept(client, run) == 200
    done = finished(client, run["id"], timeout=60)

    assert done["state"] == "completed", done
    assert done["steps"][0]["accepted"] is True
    assert done["steps"][0]["output"] == {"outcome": "done", "summary": "Built the thing."}
    numbers = [r and r["number"] for r in rounds_of(done)]
    assert numbers == ([None, 1] if fixes else [None, 1, 2])


def test_accepting_a_round_that_left_the_branch_still_failing_ends_the_rounds(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    plays(codex, WORK, part(gives(), tags=["v1"]))
    run = run_flow(client, tmp_path, workflows, flow(NOT_BAD))

    assert accept(client, run) == 200
    done = finished(client, run["id"], timeout=60)

    assert done["steps"][0]["failure_reason"] == "verify_failed", done
    assert len(attempts_of(done)) == 2


def test_a_codex_steps_whole_command_runs_in_the_sandbox_with_its_needs_and_no_grant_in_its_profile(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex)
    text = flow("echo fine", more="    grants: [web]\n").replace(
        "steps:\n", "grants:\n  web:\n    domains: [example.com]\n    read: [/opt/tool]\nsteps:\n"
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    [whole, _probe, command] = stand_in_codex.sandboxed(codex)
    [agent] = stand_in_codex.calls(codex)
    # The Agent is run by the Sandbox: its command follows the Sandbox's, with its own `TMPDIR`.
    tail = whole["argv"][whole["argv"].index("--") + 1 :]
    assert tail[:3] == ["/bin/sh", "-c", sandbox.NARROW_NO_PROXY]
    assert tail[4] == "env" and tail[5].startswith("TMPDIR=") and "exec" in tail
    assert agent["env"]["TMPDIR"] == tail[5].removeprefix("TMPDIR=")
    # With the step's Grants as its reach and the Agent's needs on top, and no socket of its own.
    settings = whole["settings"]
    assert settings["allowNestedUserNamespaces"] is True
    assert "allowAllUnixSockets" not in settings["network"]
    assert settings["network"]["allowedDomains"] == ["example.com", *CODEX_API]
    assert "/opt/tool" in settings["filesystem"]["allowRead"]
    assert str(tmp_path / "home" / ".codex") in settings["filesystem"]["allowWrite"]
    # Codex's builder turns none of the Grants into its profile.
    given = json.dumps(agent["argv"])
    assert "example.com" not in given and "/opt/tool" not in given
    assert "network_proxy" not in agent["argv"]
    # A Verify command gets the same Grants and none of Codex's needs.
    assert "allowNestedUserNamespaces" not in command["settings"]
    assert command["settings"]["network"]["allowedDomains"] == ["example.com"]
    assert str(tmp_path / "home" / ".codex") not in command["settings"]["filesystem"]["allowWrite"]


def test_a_codex_step_whose_sandbox_cannot_start_never_runs_codex(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    acts(codex, sandbox_error="bwrap: no namespaces")

    run = run_flow(client, tmp_path, workflows, flow(f"touch {tmp_path}/ran"))

    step = run["steps"][0]
    assert step["failure_reason"] == "sandbox_unavailable", run
    assert "bwrap: no namespaces" in step["failure_message"]
    assert stand_in_codex.calls(codex) == [] and not (tmp_path / "ran").exists()


def test_work_verified_again_by_a_retry_is_still_in_the_pull_requests_description(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    # The command moves a tag, so no round follows, and the Retry verifies the work's Attempt
    # again, with a new snapshot of the tags.
    plays(codex, WORK)
    text = flow(
        "if test -f bad; then git tag -f v1; false; fi", required="outcome, summary"
    ).replace("        outcome:", "        summary: {type: string}\n        outcome:")
    run = run_flow(client, tmp_path, workflows, text)
    assert run["steps"][0]["failure_reason"] == "verify_failed", run
    commit_removal_of_bad(codex)

    assert retry_run(client, run["id"]).status_code == 200
    done = finished(client, run["id"], timeout=60)

    assert done["state"] == "completed", done
    assert len(attempts_of(done)) == 1
    with Session(client.app.state.engine) as db:
        assert default_body(db, db.exec(select(Task)).one()) == "Built the thing."


def test_a_verify_round_waits_for_a_queued_run_of_higher_priority(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    """The commands hold the place while they run. Once they fail, the round is a new Attempt, which
    gives the place to the higher Run and goes on afterwards (ADR-0087).
    """
    plays(codex, WORK, part({"outcome": "done"}), part(gives(), remove=["bad"]))
    run = start(client, tmp_path, workflows, flow(f"{waiting_commands(tmp_path)}; {NOT_BAD}"))
    project_id = client.get(f"/api/tasks/{run['task_id']}").json()["project_id"]
    ranked(client, project_id)
    name = project_of(client, project_id)["name"]
    write_workflow(workflows, "mend", flow("true").replace("[mine]", f"[{name}]"))
    wait_for_goes(client, tmp_path, 1)
    high = dispatched(client, task_of_kind(client, project_id, "repair"), "mend")
    assert (high["state"], high["queued_for"]) == ("queued", "cap")

    (tmp_path / "gate").touch()

    done = finished(client, run["id"], timeout=60)
    assert done["state"] == "completed", done
    assert rounds_of(done) == [None, {"number": 1, "rounds": 2}]
    assert done["steps"][0]["output"] == {"outcome": "done", "summary": "Built the thing."}
    [between] = attempts_of(get_run(client, high["id"]))
    work, round_ = attempts_of(done)
    assert work["started_at"] < between["started_at"] < round_["started_at"]
