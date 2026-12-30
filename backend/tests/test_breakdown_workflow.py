"""The shipped Breakdown Workflow (a flat version 2 file with Guards and a Repeat, T-915, ADR-0063)
and its implement Workflow, on a Local Task or a Project with a repo: spec, spec Gate, Note,
decompose, a plan Gate whose go creates the Child Tasks, runs them as a stack, joins, combines,
reviews and fixes in a Repeat of at most two Passes, runs the full test suite and merges
(docs/workflows/breakdown.md). Each outcome of the old nested file has a test here: the path
taken, the Steps Skipped and the Notification sent. Triage is a Workflow of its own; this one is
picked for `large`."""

import json
import re
import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender, the_message
from fastapi.testclient import TestClient
from reference_helpers import (
    DESCRIBED,
    NOT_RUN,
    answer,
    at_a_gate,
    kinds,
    prompt_of,
    took,
)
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
OWN_CHECK = {"checked": "-", "pages": ""}
SUMMARY = {"outcome": "done", "summary": "built", **OWN_CHECK}
SUITE = {"outcome": "passed", "summary": "No test failed."}
SKILLS = [
    "breakdown-grill",
    "breakdown-spec",
    "breakdown-tickets",
    "mattpocock-skills:implement",
    "mattpocock-skills:code-review",
    "mattpocock-skills:pr",
]
GRILLED = {
    "outcome": "done",
    "decisions": "Term: Foo.",
    "questions": "",
    "reason": "-",
}
SPECCED = {"outcome": "done", "spec": SPEC, "questions": ""}


def reviewed(verdict: str = "clean", **more: str) -> dict:
    """The output of `breakdown`'s review, which runs the two-axis skill."""
    found = {
        "verdict": verdict,
        "brief": "" if verdict == "clean" else "Fix the off-by-one in parse().",
        "judgement": "-",
        "standards": "One nit.",
        "spec": "All met.",
        "questions": "",
    }
    return {**found, **more}


CLEAN = reviewed(
    reason="-",
    judgement="Nothing to fix. Deferred: the README typo, outside this spec.",
    standards="No findings.",
)
FIX = reviewed(
    "fix",
    reason="-",
    brief="Add B, which the spec asks for.",
    judgement="Spec: B is missing (fix).",
)
PLANNED = {"outcome": "done", "subtasks": SUBTASKS, "questions": ""}
FIXED = {"outcome": "fixed", "summary": "Added B.", "questions": ""}
BODY = ["review", "fix"]
TOP_LEVEL = [
    "grill",
    "spec",
    "spec-gate",
    "post-spec",
    "decompose",
    "plan-gate",
    "create-subtasks",
    "build",
    "wait",
    "combine",
    "told",
    "polish",
    "suite",
    "describe",
    "merge",
    "tell-merged",
]


def steps_of(text: str) -> dict[str, dict]:
    """Every step of the file by id, those inside a Repeat or a Condition too."""
    found: dict[str, dict] = {}

    def walk(steps: list[dict]) -> None:
        for step in steps:
            found[step["id"]] = step
            for branch in (step.get("cases") or {}).values():
                walk(branch)
            walk(step.get("otherwise") or [])
            walk(step.get("steps") or [])

    walk(yaml.safe_load(text)["steps"])
    return found


def skill_of(step: dict) -> str:
    return (WORKFLOWS / "skills" / step["skill"] / "SKILL.md").read_text()


def names_in(text: str) -> set[str]:
    return set(re.findall(r"`([a-z_]+)`", text))


@pytest.mark.parametrize("step_id", ["grill", "spec", "decompose"])
def test_a_skill_names_only_what_its_steps_output_has(step_id: str) -> None:
    step = steps_of(SHIPPED.read_text())[step_id]
    known: set[str] = set()
    for name, schema in step["output"]["properties"].items():
        items = schema.get("items", {}).get("properties", {})
        known |= {name, *items, *schema.get("enum", [])}
    # The "Adapted from" line names other skills, not output fields.
    lines = [n for n in skill_of(step).splitlines() if not n.startswith("Adapted from")]

    assert names_in("\n".join(lines)) - known == set()


