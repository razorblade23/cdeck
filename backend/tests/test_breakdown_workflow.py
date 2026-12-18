"""The shipped Breakdown Workflow and its implement Workflow, on a Local Task: spec, spec Gate,
Note, decompose, a plan Gate whose go creates the Child Tasks, runs them as a stack, joins and
reviews (docs/workflows/breakdown.md). Triage is a Workflow of its own; this one is picked for
`large`."""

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
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session, select
from test_join_steps import settle
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import REPO
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import listed
from worktree_helpers import updated

from cdeck.workflows.models import Step

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
SHIPPED = WORKFLOWS / "breakdown.yaml"
IMPLEMENT = WORKFLOWS / "implement.yaml"
SPEC = "## Spec\nGoal: ship it.\nAcceptance: it works."
SUBTASKS = [
    {"title": "First", "body": "Do A.\n\nAcceptance: A works."},
    {"title": "Second", "body": "Do B on top of A.", "blocked_by": [0]},
]
SUMMARY = {"outcome": "done", "summary": "built"}
SUITE = {"outcome": "passed", "summary": "No test failed."}
SKILLS = [
    "breakdown-grill",
    "breakdown-spec",
    "breakdown-tickets",
    "mattpocock-skills:implement",
    "mattpocock-skills:code-review",
]
GRILLED = {
    "outcome": "done",
    "decisions": "Term: Foo.",
    "questions": "",
    "track": "small",
    "reason": "-",
}
SPECCED = {"outcome": "done", "spec": SPEC, "questions": ""}
CLEAN = {
    "verdict": "clean",
    "brief": "",
    "judgement": "Nothing to fix. Deferred: the README typo, outside this spec.",
    "standards": "No findings.",
    "spec": "No findings.",
    "questions": "",
    "track": "human",
    "reason": "-",
}
FIX = {
    **CLEAN,
    "verdict": "fix",
    "brief": "Add B, which the spec asks for.",
    "judgement": "Spec: B is missing (fix).",
}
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
    assert "{{ task }}" in steps["grill"]["prompt"]
    assert steps["spec"]["changes_files"] is False
    assert "escalate" not in steps["spec"]["output"]["properties"]["outcome"]["enum"]
    assert "track" not in steps["spec"]
    assert steps["spec"]["ask"]["when"] == {"outcome": ["needs_info"]}
    assert "spec" in steps["spec"]["output"]["required"]
    assert "{{ task }}" in steps["spec"]["prompt"]
    assert "{{ grill.decisions }}" in steps["spec"]["prompt"]
    assert steps["decompose"]["ask"]["when"] == {"outcome": ["needs_info"]}
    assert "escalate" not in steps["decompose"]["output"]["properties"]["outcome"]["enum"]
    assert steps["decompose"]["changes_files"] is False
    assert "subtasks" in steps["decompose"]["output"]["required"]
    subtasks = steps["decompose"]["output"]["properties"]["subtasks"]
    assert subtasks["type"] == "array"
    assert subtasks["items"]["required"] == ["title", "body"]
    assert subtasks["items"]["properties"]["blocked_by"]["type"] == "array"
    prompt = steps["decompose"]["prompt"]
    assert "stand alone" in prompt
    assert "acceptance criteria" in prompt
    assert "context" in prompt
    assert steps["post-spec"]["type"] == "task"
    assert steps["post-spec"]["note"] == "{{ spec.spec }}"
    assert steps["create-subtasks"]["type"] == "task"
    # The plan Gate's "go" creates, delegates, joins, combines, reviews read-only, then each path
    # runs the full test suite once and notifies.
    go = steps["plan-decided"]["cases"]["go"]
    assert [s["type"] for s in go] == ["task", "delegate", "join", "combine", "agent", "condition"]
    assert steps["build"]["resolve"] == {}  # Child Runs resolve blockers_conflict, with no Gate
    assert steps["combine"]["join"] == "wait"
    assert steps["combine"]["resolve"] == {}  # an Agent may resolve Conflicts, with no Grants
    assert "{{ combine.resolved }}" in steps["review"]["prompt"]
    assert "combined branch" in steps["review"]["prompt"]
    # The review is the orchestrator of ADR-0045: the skill, read-only, on Opus, with its limits.
    for name in ("review", "recheck"):
        orchestrator = steps[name]
        assert orchestrator["skill"] == "mattpocock-skills:code-review"
        assert orchestrator["changes_files"] is False
        assert orchestrator["model"] == "opus"
        assert orchestrator["limits"] == {"minutes": 30, "usd": 5}
        assert "{{ spec.spec }}" in orchestrator["prompt"]
        assert "{{ wait.summaries }}" in orchestrator["prompt"]
        assert orchestrator["ask"] == {
            "when": {"verdict": ["needs_info"]},
            "questions": "questions",
        }
        assert orchestrator["track"]["when"] == {"verdict": ["escalate"]}
    assert steps["review"]["output"]["required"] == [
        "verdict",
        "brief",
        "judgement",
        "standards",
        "spec",
        "questions",
        "track",
        "reason",
    ]
    assert steps["review"]["output"]["properties"]["verdict"]["enum"] == [
        "clean",
        "fix",
        "needs_info",
        "escalate",
    ]
    # Only a Cancelled child is left out, and only then does the message name them.
    assert steps["told"]["value"] == "wait.outcome"
    assert [s["id"] for s in steps["told"]["cases"]["some_cancelled"]] == [
        "suite-left-out",
        "tell-left-out",
    ]
    assert "{{ combine.left_out }}" in steps["tell-left-out"]["message"]
    for name in ("tell-merged", "tell-tests", "tell-done", "tell-fixed-merged"):
        assert "left_out" not in steps[name]["message"]
    # Each path runs the full test suite once, with the same prompt.
    suites = ["suite-left-out", "suite", "suite-fixed", "suite-unreviewed"]
    assert len({steps[s]["prompt"] for s in suites}) == 1
    assert "full test suite" in steps["suite"]["prompt"]
    # A Merge step where nothing was left out, the last review was clean and the suite passed.
    assert [s["type"] for s in steps.values()].count("merge") == 2
    assert steps["reviewed"]["value"] == "review.verdict"
    assert list(steps["reviewed"]["cases"]) == ["clean", "fix"]
    assert [s["id"] for s in steps["reviewed"]["cases"]["clean"]] == ["suite", "tested"]
    assert steps["tested"]["value"] == "suite.outcome"
    assert [s["id"] for s in steps["tested"]["cases"]["passed"]] == ["merge", "tell-merged"]
    assert "merge." not in steps["tell-merged"]["message"]
    # Gaps are fixed in one step that changes files, rechecked once, and the suite runs after.
    assert [s["id"] for s in steps["reviewed"]["cases"]["fix"]] == [
        "fix",
        "recheck",
        "suite-fixed",
        "rechecked",
    ]
    fix = steps["fix"]
    assert fix["changes_files"] is True
    assert fix["grants"] == ["python", "node", "tests"]
    assert fix["limits"] == {"minutes": 60, "usd": 10}
    assert "fails_on" not in fix
    assert fix["ask"] == {"when": {"outcome": ["needs_info"]}, "questions": "questions"}
    assert fix["output"]["properties"]["outcome"]["enum"] == ["fixed", "partial", "needs_info"]
    for reference in "{{ review.brief }}":
        assert reference in fix["prompt"]
    assert "Commit" in fix["prompt"]
    assert "Do not push" in fix["prompt"]
    assert "Never run the repository's full test suite" in fix["prompt"]
    recheck = steps["recheck"]
    assert recheck["changes_files"] is False
    assert recheck["output"] == steps["review"]["output"]
    assert recheck["track"] == steps["review"]["track"]
    assert "{{ fix.summary }}" in recheck["prompt"]
    assert "{{ review.brief }}" in recheck["prompt"]
    assert steps["rechecked"]["value"] == "recheck.verdict"
    assert steps["fixed-tested"]["value"] == "suite-fixed.outcome"
    assert [s["id"] for s in steps["fixed-tested"]["cases"]["passed"]] == [
        "merge-fixed",
        "tell-fixed-merged",
    ]
    for name in ("tell-fixed-tests", "tell-fixed-left"):
        message = steps[name]["message"]
        for reference in ("fix.outcome", "fix.summary", "recheck.verdict", "recheck.judgement"):
            assert "{{ " + reference + " }}" in message
        assert "{{ suite-fixed.outcome }}" in message
        assert "Nothing was merged" in message
    assert steps["build"]["workflow"] == "implement"
    assert steps["build"]["approved_by"] == "plan-gate"
    assert steps["review"]["changes_files"] is False
    assert "{{ spec.spec }}" in steps["review"]["prompt"]
    for step in steps.values():
        if step["type"] == "gate":
            assert "|" not in step["message"]


