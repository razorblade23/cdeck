"""A Model step (ADR-0028): one prompt to Claude with no tools, and one structured answer."""

from pathlib import Path

import pytest
import stand_in_claude
import test_asking
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import (
    GOOD_OUTPUT,
    attempt_directory,
    dispatched,
    finished,
    get_run,
    models_given,
)
from test_file_changing_steps import LOOK, script, wait_until_called
from test_plan_hold import hold, reporting_session
from test_projects import make_project
from test_steering import steer_request
from test_tasks import make_task
from test_track_handover import described, triaging
from test_workflow_validation import only_entry
from workflow_helpers import write_workflow

from cdeck.workflows import records

HEAD = "version: 1\nprojects: [mine]\nsteps:\n"
OUTPUT = """\
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [ready_for_agent, needs_info]}
        comment: {type: string}
"""
MODEL_STEP = """\
  - id: label
    type: model
    prompt: |
      Label "{{ task.title }}".
    model: haiku
    limits: {minutes: 5}
    fails_on: {outcome: [blocked]}
    ask: {when: {outcome: [needs_info]}, questions: comment}
""" + OUTPUT.replace("[ready_for_agent, needs_info]", "[ready_for_agent, needs_info, blocked]")
RUNNABLE = HEAD + "  - id: label\n    type: model\n    prompt: Label it.\n" + OUTPUT


def refusal(client: TestClient, tmp_path: Path, workflows: Path, step: str) -> str | None:
    return only_entry(client, tmp_path, workflows, HEAD + step)["unusable_reason"]


def answers(claude: Path, output: dict = GOOD_OUTPUT) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])


def test_a_model_step_with_every_field_it_may_have_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    assess = "    assess: {when: {outcome: [needs_info]}, effort: size, reason: comment}\n"
    step = MODEL_STEP + assess
    step = step.replace(
        "comment: {type: string}",
        "comment: {type: string}\n        size: {type: string, enum: [small, large]}",
    ).replace("[outcome, comment]", "[outcome, comment, size]")

    assert refusal(client, tmp_path, workflows, step) is None


def test_a_model_step_without_an_output_schema_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    reason = refusal(client, tmp_path, workflows, "  - {id: m, type: model, prompt: Hi}\n")

    assert reason is not None and "output" in reason


@pytest.mark.parametrize(
    ("extra", "complaint"),
    [
        ("skill: triage", "skill"),
        ("changes_files: false", "changes_files"),
        ("grants: [g]", "grants"),
        ("limits: {usd: 1}", "usd"),
        ("limits: {turns: 3}", "turns"),
        ("backend: local", "backend"),
    ],
)
def test_a_model_step_refuses_what_only_an_agent_step_has(
    client: TestClient, tmp_path: Path, workflows: Path, extra: str, complaint: str
) -> None:
    step = RUNNABLE.removeprefix(HEAD) + f"    {extra}\n"

    reason = refusal(client, tmp_path, workflows, step)

    assert reason is not None and complaint in reason


def test_a_model_step_runs_claude_with_no_tools_and_the_schema_and_records_the_attempt(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", RUNNABLE)
    task = make_task(client, project["id"], "Fix the thing")
    answers(claude)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert run["state"] == "completed"
    [step] = run["steps"]
    assert (step["type"], step["state"], step["output"]) == ("model", "succeeded", GOOD_OUTPUT)
    [attempt] = step["attempts"]
    assert attempt["state"] == "succeeded"
    [call] = stand_in_claude.calls(claude)
    argv = call["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert "--json-schema" in argv
    assert "Label it." in call["stdin"]
    assert (attempt_directory(run) / "request.json").exists()
    assert records.read_json(attempt_directory(run), "outcome.json")["result"] == "succeeded"


def test_a_model_step_shows_in_the_runs_outline(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", RUNNABLE)
    task = make_task(client, project["id"])
    answers(claude)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert [(o["key"], o["type"]) for o in run["outline"]] == [("label", "model")]


def test_a_model_step_that_fails_on_its_output_fails_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", HEAD + MODEL_STEP)
    task = make_task(client, project["id"])
    answers(claude, {"outcome": "blocked", "comment": "No."})

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert (run["state"], run["steps"][0]["failure_reason"]) == ("failed", "fails_on")


def test_the_dispatch_model_wins_over_the_steps_model(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", HEAD + MODEL_STEP)
    task = make_task(client, project["id"])
    answers(claude, {"outcome": "ready_for_agent", "comment": "Fine."})

    finished(client, dispatched(client, task["id"], "label", model="sonnet")["id"])
    finished(client, dispatched(client, task["id"], "label")["id"])

    assert models_given(claude) == ["sonnet", "haiku"]


def test_a_model_step_asks_and_runs_again_with_the_answer(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", HEAD + MODEL_STEP)
    task = make_task(client, project["id"])
    asking = {"outcome": "needs_info", "comment": "What version?"}
    answers(claude, asking)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert run["state"] == "asking"
    assert run["asking"]["questions"] == "What version?"
    answers(claude, {"outcome": "ready_for_agent", "comment": "Fine."})
    done = test_asking.answered(client, run, "Version 2.")
    assert done["state"] == "completed"
    assert len(done["steps"][0]["attempts"]) == 2


def test_a_model_step_that_assesses_the_task_sets_it_and_begins_the_follow_on_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    text = (workflows / "triage.yaml").read_text().replace("type: agent", "type: model")
    text = text.replace("    changes_files: false\n", "")
    (workflows / "triage.yaml").write_text(text)
    output = {"outcome": "routed", **described("small"), "why": "One file."}
    answers(claude, output)

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert run["state"] == "completed"
    assert run["follow_on"] is not None
    assert client.get(f"/api/tasks/{task['id']}").json()["track"] == "small"


def test_a_model_step_cannot_be_steered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", RUNNABLE)
    task = make_task(client, project["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "label")

    response = steer_request(client, run["id"], "Be brief.")

    assert response.status_code == 409
    assert response.json()["reason"] == "not_steerable"
    assert get_run(client, run["id"])["steps"][0]["attempts"][0]["can_steer"] is False


def test_a_model_step_counts_toward_the_agent_step_cap_like_an_agent_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    client.app.state.runs._read_only_step_limit = 1  # Model steps count with read-only steps
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    write_workflow(workflows, "label", RUNNABLE)
    first, second = make_task(client, project["id"], "one"), make_task(client, project["id"], "two")
    gate = script(claude, tmp_path, held=True)
    running = dispatched(client, first["id"], "look")
    wait_until_called(claude)

    waiting = dispatched(client, second["id"], "label")

    assert (running["state"], waiting["state"]) == ("running", "queued")
    assert get_run(client, waiting["id"])["queued_for"] == "read_only_cap"
    gate.touch()
    assert finished(client, running["id"])["state"] == "completed"
    assert finished(client, waiting["id"])["steps"][0]["type"] == "model"


def test_a_model_step_is_held_by_the_plan_limit_like_an_agent_step(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", RUNNABLE)
    task = make_task(client, project["id"], "work")
    answers(claude)
    reporting_session(client, session_host, project, five=80)
    hold(client, 80)

    run = dispatched(client, task["id"], "label")

    assert run["state"] == "queued"
    assert get_run(client, run["id"])["queued_for"] == "plan_limit"
    assert stand_in_claude.calls(claude) == []