def test_the_grill_skill_names_what_an_escalation_is_assessed_by() -> None:
    step = steps_of(SHIPPED.read_text())["grill"]
    read = {field for part, field in step["assess"].items() if part != "when"}
    bullet = next(n for n in skill_of(step).splitlines() if n.startswith("- `escalate`"))

    assert read == {"effort", "kind", "reason"}
    assert read <= set(step["output"]["properties"])
    assert read <= names_in(bullet)


def test_the_file_is_version_2_and_flat() -> None:
    file = yaml.safe_load(SHIPPED.read_text())
    steps = steps_of(SHIPPED.read_text())

    assert file["version"] == 2
    assert file["name"] == "breakdown"
    assert [s["id"] for s in file["steps"]] == TOP_LEVEL
    polish = steps["polish"]
    assert polish["type"] == "repeat"
    assert polish["max"] == 2
    assert polish["until"] == {"value": "review.verdict", "in": ["clean"]}
    assert [s["id"] for s in polish["steps"]] == BODY
    # The old nested steps are gone.
    for gone in (
        "spec-decided",
        "plan-decided",
        "reviewed",
        "tested",
        "recheck",
        "suite-fixed",
        "merge-fixed",
        "tell-fixed-merged",
        "tell-left-out",
        "suite-left-out",
        "suite-unreviewed",
    ):
        assert gone not in steps
    assert [s["type"] for s in steps.values()].count("merge") == 1


def test_a_guard_replaces_each_notify_and_stop_branch() -> None:
    steps = steps_of(SHIPPED.read_text())

    guarded = {k: s["guard"]["when"] for k, s in steps.items() if "guard" in s}
    assert guarded == {
        "spec-gate": {"answer": ["go"]},
        "plan-gate": {"answer": ["go"]},
        "told": {"value": ["completed"]},
        "polish": {"met": [True]},
        "review": {"verdict": ["clean", "fix"]},
        "suite": {"outcome": ["passed"]},
    }
    # Only a Cancelled child is left out, and only then does the message name them.
    assert steps["told"]["value"] == "wait.outcome"
    assert steps["told"]["cases"] == {"completed": []}
    left_out = steps["told"]["guard"]["otherwise"]
    assert "{{ combine.left_out }}" in left_out
    assert "Nothing was reviewed or merged: it needs you." in left_out
    # The Notifications no longer quote the steps the Repeat replaced.
    for step in steps.values():
        text = yaml.safe_dump(step.get("guard") or {}) + str(step.get("message", ""))
        for gone in ("fix.outcome", "recheck", "suite-fixed"):
            assert gone not in text
    assert "left_out" not in steps["tell-merged"]["message"]
    # It does not claim a merge: the Project may leave the Pull request waiting for you.
    assert "waiting for your review" in steps["tell-merged"]["message"]


