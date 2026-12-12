"""The shipped Breakdown Workflow and its implement Workflow: spec, spec Gate, post, decompose, a
plan Gate whose go creates the Sub-issues, runs them as a stack, joins and reviews
(docs/workflows/breakdown.md). Triage is a Workflow of its own; this one is picked for `large`."""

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
SUMMARY = {"outcome": "done", "summary": "built"}
SKILLS = [
    "breakdown-grill",
    "breakdown-spec",
    "breakdown-tickets",
    "mattpocock-skills:implement",
]
GRILLED = {
    "outcome": "done",
    "decisions": "Term: Foo.",
    "questions": "",
    "track": "small",
    "reason": "-",
}
SPECCED = {"outcome": "done", "spec": SPEC, "questions": ""}
PLANNED = {"outcome": "done", "subtasks": SUBTASKS, "questions": ""}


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

    assert "triage" not in steps
    assert steps["grill"]["skill"] == "breakdown-grill"
    assert steps["spec"]["skill"] == "breakdown-spec"
    assert steps["decompose"]["skill"] == "breakdown-tickets"
    assert steps["grill"]["changes_files"] is False
    assert "escalate" in steps["grill"]["output"]["properties"]["outcome"]["enum"]
    assert steps["grill"]["ask"] == {"when": {"outcome": ["needs_info"]}, "questions": "questions"}
    assert steps["grill"]["track"]["when"] == {"outcome": ["escalate"]}
    assert "{{ issue }}" in steps["grill"]["prompt"]
    assert steps["spec"]["changes_files"] is False
    assert "escalate" not in steps["spec"]["output"]["properties"]["outcome"]["enum"]
    assert "track" not in steps["spec"]
    assert steps["spec"]["ask"]["when"] == {"outcome": ["needs_info"]}
    assert "spec" in steps["spec"]["output"]["required"]
    assert "{{ issue }}" in steps["spec"]["prompt"]
    assert "{{ grill.decisions }}" in steps["spec"]["prompt"]
    assert steps["decompose"]["ask"]["when"] == {"outcome": ["needs_info"]}
    assert "escalate" not in steps["decompose"]["output"]["properties"]["outcome"]["enum"]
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
    # The plan Gate's "go" creates, delegates, joins, combines, reviews read-only, then notifies.
    go = steps["plan-decided"]["cases"]["go"]
    assert [s["type"] for s in go] == [
        "issue",
        "delegate",
        "join",
        "combine",
        "agent",
        "condition",
    ]
    assert steps["combine"]["join"] == "wait"
    assert "combined branch" in steps["review"]["prompt"]
    # Only a Cancelled child is left out, and only then does the message name them.
    assert steps["told"]["value"] == "wait.outcome"
    assert "{{ combine.left_out }}" in steps["tell-left-out"]["message"]
    assert "left_out" not in steps["tell-done"]["message"]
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
    review = {"verdict": "matches", "findings": "Nothing missing.", "track": "human", "reason": "-"}
    script(claude, GRILLED, SPECCED, PLANNED, *built, review)
    run = dispatched(client, task["id"], "breakdown", approved_text("Big thing", "Many parts."))
    gated = at_a_gate(client, run["id"])
    assert gated["gate"]["step_key"] == "spec-gate"
    assert github.writes == []

    answer(client, run["id"], "go")
    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["step_key"] == "plan-gate"
    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]
    assert body.startswith(SPEC)
    spec_call = stand_in_claude.calls(claude)[1]
    assert "Term: Foo." in spec_call["stdin"] + " ".join(spec_call["argv"])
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
    first_work, second_work, _parent_work = git.added  # the parent's is made for the Combine step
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
    # The children's branches were combined onto the Parent Task's branch, in its Worktree.
    parent = client.get(f"/api/tasks/{task['id']}").json()
    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert combine["output"]["branch"] == parent["worktree_branch"]
    assert combine["output"]["left_out"] == []
    assert [c["title"] for c in combine["output"]["combined"]] == ["First", "Second"]
    assert git.worktrees[Path(parent["worktree_path"]).resolve()][1] == parent["worktree_branch"]
    assert [worktree for worktree, _ in git.merged] == [parent["worktree_path"]]
    assert "combined branch" in prompt
    # ...and the review read that Worktree, where the combined branch is checked out: a step that
    # may not change files is given its working directory as the one directory it is added.
    argv = seen["argv"]
    assert argv[argv.index("--add-dir") + 1] == parent["worktree_path"]
    message = [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    assert "review says matches" in message
    assert "cancelled" not in message
    wait_for_supervisor_to_end(client)


def test_a_cancelled_child_is_named_in_the_notify_message(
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
    built = {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(SUMMARY)]}
    review = {"verdict": "gaps", "findings": "B is missing.", "track": "human", "reason": "-"}
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in (
                GRILLED,
                SPECCED,
                {
                    "outcome": "done",
                    "questions": "",
                    "subtasks": [
                        {"title": "First", "body": "Do A."},
                        {"title": "Second", "body": "B."},
                    ],
                },
            )
        ]
        + [
            {"lines": [stand_in_claude.init(skills=SKILLS)], "hang": True},
            built,
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(review)]},
        ],
    )
    run = dispatched(client, task["id"], "breakdown", approved_text("Big thing", "Many parts."))
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    joined = settle(client, run["id"], "at_join")
    first = joined["children"][0]
    # The first child's Agent hangs before it is cancelled: the call after grill, spec, decompose.
    deadline = time.monotonic() + 30
    while len(stand_in_claude.calls(claude)) < 4:
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.05)
    first_issue = get_run(client, first["run_id"])["issue_number"]
    assert client.post(f"/api/runs/{first['run_id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    done = settle(client, run["id"], "completed")

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert [c["title"] for c in combine["output"]["left_out"]] == ["First"]
    assert [c["title"] for c in combine["output"]["combined"]] == ["Second"]
    assert took(done)["tell-left-out"] == "succeeded"
    message = [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    assert f"#{first_issue} First" in message
    assert "Second" not in message
    assert "#" in message and "Review says gaps" in message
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
    script(claude, GRILLED, SPECCED, PLANNED)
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
