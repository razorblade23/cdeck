"""The shipped Breakdown Workflow, phase 1: spec, spec Gate, post, decompose, a plan Gate that
only notifies (docs/workflows/breakdown.md)."""

import json
import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from test_sync import sync
from test_tasks import board
from test_triage_pipeline import LABELS, REPO, a_project
from test_web_push import register
from workflow_helpers import listed

SHIPPED = Path(__file__).parents[2] / "docs" / "workflows" / "breakdown.yaml"
SPEC = "## Spec\nGoal: ship it.\nAcceptance: it works."
SUBTASKS = [
    {"title": "First", "body": "Do A.\n\nAcceptance: A works."},
    {"title": "Second", "body": "Do B on top of A.", "blocked_by": 0},
]
BIG = {"outcome": "needs_spec", "category": "enhancement", "comment": "Big."}


def steps_of(text: str) -> dict[str, dict]:
    """Every step of the file by id, nested ones included."""
    found: dict[str, dict] = {}

    def walk(steps: list[dict]) -> None:
        for step in steps:
            found[step["id"]] = step
            for branch in (step.get("cases") or {}).values():
                walk(branch)
            walk(step.get("otherwise") or [])

    walk(yaml.safe_load(text)["steps"])
    return found


def test_the_file_has_the_shape_phase_1_promises() -> None:
    steps = steps_of(SHIPPED.read_text())

    outcomes = steps["triage"]["output"]["properties"]["outcome"]["enum"]
    assert {"needs_spec", "ready_for_agent", "needs_info", "ready_for_human"} <= set(outcomes)
    assert {"wontfix", "blocked"} <= set(outcomes)
    assert steps["spec"]["changes_files"] is False
    assert steps["spec"]["ask"]["when"] == {"outcome": ["needs_info"]}
    assert steps["decompose"]["changes_files"] is False
    assert "subtasks" in steps["decompose"]["output"]["required"]
    subtasks = steps["decompose"]["output"]["properties"]["subtasks"]
    assert subtasks["type"] == "array"
    assert subtasks["items"]["required"] == ["title", "body"]
    assert subtasks["items"]["properties"]["blocked_by"]["type"] == "integer"
    prompt = steps["decompose"]["prompt"]
    assert "stand alone" in prompt
    assert "acceptance criteria" in prompt
    assert "context" in prompt
    assert steps["post-spec"]["comment"] == "{{ spec.spec }}"
    # The plan Gate's "go" reaches a Notify and nothing that writes.
    assert [s["type"] for s in steps["plan-decided"]["cases"]["go"]] == ["notify"]
    for step in steps.values():
        if step["type"] == "gate":
            assert "|" not in step["message"]


def installed(client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path) -> dict:
    shutil.copy(SHIPPED, workflows / "breakdown.yaml")
    github.define_labels(REPO, *LABELS)
    github.open_issue(REPO, 1, "Big thing", "Many parts.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=True)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    return task


def script(claude: Path, *results: dict) -> None:
    """One Agent call returns each of `results`, in order."""
    stand_in_claude.script(
        claude,
        sequence=[{"lines": [stand_in_claude.init(), stand_in_claude.result(r)]} for r in results],
    )


def at_a_gate(client: TestClient, run_id: int) -> dict:
    deadline = time.monotonic() + 20
    while get_run(client, run_id)["state"] != "at_gate":
        client.app.state.runs.look()
        assert time.monotonic() < deadline, get_run(client, run_id)
        time.sleep(0.05)
    return get_run(client, run_id)


def answer(client: TestClient, run_id: int, text: str) -> None:
    response = client.post(f"/api/runs/{run_id}/answer", json={"answer": text})
    assert response.status_code == 200, response.text


def took(run: dict) -> dict[str, str]:
    return {s["key"]: s["state"] for s in run["steps"]}


def test_the_shipped_file_is_valid_and_listed_for_a_task_of_its_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    task = installed(client, github, tmp_path, workflows)

    [entry] = listed(client, task["id"])

    assert entry["id"] == "breakdown"
    assert entry["usable"] is True, entry["unusable_reason"]


def test_a_big_issue_takes_the_long_path_and_the_plan_gate_only_notifies(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    task = installed(client, github, tmp_path, workflows)
    script(claude, BIG, {"outcome": "done", "spec": SPEC}, {"subtasks": SUBTASKS})
    run = dispatched(client, task["id"], "breakdown", approved_text("Big thing", "Many parts."))
    gated = at_a_gate(client, run["id"])
    assert gated["gate"]["step_key"] == "spec-gate"
    assert github.writes == []

    answer(client, run["id"], "go")
    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["step_key"] == "plan-gate"
    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]
    assert body.startswith(SPEC)
    decompose = stand_in_claude.calls(claude)[-1]
    assert SPEC in decompose["stdin"] + " ".join(decompose["argv"])

    answer(client, run["id"], "go")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["tell-plan"] == "succeeded"
    # Phase 1 writes the spec Comment and nothing more: no Sub-issues, no labels.
    assert [w[0] for w in github.writes] == ["post_comment"]
    assert set(github.labels_of(REPO, 1)) == {"needs-triage"}
    assert "plan approved" in [json.loads(p)["text"] for _, p in push_sender.sent][-1]


@pytest.mark.parametrize("gate", ["spec-gate", "plan-gate"])
def test_no_at_either_gate_completes_without_going_further(
    gate: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    task = installed(client, github, tmp_path, workflows)
    script(claude, BIG, {"outcome": "done", "spec": SPEC}, {"subtasks": SUBTASKS})
    run = dispatched(client, task["id"], "breakdown", approved_text("Big thing", "Many parts."))
    at_a_gate(client, run["id"])
    if gate == "plan-gate":
        answer(client, run["id"], "go")
        at_a_gate(client, run["id"])

    answer(client, run["id"], "no")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done).get("tell-plan", "skipped") == "skipped"
    writes = [w[0] for w in github.writes]
    assert writes == ([] if gate == "spec-gate" else ["post_comment"])


def test_a_small_issue_still_goes_to_the_implement_gate(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = installed(client, github, tmp_path, workflows)
    script(claude, {"outcome": "ready_for_agent", "category": "bug", "comment": "Brief."})
    run = dispatched(client, task["id"], "breakdown", approved_text("Big thing", "Many parts."))

    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["step_key"] == "approve"
    assert github.writes == []