def test_the_file_has_the_shape_it_promises() -> None:
    steps = steps_of(SHIPPED.read_text())

    assert "triage" not in steps
    assert steps["grill"]["skill"] == "breakdown-grill"
    assert steps["spec"]["skill"] == "breakdown-spec"
    assert steps["decompose"]["skill"] == "breakdown-tickets"
    assert steps["grill"]["changes_files"] is False
    assert "escalate" in steps["grill"]["output"]["properties"]["outcome"]["enum"]
    assert steps["grill"]["ask"] == {"when": {"outcome": ["needs_info"]}, "questions": "questions"}
    assert steps["grill"]["assess"]["when"] == {"outcome": ["escalate"]}
    assert "track" not in steps["grill"]
    assert "{{ task }}" in steps["grill"]["prompt"]
    assert steps["spec"]["changes_files"] is False
    assert "escalate" not in steps["spec"]["output"]["properties"]["outcome"]["enum"]
    assert "assess" not in steps["spec"]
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
    assert steps["build"]["type"] == "delegate"
    assert steps["build"]["resolve"] == {}  # Child Runs resolve blockers_conflict, with no Gate
    assert steps["build"]["workflow"] == "implement"
    assert steps["build"]["approved_by"] == "plan-gate"
    assert steps["wait"]["type"] == "join"
    assert steps["combine"]["join"] == "wait"
    assert steps["combine"]["resolve"] == {}  # an Agent may resolve Conflicts, with no Grants
    # The review is the orchestrator of ADR-0045: the skill, read-only, on Opus, with its limits.
    review = steps["review"]
    assert review["skill"] == "mattpocock-skills:code-review"
    assert review["changes_files"] is False
    assert review["model"] == "opus"
    assert review["limits"] == {"minutes": 30, "usd": 5}
    assert "{{ spec.spec }}" in review["prompt"]
    assert "{{ wait.summaries }}" in review["prompt"]
    assert "{{ combine.resolved }}" in review["prompt"]
    assert "combined branch" in review["prompt"]
    assert "{{ polish.pass }}" in review["prompt"]
    assert "{{ review.brief }}" in review["prompt"]
    assert "{{ fix.summary }}" in review["prompt"]
    assert review["ask"] == {"when": {"verdict": ["needs_info"]}, "questions": "questions"}
    assert review["assess"] == {
        "when": {"verdict": ["escalate"]},
        "kind": "kind",
        "reason": "reason",
    }
    assert review["output"]["required"] == [
        "verdict",
        "brief",
        "judgement",
        "standards",
        "spec",
        "questions",
        "reason",
    ]
    assert review["output"]["properties"]["verdict"]["enum"] == [
        "clean",
        "fix",
        "needs_info",
        "escalate",
    ]
    # Gaps are fixed in one step that changes files and the suite runs after the Repeat.
    fix = steps["fix"]
    assert fix["changes_files"] is True
    assert fix["grants"] == ["python", "node", "tests"]
    assert fix["limits"] == {"minutes": 60, "usd": 10}
    assert "verify" not in fix
    assert "fails_on" not in fix
    assert "guard" not in fix
    assert fix["ask"] == {"when": {"outcome": ["needs_info"]}, "questions": "questions"}
    assert fix["output"]["properties"]["outcome"]["enum"] == ["fixed", "partial", "needs_info"]
    assert "{{ review.brief }}" in fix["prompt"]
    assert "Commit" in fix["prompt"]
    assert "Do not push" in fix["prompt"]
    assert "Never run the repository's full test suite" in fix["prompt"]
    suite = steps["suite"]
    assert suite["grants"] == ["python", "node", "tests"]
    assert "full test suite" in suite["prompt"]
    assert suite["output"]["properties"]["outcome"]["enum"] == ["passed", "failed", "not_run"]
    assert steps["merge"]["fix_checks"] == {"grants": ["python", "node", "tests"]}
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
    shutil.copy(SHIPPED, workflows)
    shutil.copy(IMPLEMENT, workflows)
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
    built = [
        {"outcome": "done", "summary": "built A", **OWN_CHECK},
        {"outcome": "done", "summary": "built B", **OWN_CHECK},
    ]
    script(claude, GRILLED, SPECCED, PLANNED, *built, CLEAN, SUITE, DESCRIBED)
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
    seen = stand_in_claude.calls(claude)[-3]  # the suite and the description come after it
    prompt = seen["stdin"] + " ".join(seen["argv"])
    assert SPEC in prompt
    assert "built A" in prompt
    assert "built B" in prompt
    described = prompt_of(stand_in_claude.calls(claude)[-1])
    for child, summary in ((first, "built A"), (second, "built B")):
        told = described.split(f"### Child Run on T-{child['id']} {child['title']} (completed)")
        assert len(told) == 2
        assert summary in told[1].split("\n### ")[0]
    assert took(done)["describe"] == "succeeded"
    assert took(done)["wait"] == "succeeded"
    assert took(done)["fix"] == "skipped"  # no gaps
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
    message = the_message(push_sender)
    assert "Review clean" in message
    assert "full test suite passed" in message
    assert "cancelled" not in message
    assert "waiting for your review" in message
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
    built = [{"outcome": "done", "summary": f"built {name}", **OWN_CHECK} for name in "ABCD"]
    script(claude, GRILLED, SPECCED, planned, *built, CLEAN, SUITE, DESCRIBED)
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
            for r in (GRILLED, SPECCED, apart, SUMMARY, SUMMARY, resolved, CLEAN, SUITE, DESCRIBED)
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
    # The review's, before the suite's and the description's.
    prompt = stand_in_claude.calls(claude)[-3]["stdin"]
    second = tasks_under(client, task)[1]
    conflict = f"T-{second['id']} Second: shared.txt; also changed glue.txt"
    assert conflict in prompt
    assert conflict in stand_in_claude.calls(claude)[-1]["stdin"]
    wait_for_supervisor_to_end(client)