def installed(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    github: FakeGitHub | None = None,
    *,
    allowed: bool = False,
) -> dict:
    """The shipped files and a Local Task `Big thing` in Project `cdeck`. With `github`, the
    Project has a repo there, and `allowed` turns on its switch to let Runs merge."""
    shutil.copy(SHIPPED, workflows / "breakdown.yaml")
    shutil.copy(IMPLEMENT, workflows / "implement.yaml")
    repository = tmp_path / "repository"
    client.app.state.git.make_repository(repository)
    if github is None:
        project = make_project(client, repository, "cdeck")
    else:
        github.add_repo(REPO)
        project = make_project(client, repository, "cdeck", github_repo=REPO)
    updated(client, project["id"], parallel_sessions=True, merge_without_you=allowed)
    return make_task(client, project["id"], "Big thing", body="Many parts.")


def script(claude: Path, *results: dict) -> None:
    """One Agent call returns each of `results`, in order."""
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )


def notes_of(client: TestClient, task: dict) -> list[dict]:
    return client.get(f"/api/tasks/{task['id']}/notes").json()


def tasks_under(client: TestClient, task: dict) -> list[dict]:
    found = client.get(
        f"/api/projects/{task['project_id']}/tasks", params={"parent_id": task["id"]}
    )
    return found.json()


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

    # No Merge step: it runs no checks, and as a Child Run's Workflow it would always be Skipped.
    assert [s["type"] for s in steps.values()] == ["agent", "notify"]
    assert steps["build"].get("changes_files", True) is True
    assert "Commit" in steps["build"]["prompt"]
    # The parent reviews the combined work once, so a Child Run neither reviews nor is asked to.
    assert "Do not run `code-review`" in steps["build"]["prompt"]


