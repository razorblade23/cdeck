"""The `fallback` of an Agent step: a second Agent for when a Plan limit is reached (ADR-0081).

The Projects here are laid out unlike cdeck's own repository: a plain directory or a bare git
repository, with no GitHub and no tests of their own.
"""

import json
import subprocess
from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, retry_run
from test_agent_step_runs import reading
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow
from worktree_helpers import updated

from cdeck.git import GitCli

CLAUDE_REACHED = [
    stand_in_claude.init(),
    {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1800000000}},
    stand_in_claude.result(),
]
CLAUDE_DONE = [stand_in_claude.init(), stand_in_claude.result()]
CODEX_REACHED = [
    stand_in_codex.thread_started(),
    {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}},
]
CODEX_DONE = [stand_in_codex.thread_started(), stand_in_codex.turn_completed()]


@pytest.fixture
def git(tmp_path: Path) -> GitCli:
    """The real git, so that what a stand-in commits and leaves is what cdeck sees."""
    return GitCli(tmp_path / "data" / "worktrees")


@pytest.fixture
def agents(claude: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Both stand-in Agents, each in a directory of its own, as each has its own scenario."""
    codex = stand_in_codex.install(tmp_path / "codex-bin")
    monkeypatch.setenv("PATH", stand_in_codex.in_path(codex))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return claude, codex


def flow(step: str = "", *, fallback: str = "{agent: codex}", more: str = "") -> str:
    key = f"    fallback: {fallback}\n" if fallback else ""
    return (
        "version: 1\nprojects: [mine]\nsteps:\n"
        "  - id: look\n    type: agent\n    changes_files: false\n"
        f"    prompt: Look at it.\n{key}{step}{more}"
    )


def run_flow(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, **dispatch: str
) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow", **dispatch)["id"], timeout=60)


def reason_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> str | None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    return next(e for e in listed(client, task["id"]) if e["id"] == "flow")["unusable_reason"]


def given(call: dict, flag: str) -> str | None:
    argv = call["argv"]
    return argv[argv.index(flag) + 1] if flag in argv else None


def effort_of(call: dict) -> list[str]:
    return [a for a in call["argv"] if a.startswith("model_reasoning_effort")]


# --- the file -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        flow(),
        flow(
            fallback="{agent: codex, model: gpt-x, thinking: low, limits: {minutes: 5, tokens: 9}}"
        ),
        flow("    agent: codex\n", fallback="{agent: claude-code, limits: {usd: 1, turns: 3}}"),
        flow("    limits: {usd: 2}\n"),  # the step's own limits are for its own Agent
    ],
    ids=["agent-only", "every-key", "codex-first", "step-limits"],
)
def test_an_agent_step_may_name_a_fallback(
    client: TestClient, tmp_path: Path, workflows: Path, text: str
) -> None:
    assert reason_of(client, tmp_path, workflows, text) is None


def with_grant(grant: str, step: str = "", fallback: str = "{agent: codex}") -> str:
    text = flow(step + "    grants: [wide]\n", fallback=fallback)
    return text.replace("steps:\n", f"grants:\n  wide: {grant}\nsteps:\n")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (flow(fallback="{model: opus}"), "agent"),
        (flow(fallback="codex"), "fallback"),
        (flow(fallback="{agent: gemini}"), "gemini"),
        (flow(fallback="{agent: codex, prompt: Other.}"), "prompt"),
        (flow(fallback="{agent: claude-code}"), "already runs on"),
        (flow("    agent: codex\n"), "already runs on"),
        (flow(fallback="{agent: codex, limits: {usd: 1}}"), "Codex takes no `usd`"),
        (
            flow("    agent: codex\n", fallback="{agent: claude-code, limits: {tokens: 1}}"),
            "Claude Code takes no `tokens`",
        ),
        (with_grant("{unix_sockets: true}"), "unix_sockets"),
        (with_grant("{command_minutes: 20}"), "command_minutes"),
        (
            with_grant(
                "{unix_sockets: true}", "    agent: codex\n", fallback="{agent: claude-code}"
            ),
            "unix_sockets",
        ),
        (
            "version: 1\nprojects: [mine]\nsteps:\n  - id: ask\n    type: model\n"
            "    prompt: Go.\n    fallback: {agent: codex}\n    output: {type: object}\n",
            "fallback",
        ),
    ],
    ids=[
        "no-agent",
        "not-a-mapping",
        "unknown-agent",
        "unknown-key",
        "same-agent",
        "same-agent-codex",
        "codex-usd",
        "claude-tokens",
        "codex-sockets",
        "codex-command-minutes",
        "codex-first-sockets",
        "model-step",
    ],
)
def test_the_file_check_refuses_wrong_use_with_a_reason(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, said: str
) -> None:
    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None and said in reason, reason


# --- the Run ------------------------------------------------------------------------------


@pytest.mark.heavy
def test_a_reached_plan_limit_is_followed_by_one_attempt_of_the_second_agent(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_claude.script(claude, lines=CLAUDE_REACHED)
    stand_in_codex.script(codex, lines=CODEX_DONE)
    text = flow(
        "    model: opus\n    thinking: max\n    limits: {minutes: 7, usd: 2}\n",
        fallback="{agent: codex, model: gpt-x, thinking: low, limits: {minutes: 11}}",
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    first, second = run["steps"][0]["attempts"]
    assert (first["agent"], first["state"]) == ("claude-code", "stopped_by_plan_limit")
    assert first["note"] is None
    assert (second["agent"], second["state"]) == ("codex", "succeeded")
    assert second["note"].startswith("The Attempt on Claude Code failed:")
    assert "Plan limit" in second["note"]
    assert "2027-01-15T08:00:00+00:00" in second["note"]
    assert (second["model"], second["thinking"]) == ("gpt-x", "low")
    assert second["limits"] == {"minutes": 11, "tokens": 2_000_000}
    [call] = stand_in_codex.calls(codex)
    assert given(call, "-m") == "gpt-x"
    assert effort_of(call) == ['model_reasoning_effort="low"']
    [before] = stand_in_claude.calls(claude)
    assert "Look at it." in json.dumps(before)
    assert "Look at it." in json.dumps(call)


@pytest.mark.heavy
def test_what_the_fallback_leaves_out_is_the_second_agents_own_default(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_codex.script(codex, lines=CODEX_REACHED, exit_code=1)
    stand_in_claude.script(claude, lines=CLAUDE_DONE)
    text = flow(
        "    agent: codex\n    model: gpt-x\n    thinking: high\n"
        "    limits: {minutes: 7, tokens: 100000}\n",
        fallback="{agent: claude-code}",
    )

    run = run_flow(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    second = run["steps"][0]["attempts"][1]
    assert second["agent"] == "claude-code"
    assert (second["model"], second["thinking"]) == (None, None)
    assert second["limits"] == {"minutes": 30, "usd": 5.0, "turns": None}
    [call] = stand_in_claude.calls(claude)
    assert "--model" not in call["argv"] and "--effort" not in call["argv"]


@pytest.mark.heavy
def test_a_model_chosen_at_dispatch_never_reaches_the_fallback_attempt(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_codex.script(codex, lines=CODEX_REACHED, exit_code=1)
    stand_in_claude.script(claude, lines=CLAUDE_DONE)
    # A second step on Claude Code, so that a model of its can be chosen at Dispatch.
    text = flow(
        "    agent: codex\n",
        fallback="{agent: claude-code, model: haiku}",
        more="  - id: then\n    type: agent\n    changes_files: false\n    prompt: Go on.\n",
    )

    run = run_flow(client, tmp_path, workflows, text, model="opus")

    assert run["state"] == "completed", run
    assert [given(c, "--model") for c in stand_in_claude.calls(claude)] == ["haiku", "opus"]


@pytest.mark.heavy
def test_a_failed_fallback_fails_the_step_and_is_not_followed_again(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_claude.script(claude, lines=CLAUDE_REACHED)
    stand_in_codex.script(codex, lines=CODEX_REACHED, exit_code=1)

    run = run_flow(client, tmp_path, workflows, flow())

    [step] = run["steps"]
    assert (run["state"], step["failure_reason"]) == ("failed", "stopped_by_plan_limit")
    assert [a["agent"] for a in step["attempts"]] == ["claude-code", "codex"]


@pytest.mark.heavy
@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ({"stderr": "Not logged in. Please run /login", "exit_code": 1}, "error_result"),
        # A hit that cdeck doesn't recognise (GitHub issue #222).
        (
            {
                "lines": [
                    stand_in_claude.init(),
                    stand_in_claude.result(is_error=True, result="You are out of quota."),
                ]
            },
            "error_result",
        ),
        (
            {
                "lines": [
                    stand_in_claude.init(),
                    stand_in_claude.result(is_error=True, api_error_type="authentication_error"),
                ],
                "exit_code": 1,
            },
            "login_failed",
        ),
    ],
    ids=["no-result", "unrecognised-limit", "login-failed"],
)
def test_no_other_failure_starts_the_fallback(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    agents: tuple[Path, Path],
    scenario: dict,
    reason: str,
) -> None:
    claude, codex = agents
    stand_in_claude.script(claude, **scenario)

    run = run_flow(client, tmp_path, workflows, flow())

    assert run["state"] == "failed", run
    assert run["steps"][0]["failure_reason"] == reason
    assert [a["agent"] for a in run["steps"][0]["attempts"]] == ["claude-code"]
    assert stand_in_codex.calls(codex) == []


@pytest.mark.heavy
def test_without_a_fallback_a_reached_limit_fails_the_step_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_claude.script(claude, lines=CLAUDE_REACHED)

    run = run_flow(client, tmp_path, workflows, flow(fallback=""))

    [step] = run["steps"]
    assert (run["state"], step["failure_reason"]) == ("failed", "stopped_by_plan_limit")
    assert len(step["attempts"]) == 1
    assert stand_in_codex.calls(codex) == []


@pytest.mark.heavy
def test_cdecks_own_hold_starts_no_fallback(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            reading("allowed", 0.95, 0.5, resets=4_000_000_000),
            stand_in_claude.result(),
        ],
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow())
    first = make_task(client, project["id"])
    finished(client, dispatched(client, first["id"], "flow")["id"])
    client.app.state.runs._plan_hold_percent = 80
    second = make_task(client, project["id"])

    held = dispatched(client, second["id"], "flow")
    client.app.state.runs.look()

    run = get_run(client, held["id"])
    assert run["state"] == "queued", run
    assert run["steps"][0]["attempts"] == []
    assert stand_in_codex.calls(codex) == []


@pytest.mark.heavy
def test_a_retry_starts_with_the_first_agent_and_the_files_limits(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    stand_in_claude.script(claude, lines=CLAUDE_REACHED)
    stand_in_codex.script(codex, lines=CODEX_REACHED, exit_code=1)
    failed = run_flow(client, tmp_path, workflows, flow("    limits: {usd: 2}\n"))
    stand_in_claude.script(claude, lines=CLAUDE_DONE)

    response = retry_run(client, failed["id"], {})

    assert response.status_code == 200, response.text
    run = finished(client, failed["id"])
    assert run["state"] == "completed", run
    third = run["steps"][0]["attempts"][2]
    assert (third["agent"], third["note"]) == ("claude-code", None)
    assert third["limits"] == {"minutes": 30, "usd": 2, "turns": None}


def git_project(client: TestClient, tmp_path: Path) -> dict:
    """A Project whose repository has nothing but a first commit, tagged `v1`."""
    repository = tmp_path / "mine"
    repository.mkdir()
    identity = ["-c", "user.name=a", "-c", "user.email=a@b"]
    for args in (
        ["init", "-b", "trunk"],
        ["commit", "--allow-empty", "-m", "start"],
        ["tag", "v1"],
    ):
        subprocess.run(["git", *identity, *args], cwd=repository, check=True, capture_output=True)
    project = make_project(client, repository, "mine")
    updated(client, project["id"], parallel_sessions=True)
    return project


def run_in_git(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = git_project(client, tmp_path)
    write_workflow(workflows, "flow", text.replace("[mine]", f"[{project['name']}]"))
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)


@pytest.mark.heavy
def test_a_stopped_attempt_that_moved_a_tag_is_not_followed(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    """A new Attempt would take the tags as they then are, and the change would go unseen."""
    claude, codex = agents
    stand_in_codex.script(codex, commit={"a": "x"}, tags=["v1"], lines=CODEX_REACHED, exit_code=1)
    text = flow("    agent: codex\n", fallback="{agent: claude-code}").replace(
        "    changes_files: false\n", ""
    )

    run = run_in_git(client, tmp_path, workflows, text)

    [step] = run["steps"]
    assert (run["state"], step["failure_reason"]) == ("failed", "stopped_by_plan_limit"), step
    assert "refs/tags/v1" in step["failure_message"]
    assert stand_in_claude.calls(claude) == []


@pytest.mark.heavy
def test_a_verify_round_stopped_by_a_plan_limit_is_made_by_the_second_agent(
    client: TestClient, tmp_path: Path, workflows: Path, agents: tuple[Path, Path]
) -> None:
    claude, codex = agents
    work = {"lines": CLAUDE_DONE, "commit": {"bad": "x"}}
    stand_in_claude.script(claude, sequence=[work, {"lines": CLAUDE_REACHED}])
    fixed = {"outcome": "fixed", "summary": "Removed it.", "questions": ""}
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(),
            stand_in_codex.agent_message(json.dumps(fixed)),
            stand_in_codex.turn_completed(),
        ],
        remove=["bad"],
    )
    text = flow().replace("    changes_files: false\n", "") + (
        "    verify: {model: haiku, commands: [{run: test ! -f bad}]}\n"
    )

    run = run_in_git(client, tmp_path, workflows, text)

    assert run["state"] == "completed", run
    work_attempt, stopped, second = run["steps"][0]["attempts"]
    assert stopped["state"] == "stopped_by_plan_limit"
    assert (second["agent"], second["model"]) == ("codex", None)
    assert second["verify_round"]["number"] == stopped["verify_round"]["number"] == 1
    [call] = stand_in_codex.calls(codex)
    assert "cdeck's check of it failed" in json.dumps(call)