def assert_skipped(run: dict, *keys: str) -> None:
    assert [k for k in keys if took(run).get(k) != "skipped"] == []


def at_the_join(client: TestClient, run_id: int, claude: Path) -> dict:
    """The Run at its join, the first child's Agent hanging: it is cancelled here."""
    joined = settle(client, run_id, "at_join")
    # The first child's Agent hangs before it is cancelled: the call after grill, spec, decompose.
    deadline = time.monotonic() + 30
    while len(stand_in_claude.calls(claude)) < 4:
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert client.post(f"/api/runs/{joined['children'][0]['run_id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    return joined


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_cancelled_child_ends_the_run_after_the_combine_and_the_message_names_it(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows, github, allowed=True)
    hang = {"lines": [stand_in_claude.init(skills=SKILLS)], "hang": True}
    unstacked = [{"title": "First", "body": "Do A."}, {"title": "Second", "body": "B."}]
    stand_in_claude.script(
        claude,
        sequence=[answering(r) for r in (GRILLED, SPECCED, {**PLANNED, "subtasks": unstacked})]
        + [hang, answering(SUMMARY)],
    )
    run = dispatched(client, task["id"], "breakdown")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")
    at_the_join(client, run["id"], claude)

    done = settle(client, run["id"], "completed")

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert [c["title"] for c in combine["output"]["left_out"]] == ["First"]
    assert [c["title"] for c in combine["output"]["combined"]] == ["Second"]
    assert took(done)["told"] == "succeeded"
    # Nothing is reviewed, fixed or tested, and nothing is merged.
    assert_skipped(done, "polish", "review", "fix", "suite", "describe", "merge", "tell-merged")
    assert len(stand_in_claude.calls(claude)) == 5  # no review, no suite
    message = the_message(push_sender)
    assert "These Child Tasks were cancelled and are not in it" in message
    assert "First" in message and "Second" not in message
    assert "Nothing was reviewed or merged" in message
    assert github.writes == []
    wait_for_supervisor_to_end(client)


@pytest.mark.parametrize("gate", ["spec-gate", "plan-gate"])
def test_no_at_either_gate_completes_without_going_further_and_says_so(
    gate: str,
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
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
    assert took(done)[gate] == "succeeded"
    later = ["post-spec", "decompose", "plan-gate"] if gate == "spec-gate" else []
    assert_skipped(
        done,
        *later,
        "create-subtasks",
        "build",
        "wait",
        "combine",
        "told",
        "polish",
        "suite",
        "describe",
        "merge",
        "tell-merged",
    )
    assert len(notes_of(client, task)) == (0 if gate == "spec-gate" else 1)
    assert tasks_under(client, task) == []
    message = the_message(push_sender)
    assert "You answered no" in message
    if gate == "spec-gate":
        assert "nothing was planned" in message
        assert len(stand_in_claude.calls(claude)) == 2
    else:
        assert "no Child Task was created" in message
        assert len(stand_in_claude.calls(claude)) == 3


# --- the Merge step ---------------------------------------------------------------------------


def broken_down(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    *,
    allowed: bool,
    review: dict = CLEAN,
    after: list[dict] | None = None,
    ends: str = "completed",
) -> dict:
    """The Breakdown Workflow run on a Task of a Project with a repo until it is `ends`. The
    Agent calls after the review's are `after` (scenarios of the stand-in), else the suite's and
    the description's."""
    git.commits_on_add = True
    task = installed(client, tmp_path, workflows, github, allowed=allowed)
    built = [
        {"outcome": "done", "summary": "built A", **OWN_CHECK},
        {"outcome": "done", "summary": "built B", **OWN_CHECK},
    ]
    stand_in_claude.script(
        claude,
        sequence=[answering(r) for r in (GRILLED, SPECCED, PLANNED, *built, review)]
        + (after if after is not None else [answering(SUITE), answering(DESCRIBED)]),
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


def passes(run: dict, key: str) -> list[int | None]:
    return [s["pass_number"] for s in run["steps"] if s["key"] == key]


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_clean_review_in_pass_1_skips_the_fix_and_merges_with_the_switch_on(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)

    done = broken_down(client, git, github, tmp_path, workflows, claude, allowed=True)

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    merge = next(s for s in done["steps"] if s["key"] == "merge")
    assert merge["state"] == "succeeded"
    assert merge["output"]["head"] == combine["output"]["tip"]
    state = took(done)
    assert [state[k] for k in ("told", "polish", "review", "suite", "tell-merged")] == [
        "succeeded"
    ] * 5
    assert state["describe"] == "succeeded"
    assert state["fix"] == "skipped"
    assert passes(done, "review") == [1]
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    message = the_message(push_sender)
    assert "Review clean" in message
    assert "full test suite passed" in message


def test_a_clean_review_skips_the_merge_step_with_the_switch_off_and_still_notifies(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    done = broken_down(client, git, github, tmp_path, workflows, claude, allowed=False)

    assert (took(done)["merge"], took(done)["tell-merged"]) == ("skipped", "succeeded")
    assert github.writes == []
    assert "waiting for your review if the Project doesn't let Runs merge" in the_message(
        push_sender
    )


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_failed_suite_merges_nothing_and_says_so(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    after = [answering({"outcome": "failed", "summary": "It broke."})]

    done = broken_down(client, git, github, tmp_path, workflows, claude, allowed=True, after=after)

    assert done["state"] == "completed"
    assert_skipped(done, "describe", "merge", "tell-merged")
    message = the_message(push_sender)
    assert "Review clean, full test suite failed" in message
    assert "Nothing was merged" in message
    assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_suite_that_was_not_run_fails_the_run(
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
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        after=[answering(NOT_RUN)],
        ends="failed",
    )

    suite = next(s for s in done["steps"] if s["key"] == "suite")
    assert (suite["state"], suite["failure_reason"]) == ("failed", "fails_on")
    assert not {"describe", "merge", "tell-merged"} & set(took(done))
    body = json.loads(push_sender.sent[-1][1])["body"]
    assert body.startswith("The Run failed: ")
    assert github.writes == []


# --- fixing what the review found -------------------------------------------------------------


def end_commit_of(client: TestClient, run_id: int, key: str) -> str | None:
    """Where the Task's branch was as the Run's Step `key` ended, as the Merge step reads it."""
    with Session(client.app.state.engine) as db:
        done = select(Step).where(Step.run_id == run_id, Step.key == key, Step.state == "succeeded")
        return db.exec(done).one().end_commit


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_gaps_are_fixed_reviewed_again_in_pass_2_and_the_suite_runs_on_the_fixed_branch(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    after = [answering(r) for r in (FIXED, CLEAN, SUITE, DESCRIBED)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=FIX, after=after
    )

    ran = [
        (s["key"], s["pass_number"])
        for s in done["steps"]
        if s["state"] != "skipped" and s["key"] in ("review", "fix", "suite", "describe", "merge")
    ]
    assert ran == [
        ("review", 1),
        ("fix", 1),
        ("review", 2),
        ("suite", None),
        ("describe", None),
        ("merge", None),
    ]
    assert took(done)["tell-merged"] == "succeeded"
    calls = stand_in_claude.calls(claude)
    review_1, fix, review_2 = (c["stdin"] + " ".join(c["argv"]) for c in calls[-5:-2])
    for seen in ("Add B, which the spec asks for.", "built A", "built B"):
        assert seen in fix
    assert "Pass 1" in review_1
    assert "Pass 2" in review_2
    assert "Added B." in review_2
    assert "Add B, which the spec asks for." in review_2
    # The fix changed files in the Parent Task's Worktree, where the combined branch is.
    [(parent_worktree, _)] = [m for m in git.merged if m[0] == calls[-4]["cwd"]]
    assert Path(parent_worktree).name.startswith(f"T-{done['task_id']}-")
    message = the_message(push_sender)
    assert "Review clean, full test suite passed" in message
    assert "fix" not in message.lower().replace("full", "")
    assert kinds(github) == ["create_ready_pull_request", "merge"]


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
    after = [answering(r) for r in (FIXED, CLEAN, SUITE, DESCRIBED)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=allowed, review=FIX, after=after
    )

    combine = next(s for s in done["steps"] if s["key"] == "combine")
    merge = next(s for s in done["steps"] if s["key"] == "merge")
    fixed = end_commit_of(client, done["id"], "fix")
    assert fixed not in (None, combine["output"]["tip"])  # the fix step moved the branch
    if allowed:
        assert merge["state"] == "succeeded"
        assert git.commit_contains("", merge["output"]["head"], fixed)
        assert kinds(github) == ["create_ready_pull_request", "merge"]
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
    after = [
        answering(FIXED, leave_files=["fixed.txt"]),
        *map(answering, (CLEAN, SUITE, DESCRIBED)),
    ]

    done = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        review=FIX,
        after=after,
        ends="failed",
    )

    merge = next(s for s in done["steps"] if s["key"] == "merge")
    assert merge["failure_reason"] == "merge_worktree_dirty"
    assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_clean_pass_2_followed_by_a_failed_suite_merges_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    failed = {"outcome": "failed", "summary": "It broke."}
    after = [answering(r) for r in (FIXED, CLEAN, failed)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=FIX, after=after
    )

    assert done["state"] == "completed"
    assert_skipped(done, "describe", "merge", "tell-merged")
    assert passes(done, "review") == [1, 2]
    combine = next(s for s in done["steps"] if s["key"] == "combine")
    assert the_message(push_sender) == (
        f"Combined into {combine['output']['branch']}. "
        "Review clean, full test suite failed. Nothing was merged: it needs you."
    )
    assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_review_still_saying_fix_in_pass_2_runs_the_fixer_again_and_merges_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    still = {**FIX, "brief": "C is still missing."}
    partial = {**FIXED, "outcome": "partial", "summary": "Added half of B."}
    after = [answering(r) for r in (partial, still, FIXED)]  # no suite after them

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=FIX, after=after
    )

    assert done["state"] == "completed"
    assert passes(done, "review") == [1, 2]
    assert passes(done, "fix") == [1, 2]  # the fix of Pass 2 is not reviewed
    assert_skipped(done, "suite", "describe", "merge", "tell-merged")
    assert len(stand_in_claude.calls(claude)) == 3 + 2 + 4  # grill, spec, plan, 2 builds, 4 more
    message = the_message(push_sender)
    assert "Review fix after 2 Passes" in message
    assert "finish it in a Session" in message
    assert "Nothing was merged" in message
    assert github.writes == []


def test_a_review_that_needs_info_makes_the_run_asking_with_its_questions(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asked = {**CLEAN, "verdict": "needs_info", "questions": "Is C in scope? Recommended: yes."}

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


@pytest.mark.parametrize("in_pass", [1, 2])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_review_that_needs_info_carried_on_unanswered_stops_without_the_suite(
    in_pass: int,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    questions = "Is C in scope? Recommended: yes."
    asked = {**CLEAN, "verdict": "needs_info", "questions": questions}
    review, after = (asked, []) if in_pass == 1 else (FIX, [answering(FIXED), answering(asked)])
    asking = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        review=review,
        after=after,
        ends="asking",
    )
    assert asking["asking"]["step_key"] == "review"
    response = client.post(
        f"/api/runs/{asking['id']}/asking",
        json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert response.status_code == 200, response.text

    done = finished(client, asking["id"])

    assert done["state"] == "completed"
    assert_skipped(done, "suite", "describe", "merge", "tell-merged")
    assert passes(done, "review") == list(range(1, in_pass + 1))
    if in_pass == 1:
        assert_skipped(done, "fix")
    message = the_message(push_sender)
    assert "The review waits on your decisions" in message
    assert "Nothing was merged" in message
    assert questions not in message
    assert github.writes == []
    wait_for_supervisor_to_end(client)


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
        review=FIX,
        after=[answering(asked)],
        ends="asking",
    )

    assert asking["asking"]["step_key"] == "fix"
    assert asking["asking"]["questions"] == "Keep B optional? (Yes)"