def test_the_shipped_file_is_valid_and_listed_for_a_task_of_its_project(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = installed(client, tmp_path, workflows)

    entries = {e["id"]: e for e in listed(client, task["id"])}

    assert set(entries) == {"breakdown", "implement"}
    for entry in entries.values():
        assert entry["usable"] is True, entry["unusable_reason"]


def test_a_big_issue_is_broken_down_built_as_a_stack_joined_and_reviewed(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows)
    repository = tmp_path / "repository"
    built = [{"outcome": "done", "summary": "built A"}, {"outcome": "done", "summary": "built B"}]
    script(claude, GRILLED, SPECCED, PLANNED, *built, CLEAN, SUITE)
    run = dispatched(client, task["id"], "breakdown")
    gated = at_a_gate(client, run["id"])
    assert gated["gate"]["step_key"] == "spec-gate"
    assert notes_of(client, task) == []

    answer(client, run["id"], "go")
    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["step_key"] == "plan-gate"
    [note] = notes_of(client, task)
    assert (note["author"], note["text"]) == ("cdeck", SPEC)
    spec_call = stand_in_claude.calls(claude)[1]
    assert "Term: Foo." in spec_call["stdin"] + " ".join(spec_call["argv"])
    decompose = stand_in_claude.calls(claude)[-1]
    assert SPEC in decompose["stdin"] + " ".join(decompose["argv"])

    answer(client, run["id"], "go")
    done = settle(client, run["id"], "completed")

    # The Child Tasks, chained as the plan said.
    first, second = tasks_under(client, task)
    assert [t["title"] for t in (first, second)] == ["First", "Second"]
    assert first["blocked_by"] == []
    assert [b["id"] for b in second["blocked_by"]] == [first["id"]]
    assert all("ready-for-agent" in [x["name"] for x in t["labels"]] for t in (first, second))
    # One Child Run each, of the implement Workflow, the second built on the first's branch.
    children = [get_run(client, c["run_id"]) for c in done["children"]]
    assert [c["state"] for c in children] == ["completed", "completed"]
    assert [c["workflow_id"] for c in children] == ["implement", "implement"]
    first_work, second_work, _parent_work = git.added  # the parent's is made for the Combine step
    assert first_work.base == git.default_base(str(repository))
    assert second_work.base == git.branches_of(repository)[first_work.branch]
    assert [c["base"] for c in children] == [None, second_work.base]
    # The review saw the spec and what the children reported.
    seen = stand_in_claude.calls(claude)[-2]  # the full test suite comes after it
    prompt = seen["stdin"] + " ".join(seen["argv"])
    assert SPEC in prompt
    assert "built A" in prompt
    assert "built B" in prompt
    assert took(done)["wait"] == "succeeded"
    assert (took(done)["fix"], took(done)["recheck"]) == ("skipped", "skipped")  # no gaps
    assert took(done)["merge"] == "skipped"  # a Local Task has no repo to merge into
    assert took(done)["tell-merged"] == "succeeded"
    # The children's branches were combined onto the Parent Task's branch, in its Worktree.
    parent = client.get(f"/api/tasks/{task['id']}").json()
    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert combine["output"]["branch"] == parent["worktree_branch"]
    assert combine["output"]["left_out"] == []
    assert [c["title"] for c in combine["output"]["combined"]] == ["First", "Second"]
    assert git.worktrees[Path(parent["worktree_path"]).resolve()][1] == parent["worktree_branch"]
    assert [worktree for worktree, _ in git.merged] == [parent["worktree_path"]]
    assert "combined branch" in prompt
    assert "there was no Conflict" in prompt and "{{" not in prompt
    # ...and the review read that Worktree, where the combined branch is checked out: a step that
    # may not change files is given its working directory as the one directory it is added.
    argv = seen["argv"]
    assert argv[argv.index("--add-dir") + 1] == parent["worktree_path"]
    message = [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    assert "review says clean" in message
    assert "Deferred: the README typo" in message
    assert "Full test suite: passed" in message
    assert "cancelled" not in message
    assert "waits for you to review it" in message
    wait_for_supervisor_to_end(client)


def test_a_breakdown_whose_graph_has_several_blockers_runs_to_the_end_and_combines(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    git.agent_commits = True  # each Agent commits after its blockers were merged in
    task = installed(client, tmp_path, workflows)
    repository = tmp_path / "repository"
    diamond = [
        {"title": "Base", "body": "Do A."},
        {"title": "Left", "body": "Do B.", "blocked_by": [0]},
        {"title": "Right", "body": "Do C.", "blocked_by": [0]},
        {"title": "Top", "body": "Do D.", "blocked_by": [1, 2]},
    ]
    planned = {"outcome": "done", "subtasks": diamond, "questions": ""}
    built = [{"outcome": "done", "summary": f"built {name}"} for name in "ABCD"]
    review = CLEAN
    script(claude, GRILLED, SPECCED, planned, *built, review, SUITE)
    run = dispatched(client, task["id"], "breakdown")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")

    done = settle(client, run["id"], "completed")

    children = [get_run(client, c["run_id"]) for c in done["children"]]
    assert [c["state"] for c in children] == ["completed"] * 4
    base, left, right, top = (client.get(f"/api/tasks/{c['task_id']}").json() for c in children)
    tips = git.branches_of(repository)
    # Top started from Left's commit, merged Right's in, and its base is after that.
    assert children[3]["base"] not in (None, tips[left["worktree_branch"]])
    merged_into_top = [c for w, c in git.merged if w == top["worktree_path"]]
    assert len(merged_into_top) == 1
    for held in (base, left, right):
        assert git.branch_contains(
            str(repository), top["worktree_branch"], tips[held["worktree_branch"]]
        )
    # The Combine step merged only the end of the graph into the Parent Task's branch.
    parent = client.get(f"/api/tasks/{task['id']}").json()
    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert [c["title"] for c in combine["output"]["combined"]] == ["Base", "Left", "Right", "Top"]
    assert [c for w, c in git.merged if w == parent["worktree_path"]] == [
        tips[top["worktree_branch"]]
    ]
    # Contained, not the tip: here each Agent commits, and that of the full test suite runs after.
    assert git.branch_contains(str(repository), parent["worktree_branch"], combine["output"]["tip"])
    wait_for_supervisor_to_end(client)


def test_a_conflict_is_resolved_shown_at_a_gate_and_pointed_out_to_the_review(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    git.agent_commits = True
    task = installed(client, tmp_path, workflows)
    apart = {**PLANNED, "subtasks": [{"title": t, "body": f"Do {t}."} for t in ("First", "Second")]}
    resolved = {
        "outcome": "resolved",
        "files": [{"path": "shared.txt", "reason": "kept both"}],
        "reason": "",
        "questions": "",
    }
    stand_in_claude.script(
        claude,
        sequence=[
            {
                "lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)],
                "write_files": {"shared.txt": "both\n", "glue.txt": "x\n"} if r is resolved else {},
            }
            for r in (GRILLED, SPECCED, apart, SUMMARY, SUMMARY, resolved, CLEAN, SUITE)
        ],
    )

    def second_conflicts() -> None:
        git.agent_commits = False  # the Agent that resolves only edits files
        branches = git.branches_of(tmp_path / "repository")
        git.conflicts[branches[git.added[1].branch]] = ["shared.txt"]

    git.during_merge = second_conflicts
    run = dispatched(client, task["id"], "breakdown")
    for _ in ("spec-gate", "plan-gate"):
        at_a_gate(client, run["id"])
        answer(client, run["id"], "go")

    gated = settle(client, run["id"], "at_gate")

    assert gated["gate"]["step_key"] == "cdeck:combine:combine"
    assert "review" not in took(gated)
    answer(client, run["id"], "go")
    settle(client, run["id"], "completed")
    prompt = stand_in_claude.calls(claude)[-2]["stdin"]  # the review's, before the suite's
    second = tasks_under(client, task)[1]
    assert f"T-{second['id']} Second: shared.txt; also changed glue.txt" in prompt
    wait_for_supervisor_to_end(client)


def test_a_cancelled_child_is_named_in_the_notify_message(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows)
    built = {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(SUMMARY)]}
    review = FIX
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
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(SUITE)]},
        ],
    )
    run = dispatched(client, task["id"], "breakdown")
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
    first_task = get_run(client, first["run_id"])["task_id"]
    assert client.post(f"/api/runs/{first['run_id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    done = settle(client, run["id"], "completed")

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert [c["title"] for c in combine["output"]["left_out"]] == ["First"]
    assert [c["title"] for c in combine["output"]["combined"]] == ["Second"]
    assert took(done)["tell-left-out"] == "succeeded"
    # Though the review found gaps, nothing is fixed where a child was Cancelled.
    assert (took(done)["fix"], took(done)["recheck"]) == ("skipped", "skipped")
    message = [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    assert f"T-{first_task} First" in message
    assert "Second" not in message
    assert "Review says fix" in message
    wait_for_supervisor_to_end(client)


@pytest.mark.parametrize("gate", ["spec-gate", "plan-gate"])
def test_no_at_either_gate_completes_without_going_further(
    gate: str,
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    task = installed(client, tmp_path, workflows)
    script(claude, GRILLED, SPECCED, PLANNED)
    run = dispatched(client, task["id"], "breakdown")
    at_a_gate(client, run["id"])
    if gate == "plan-gate":
        answer(client, run["id"], "go")
        at_a_gate(client, run["id"])

    answer(client, run["id"], "no")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done).get("create-subtasks", "skipped") == "skipped"
    assert len(notes_of(client, task)) == (0 if gate == "spec-gate" else 1)
    assert tasks_under(client, task) == []


# --- the Merge step ---------------------------------------------------------------------------

REVIEWED = CLEAN


def broken_down(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    *,
    allowed: bool,
    review: dict = REVIEWED,
    suite: dict = SUITE,
    after: list[dict] | None = None,
    ends: str = "completed",
) -> dict:
    """The Breakdown Workflow run on a Task of a Project with a repo until it is `ends`. The
    Agent calls after the review's are `after` (scenarios of the stand-in), else the suite's."""
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows, github, allowed=allowed)
    built = [{"outcome": "done", "summary": "built A"}, {"outcome": "done", "summary": "built B"}]
    stand_in_claude.script(
        claude,
        sequence=[answering(r) for r in (GRILLED, SPECCED, PLANNED, *built, review)]
        + (after if after is not None else [answering(suite)]),
    )
    run = dispatched(client, task["id"], "breakdown")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    done = settle(client, run["id"], ends)
    wait_for_supervisor_to_end(client)
    return done


def answering(result: dict, **more: object) -> dict:
    """One Agent call of the stand-in that returns `result`."""
    return {
        "lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(result)],
        **more,
    }


def merges(github: FakeGitHub) -> list[str]:
    return [w[0] for w in github.writes]


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_passing_breakdown_merges_the_combined_branch_with_the_switch_on(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = broken_down(client, git, github, tmp_path, workflows, claude, allowed=True)

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    merge = next(s for s in done["steps"] if s["key"] == "merge")
    assert merge["state"] == "succeeded"
    assert merge["output"]["head"] == combine["output"]["tip"]
    assert took(done)["tell-merged"] == "succeeded"
    assert merges(github) == ["create_ready_pull_request", "merge"]


def test_a_passing_breakdown_skips_the_merge_step_with_the_switch_off(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = broken_down(client, git, github, tmp_path, workflows, claude, allowed=False)

    assert (took(done)["merge"], took(done)["tell-merged"]) == ("skipped", "succeeded")
    assert github.writes == []


@pytest.mark.parametrize(
    ("review", "suite", "told"),
    [
        (REVIEWED, {"outcome": "failed", "summary": "It broke."}, "tell-tests"),
        (REVIEWED, {"outcome": "not_run", "summary": "No suite."}, "tell-tests"),
    ],
)
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_suite_that_did_not_pass_merges_nothing(
    review: dict,
    suite: dict,
    told: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=review, suite=suite
    )

    assert took(done).get("merge", "skipped") == "skipped"
    assert took(done)[told] == "succeeded"
    assert "Nothing was merged" in [json.loads(p)["text"] for _, p in push_sender.sent][-1]
    assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_cancelled_child_task_keeps_the_branch_from_being_merged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows, github, allowed=True)
    hang = {"lines": [stand_in_claude.init(skills=SKILLS)], "hang": True}
    built = {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(SUMMARY)]}
    after = [{"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
             for r in (REVIEWED, SUITE)]  # fmt: skip
    unstacked = [{"title": "First", "body": "Do A."}, {"title": "Second", "body": "B."}]
    first = [GRILLED, SPECCED, {**PLANNED, "subtasks": unstacked}]
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in first
        ]
        + [hang, built, *after],
    )
    run = dispatched(client, task["id"], "breakdown")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    joined = settle(client, run["id"], "at_join")
    deadline = time.monotonic() + 30
    while len(stand_in_claude.calls(claude)) < 4:
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert client.post(f"/api/runs/{joined['children'][0]['run_id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    done = settle(client, run["id"], "completed")

    assert took(done)["tell-left-out"] == "succeeded"
    assert took(done).get("merge", "skipped") == "skipped"
    assert github.writes == []
    wait_for_supervisor_to_end(client)


# --- fixing what the review found -------------------------------------------------------------

GAPS = FIX
FIXED = {"outcome": "fixed", "summary": "Added B.", "questions": ""}


def agent_steps(run: dict) -> list[str]:
    """The keys of the Run's Steps from the review on, in the order they ran, Conditions and
    Skipped Steps left out."""
    keys = [s["key"] for s in run["steps"] if s["type"] != "condition" and s["state"] != "skipped"]
    return keys[keys.index("review") :]


def end_commit_of(client: TestClient, run_id: int, key: str) -> str | None:
    """Where the Task's branch was as the Run's Step `key` ended, as the Merge step reads it."""
    with Session(client.app.state.engine) as db:
        return db.exec(select(Step).where(Step.run_id == run_id, Step.key == key)).one().end_commit


def last_message(push_sender: FakePushSender) -> str:
    return [json.loads(p)["text"] for _, p in push_sender.sent][-1]


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_gaps_are_fixed_rechecked_and_the_suite_runs_on_the_fixed_branch(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    after = [answering(r) for r in (FIXED, REVIEWED, SUITE)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=GAPS, after=after
    )

    assert agent_steps(done) == [
        "review",
        "fix",
        "recheck",
        "suite-fixed",
        "merge-fixed",
        "tell-fixed-merged",
    ]
    calls = stand_in_claude.calls(claude)
    fix, recheck = (c["stdin"] + " ".join(c["argv"]) for c in calls[-3:-1])
    for seen in ("Add B, which the spec asks for.", "built A", "built B"):
        assert seen in fix
    assert "Added B." in recheck
    # The fix changed files in the Parent Task's Worktree, where the combined branch is.
    [(parent_worktree, _)] = [m for m in git.merged if m[0] == calls[-3]["cwd"]]
    assert Path(parent_worktree).name.startswith(f"{done['task_id']}-")
    assert "Added B." in last_message(push_sender)
    assert merges(github) == ["create_ready_pull_request", "merge"]


@pytest.mark.parametrize("allowed", [True, False])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_commit_by_the_fix_step_is_merged_and_not_taken_for_a_moved_branch(
    allowed: bool,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    git.agent_commits = True  # each Agent step that changes files commits, the fix step too
    after = [answering(r) for r in (FIXED, REVIEWED, SUITE)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=allowed, review=GAPS, after=after
    )

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    merge = next(s for s in done["steps"] if s["key"] == "merge-fixed")
    fixed = end_commit_of(client, done["id"], "fix")
    assert fixed not in (None, combine["output"]["tip"])  # the fix step moved the branch
    if allowed:
        assert merge["state"] == "succeeded"
        assert git.commit_contains("", merge["output"]["head"], fixed)
        assert merges(github) == ["create_ready_pull_request", "merge"]
    else:
        assert merge["state"] == "skipped"
        assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_work_the_fix_step_left_uncommitted_fails_the_merge_step(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    after = [answering(FIXED, leave_files=["fixed.txt"]), answering(REVIEWED), answering(SUITE)]

    done = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        review=GAPS,
        after=after,
        ends="failed",
    )

    merge = next(s for s in done["steps"] if s["key"] == "merge-fixed")
    assert merge["failure_reason"] == "merge_worktree_dirty"
    assert github.writes == []


@pytest.mark.parametrize(
    ("recheck", "suite", "told"),
    [
        ({**GAPS, "brief": "C is still missing."}, SUITE, "tell-fixed-left"),
        (REVIEWED, {"outcome": "failed", "summary": "It broke."}, "tell-fixed-tests"),
        (REVIEWED, {"outcome": "not_run", "summary": "No suite."}, "tell-fixed-tests"),
    ],
)
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_fix_that_left_gaps_or_failed_the_suite_merges_nothing(
    recheck: dict,
    suite: dict,
    told: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    partial = {"outcome": "partial", "summary": "Added half of B."}
    after = [answering(r) for r in ({**FIXED, **partial}, recheck, suite)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=GAPS, after=after
    )

    assert took(done).get("merge-fixed", "skipped") == "skipped"
    assert took(done)[told] == "succeeded"
    message = last_message(push_sender)
    assert "Nothing was merged" in message
    assert "Fix: partial. Added half of B." in message
    assert f"Recheck says {recheck['verdict']}." in message
    if recheck["verdict"] == "fix":
        assert f"What is left: {recheck['brief']}" in message
    assert recheck["judgement"] in message
    assert f"Full test suite: {suite['outcome']}. {suite['summary']}" in message
    assert github.writes == []


def test_a_review_that_needs_info_makes_the_run_asking_with_its_questions(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asked = {**REVIEWED, "verdict": "needs_info", "questions": "Is C in scope? Recommended: yes."}

    asking = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        review=asked,
        after=[],
        ends="asking",
    )

    assert asking["asking"]["step_key"] == "review"
    assert asking["asking"]["questions"] == "Is C in scope? Recommended: yes."
    assert github.writes == []


def test_a_fix_step_that_needs_info_asks_its_questions(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asked = {"outcome": "needs_info", "summary": "-", "questions": "Keep B optional? (Yes)"}

    asking = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=False,
        review=GAPS,
        after=[answering(asked)],
        ends="asking",
    )

    assert asking["asking"]["step_key"] == "fix"
    assert asking["asking"]["questions"] == "Keep B optional? (Yes)"
