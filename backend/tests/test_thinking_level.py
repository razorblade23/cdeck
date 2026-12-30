"""The Thinking level of an Agent step (ADR-0033): `thinking:` in the Workflow file."""

from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

LEVELS = ["low", "medium", "high", "xhigh", "max"]


def flow(*, agent: str = "claude-code", step: str = "", more: str = "") -> str:
    return (
        "version: 1\nprojects: [mine]\nsteps:\n"
        "  - id: look\n    type: agent\n    changes_files: false\n    prompt: Look.\n"
        f"    agent: {agent}\n{step}{more}"
    )


def reason_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> str | None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    return next(e for e in listed(client, task["id"]) if e["id"] == "flow")["unusable_reason"]


def run_flow(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, **dispatch: str
) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow", **dispatch)["id"])


def claude_succeeds(claude: Path) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result()])


@pytest.mark.parametrize("agent", ["claude-code", "codex"])
@pytest.mark.parametrize("level", LEVELS)
def test_an_agent_step_of_either_agent_may_name_each_level(
    client: TestClient, tmp_path: Path, workflows: Path, agent: str, level: str
) -> None:
    text = flow(agent=agent, step=f"    thinking: {level}\n")

    assert reason_of(client, tmp_path, workflows, text) is None


@pytest.mark.parametrize("word", ["ultra", "persistent", "minimal", "High", "3"])
def test_any_other_word_is_an_error_in_the_file(
    client: TestClient, tmp_path: Path, workflows: Path, word: str
) -> None:
    text = flow(agent="codex", step=f"    thinking: {word}\n")

    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None and "thinking" in reason


@pytest.mark.parametrize(
    "step",
    [
        "  - id: ask\n    type: model\n    prompt: Go.\n    thinking: low\n"
        "    output: {type: object}\n",
        "  - id: merge\n    type: merge\n    resolve: {thinking: low}\n",
        "  - id: merge\n    type: merge\n    fix_checks: {thinking: low}\n",
        "  - id: gather\n    type: combine\n    join: wait\n    resolve: {thinking: low}\n",
        "  - id: work\n    type: agent\n    prompt: Go.\n"
        "    verify: {thinking: low, commands: [{run: make}]}\n",
    ],
    ids=["model-step", "merge-resolve", "fix_checks", "combine-resolve", "verify"],
)
def test_what_takes_no_thinking_refuses_it(
    client: TestClient, tmp_path: Path, workflows: Path, step: str
) -> None:
    reason = reason_of(client, tmp_path, workflows, "version: 1\nprojects: [mine]\nsteps:\n" + step)

    assert reason is not None and "thinking" in reason


def test_claude_code_gets_the_level_as_effort_and_the_attempt_records_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_succeeds(claude)

    run = run_flow(client, tmp_path, workflows, flow(step="    thinking: xhigh\n"))

    assert run["state"] == "completed", run
    [call] = stand_in_claude.calls(claude)
    assert call["argv"][call["argv"].index("--effort") + 1] == "xhigh"
    assert run["steps"][0]["attempts"][0]["thinking"] == "xhigh"


def test_a_step_without_thinking_leaves_claude_code_its_own_default(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_succeeds(claude)

    run = run_flow(client, tmp_path, workflows, flow())

    assert run["state"] == "completed", run
    [call] = stand_in_claude.calls(claude)
    assert "--effort" not in call["argv"]
    assert run["steps"][0]["attempts"][0]["thinking"] is None


def test_a_model_chosen_at_dispatch_keeps_the_steps_thinking_level(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    claude_succeeds(claude)
    text = flow(step="    thinking: low\n    model: haiku\n")

    run = run_flow(client, tmp_path, workflows, text, model="sonnet")

    assert run["state"] == "completed", run
    [call] = stand_in_claude.calls(claude)
    assert call["argv"][call["argv"].index("--model") + 1] == "sonnet"
    assert call["argv"][call["argv"].index("--effort") + 1] == "low"


@pytest.mark.parametrize("step", ["    thinking: max\n", ""], ids=["named", "left-out"])
def test_codex_gets_the_level_as_its_reasoning_effort(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, step: str
) -> None:
    stand_in_codex.script(
        codex, lines=[stand_in_codex.thread_started(), stand_in_codex.turn_completed()]
    )

    run = run_flow(client, tmp_path, workflows, flow(agent="codex", step=step))

    assert run["state"] == "completed", run
    [call] = stand_in_codex.calls(codex)
    effort = [a for a in call["argv"] if a.startswith("model_reasoning_effort")]
    assert effort == (['model_reasoning_effort="max"'] if step else [])
    assert run["steps"][0]["attempts"][0]["thinking"] == ("max" if step else None)
