"""The shipped Breakdown Workflow and its implement Workflow: spec, spec Gate, post, decompose, a
plan Gate whose go creates the Sub-issues, runs them as a stack, joins and reviews
(docs/workflows/breakdown.md)."""

import json
import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from test_join_steps import settle
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import sync
from test_tasks import board
from test_triage_pipeline import LABELS, REPO, a_project
from test_web_push import register
from workflow_helpers import listed

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
SHIPPED = WORKFLOWS / "breakdown.yaml"
IMPLEMENT = WORKFLOWS / "implement.yaml"
SPEC = "## Spec\nGoal: ship it.\nAcceptance: it works."
SUBTASKS = [
    {"title": "First", "body": "Do A.\n\nAcceptance: A works."},
    {"title": "Second", "body": "Do B on top of A.", "blocked_by": 0},
]
SKILLS = ["mattpocock-skills:triage", "mattpocock-skills:implement"]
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


def test_the_file_has_the_shape_it_promises() -> None:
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
    # The plan Gate's "go" creates, delegates, joins, reviews read-only, then notifies.
    go = steps["plan-decided"]["cases"]["go"]
    assert [s["type"] for s in go] == ["issue", "delegate", "join", "agent", "notify"]
    assert steps["build"]["workflow"] == "implement"
    assert steps["build"]["approved_by"] == "plan-gate"
    assert steps["review"]["changes_files"] is False
    assert "{{ spec.spec }}" in steps["review"]["prompt"]
    for step in steps.values():
        if step["type"] == "gate":
            assert "|" not in step["message"]


def installed(client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path) -> dict:
    shutil.copy(SHIPPED, workflows / "breakdown.yaml")
    shutil.copy(IMPLEMENT, workflows / "implement.yaml")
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
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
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


def test_the_implement_workflow_commits_and_delegates_nothing() -> None:
    steps = steps_of(IMPLEMENT.read_text())

    assert [s["type"] for s in steps.values()] == ["agent", "notify"]
    assert steps["build"].get("changes_files", True) is True
    assert "Commit" in steps["build"]["prompt"]


def test_the_shipped_file_is_valid_and_listed_for_a_task_of_its_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    task = installed(client, github, tmp_path, workflows)

    entries = {e["id"]: e for e in listed(client, task["id"])}

    assert set(entries) == {"breakdown", "implement"}
    for entry in entries.values():
        assert entry["usable"] is True, entry["unusable_reason"]


def test_a_big_issue_is_broken_down_built_as_a_stack_joined_and_reviewed(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    git.commits_on_add = True
    task = installed(client, github, tmp_path, workflows)
    repository = tmp_path / "repository"
    built = [{"outcome": "done", "summary": "built A"}, {"outcome": "done", "summary": "built B"}]
    review = {"verdict": "matches", "findings": "Nothing missing."}
    script(claude, BIG, {"outcome": "done", "spec": SPEC}, {"subtasks": SUBTASKS}, *built, review)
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
    done = settle(client, run["id"], "completed")

    # The Sub-issues, chained as the plan said.
    first, second = github.sub_issues_of(REPO, 1)
    assert [github.title_of(REPO, n) for n in (first, second)] == ["First", "Second"]
    assert github.blocked_by(REPO, first) == []
    assert github.blocked_by(REPO, second) == [first]
    assert all("ready-for-agent" in github.labels_of(REPO, n) for n in (first, second))
    # One Child Run each, of the implement Workflow, the second built on the first's branch.
    children = [get_run(client, c["run_id"]) for c in done["children"]]
    assert [c["state"] for c in children] == ["completed", "completed"]
    assert [c["workflow_id"] for c in children] == ["implement", "implement"]
    first_work, second_work = git.added
    assert first_work.base == git.default_base(str(repository))
    assert second_work.base == git.branches_of(repository)[first_work.branch]
    assert [c["base"] for c in children] == [None, second_work.base]
    # The review saw the spec and what the children reported.
    seen = stand_in_claude.calls(claude)[-1]
    prompt = seen["stdin"] + " ".join(seen["argv"])
    assert SPEC in prompt
    assert "built A" in prompt
    assert "built B" in prompt
    assert took(done)["wait"] == "succeeded"
    assert took(done)["tell-done"] == "succeeded"
    assert "review says matches" in [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    wait_for_supervisor_to_end(client)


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
    assert took(done).get("create-subtasks", "skipped") == "skipped"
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
