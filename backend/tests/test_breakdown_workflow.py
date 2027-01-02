"""The shipped Breakdown Workflow (a flat version 2 file with Guards and a Repeat, T-915, ADR-0063)
and its implement Workflow, on a Local Task or a Project with a repo: spec, spec Gate, Note,
decompose, a plan Gate whose go creates the Child Tasks, runs them as a stack, joins, combines,
reviews and fixes in a loop that ends (T-1172), runs the full test suite and merges
(docs/workflows/breakdown.md). Each path has a test here: the path taken, the Steps Skipped and
the Notification sent. Triage is a Workflow of its own; this one is picked for `large`.

The paths of the loop are also run on a Project laid out unlike this repository: a Makefile, no
GitHub and no tests of its own beside what the stand-in Agent reports.
"""

# ruff: noqa: E501, F811  (the prompt text stands here line by line; `gearbox` is a fixture)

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
    commits_in,
    fixed,
    implemented,
    kinds,
    page_checked,
    prompt_of,
    reviewed,
    tidied,
    took,
)
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session, select
from test_asking import answer as reply
from test_findings import finding
from test_join_steps import settle
from test_projects import make_project
from test_review_loop import (
    BAR,
    FIX,
    LATER_PASSES,
    PAGE_CHECK,
    PASS_1,
    STOPPED_AT_THE_PAGES,
    STOPPED_AT_THE_REVIEW,
    TIDY,
    TIDY_UP,
    gearbox,  # noqa: F401  (a fixture)
    installed_in,
    ready,
    shape,
    spaced,
    states,
)
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import REPO
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import listed
from worktree_helpers import updated

from cdeck.workflows import starting_points
from cdeck.workflows.models import Step

pytestmark = pytest.mark.usefixtures("tracks_may_merge")

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
SHIPPED = WORKFLOWS / "breakdown.yaml"
FOLDERS = pytest.mark.parametrize(
    "folder", [WORKFLOWS, starting_points.TEMPLATES], ids=["docs", "shipped"]
)
# `review` in Pass 1 (T-1155, first Note).
PASS_1_OF_REVIEW = """\
# In Pass 1
1. Review the combined branch with the skill code-review. The fixed point is the merge-base of this branch with the repository's
   default branch. The spec is the one below. The Standards reviewer runs on Sonnet and the Spec reviewer on Opus. Do this
   before you read "Another review", so that it doesn't narrow what you look for.
2. Then go through "Another review", below. Its grades are a proposal, not a ruling.
"""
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


def judged(verdict: str = "clean", *found: dict, **more: str) -> dict:
    """The output of `breakdown`'s review: that of `small`, and why it escalates."""
    return reviewed(verdict, *found, **{"reason": "-", **more})


CLEAN = judged()
MISSING_B = finding(title="B is missing", basis="spec")
FIX_B = judged("fix", MISSING_B, brief="Add B, which the spec asks for.")
B_FIXED = judged("clean", finding(title="B is missing", basis="spec", state="fixed"))
PLAIN = {"report": "#1 blocking: B is missing."}
PLANNED = {"outcome": "done", "subtasks": SUBTASKS, "questions": ""}
FIXED = {**fixed(), "summary": "Added B."}
BODY = ["plain", "review", "page-check", "fix"]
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
    "stuck-note",
    "overrule",
    "look",
    "tidy",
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


def test_the_spec_has_a_goal_at_its_top_and_each_child_task_its_own_limits() -> None:
    steps = steps_of(SHIPPED.read_text())
    spec = skill_of(steps["spec"]).split("<spec-template>")[1].split("</spec-template>")[0]
    ticket = skill_of(steps["decompose"]).split("<issue-template>")[1].split("</issue-template>")[0]

    assert spec.strip().startswith(
        "## Goal\n\nStart with `Goal`, one or two sentences on what is different for whom"
        " afterwards, in place of a summary, and end with `Out of scope`. If you can't tell what"
        " the Task is for, ask; don't make up a Goal."
    )
    assert re.findall("^## (.+)$", spec, re.M)[-1] == "Out of Scope"
    assert "\nGoal of the whole: " in ticket
    assert "\n## Out of scope\n" in ticket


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
    assert (polish["max"], polish["last_pass"]) == (3, "check_only")
    assert polish["until"] == [
        {"value": "review.verdict", "in": ["clean"]},
        {"value": "page-check.verdict", "in": ["clean"]},
    ]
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
        "review": {"verdict": ["clean", "fix"]},
        "overrule": {"answer": ["wrong", "defer"]},
        "look": {"answer": ["looked"]},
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
    for step in steps.values():
        if step["type"] == "gate":
            assert "|" not in step["message"]


@FOLDERS
def test_the_passes_their_models_limits_and_keys(folder: Path) -> None:
    text = (folder / "breakdown.yaml").read_text()
    steps = steps_of(text)
    ran_as = {
        key: (
            steps[key].get("model"),
            steps[key].get("thinking"),
            steps[key].get("keep_model", False),
            steps[key].get("limits", {}).get("minutes"),
        )
        for key in ("plain", "review", "page-check", "fix", "tidy", "suite", "describe")
    }

    assert ran_as == {
        "plain": ("sonnet", "high", True, 45),
        "review": ("opus", "medium", True, 45),
        "page-check": ("sonnet", "high", True, 60),
        "fix": (None, None, False, 60),
        "tidy": ("sonnet", None, False, 30),
        "suite": ("haiku", None, True, 60),
        "describe": ("haiku", None, True, 10),
    }
    plain, review = steps["plain"], steps["review"]
    assert plain["when"] == {"value": "polish.pass", "in": [1]}
    assert plain["changes_files"] is False and review["changes_files"] is False
    assert not {"ask", "findings", "skill", "guard"} & set(plain)
    assert list(plain["output"]["properties"]) == ["report"]
    assert review["skill"] == "mattpocock-skills:code-review"
    assert [s for s, step in steps.items() if "findings" in step] == ["review", "page-check"]
    assert review["output"]["required"] == [
        "verdict",
        "findings",
        "tidy_ups",
        "brief",
        "page_check",
        "head",
        "note",
        "questions",
        "reason",
    ]
    assert review["output"]["properties"]["verdict"]["enum"] == [
        "clean",
        "fix",
        "needs_info",
        "escalate",
    ]
    assert review["ask"] == {"when": {"verdict": ["needs_info"]}, "questions": "questions"}
    assert review["assess"] == {
        "when": {"verdict": ["escalate"]},
        "kind": "kind",
        "reason": "reason",
    }
    assert steps["merge"]["reviewed"] == ["review.verdict", "page-check.verdict"]
    assert steps["merge"]["tested"] == "suite.outcome"
    assert steps["merge"]["fix_checks"] == {"grants": ["python", "node", "tests"]}
    assert steps["fix"]["grants"] == ["python", "node", "tests"]
    # `tests` lets one command run as long as a test suite: a script that hangs would use up the step.
    assert steps["page-check"]["grants"] == ["python", "node"]
    assert "verify" not in steps["fix"]
    assert "  # browser:\n  #   read: " in text
    assert "your repository's own way of showing its pages reads or reaches" in text
    assert (
        "A test that skips itself and gives its reason, as one that needs a login or a program this"
        " machine lacks may do, is not a part that could not run: name it in `summary` with its"
        " reason. A part in which every test skipped itself did not run."
    ) in spaced(steps["suite"]["prompt"])
    assert "browser" not in yaml.safe_load(text)["grants"]


def test_the_copy_shipped_is_the_reference_file() -> None:
    assert (starting_points.TEMPLATES / "breakdown.yaml").read_text() == SHIPPED.read_text()


@FOLDERS
def test_the_prompts_hold_the_tested_wording_and_what_each_step_is_given(folder: Path) -> None:
    text = (folder / "breakdown.yaml").read_text()
    steps = steps_of(text)
    prompts = {
        key: spaced(steps[key]["prompt"])
        for key in ("plain", "review", "page-check", "fix", "tidy")
    }
    # The spec stands in place of the Task and brief.
    bar = spaced(BAR).replace("when the Task doesn't ask", "when the spec doesn't ask")

    assert spaced(PASS_1).removeprefix("# In Pass 1 ") in prompts["plain"]
    assert bar in prompts["plain"] and bar in prompts["review"]
    assert spaced(LATER_PASSES) in prompts["review"]
    assert spaced(PASS_1_OF_REVIEW) in prompts["review"]
    assert spaced(PAGE_CHECK) in prompts["page-check"]
    assert spaced(FIX) in prompts["fix"]
    assert spaced(TIDY) in prompts["tidy"]
    assert "Another review judges it after you. You can ask nothing" in prompts["plain"]
    # Only `review` runs a review skill, and only in Pass 1.
    assert "run no review skill, even where these documents ask for one." in prompts["plain"]
    assert "run no review skill" not in prompts["review"]
    for key in ("plain", "review", "page-check", "fix"):
        assert "{{ spec.spec }}" in prompts[key]
        assert "{{ your_words }}" in prompts[key]
        assert "brief.brief" not in prompts[key]
    for key in ("review", "page-check", "fix"):
        assert "later word wins over the spec" in prompts[key]
    for named in ("wait.summaries", "combine.resolved", "plain.report", "polish.pass"):
        assert "{{ " + named + " }}" in prompts["review"]
    assert "Judge it against the spec alone" in prompts["review"]
    assert "{{ wait.summaries }}" in prompts["plain"]
    assert "{{ wait.summaries }} {{ fix.pages }}" in prompts["page-check"]
    assert "{{ review.brief }}" in prompts["fix"] and "{{ page-check.brief }}" in prompts["fix"]
    assert "preview.sh" not in text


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
    script(claude, GRILLED, SPECCED, PLANNED, *built, PLAIN, CLEAN, SUITE, DESCRIBED)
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
    script(claude, GRILLED, SPECCED, planned, *built, PLAIN, CLEAN, SUITE, DESCRIBED)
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
            for r in (
                GRILLED,
                SPECCED,
                apart,
                SUMMARY,
                SUMMARY,
                resolved,
                PLAIN,
                CLEAN,
                SUITE,
                DESCRIBED,
            )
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
    assert_skipped(
        done, "polish", "plain", "review", "fix", "suite", "describe", "merge", "tell-merged"
    )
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
        "stuck-note",
        "overrule",
        "look",
        "tidy",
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
        sequence=[answering(r) for r in (GRILLED, SPECCED, PLANNED, *built, PLAIN, review)]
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
    assert (
        "waiting for your review if the Project or the Task's Track doesn't let it merge"
        in the_message(push_sender)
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
    after = [answering(r) for r in (FIXED, B_FIXED, SUITE, DESCRIBED)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=FIX_B, after=after
    )

    ran = [
        (s["key"], s["pass_number"])
        for s in done["steps"]
        if s["state"] != "skipped"
        and s["key"] in ("plain", "review", "fix", "suite", "describe", "merge")
    ]
    assert ran == [
        ("plain", 1),
        ("review", 1),
        ("fix", 1),
        ("review", 2),
        ("suite", None),
        ("describe", None),
        ("merge", None),
    ]
    assert took(done)["tell-merged"] == "succeeded"
    calls = stand_in_claude.calls(claude)
    plain, review_1, fix, review_2 = (c["stdin"] + " ".join(c["argv"]) for c in calls[-6:-2])
    assert PLAIN["report"] in review_1
    assert "built A" in plain and SPEC in plain
    for seen in ("Add B, which the spec asks for.", "built A", "built B", SPEC):
        assert seen in fix
    assert "Pass 1" in review_1
    assert "Pass 2" in review_2
    assert "Added B." in review_2
    assert "#1 blocking, open: B is missing" in review_2
    assert all("{{" not in p for p in (plain, review_1, fix, review_2))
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commits_in(client, git, monkeypatch, "build", "fix")  # the suite commits nothing
    after = [answering(r) for r in (FIXED, B_FIXED, SUITE, DESCRIBED)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=allowed, review=FIX_B, after=after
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
        *map(answering, (B_FIXED, SUITE, DESCRIBED)),
    ]

    done = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=True,
        review=FIX_B,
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
    after = [answering(r) for r in (FIXED, B_FIXED, failed)]

    done = broken_down(
        client, git, github, tmp_path, workflows, claude, allowed=True, review=FIX_B, after=after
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
    review, after = (asked, []) if in_pass == 1 else (FIX_B, [answering(FIXED), answering(asked)])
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
    asked = {**fixed("needs_info"), "questions": "Keep B optional? (Yes)"}

    asking = broken_down(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        allowed=False,
        review=FIX_B,
        after=[answering(asked)],
        ends="asking",
    )

    assert asking["asking"]["step_key"] == "fix"
    assert asking["asking"]["questions"] == "Keep B optional? (Yes)"


# --- the paths of the loop, on a Project unlike this repository ---------------------------------

ONE_CHILD = {**PLANNED, "subtasks": [{"title": "Only", "body": "Do A."}]}


def approved(client: TestClient, run_id: int) -> None:
    """`go` at the spec Gate and the plan Gate."""
    for _ in ("spec-gate", "plan-gate"):
        at_a_gate(client, run_id)
        answer(client, run_id, "go")


def looped(
    client: TestClient,
    claude: Path,
    workflows: Path,
    project: dict,
    *after_the_child: dict,
    ends: str = "completed",
) -> tuple[dict, dict]:
    """A Run with one Child Task, to the state `ends`; `after_the_child` is what the Agents from
    `plain` on return."""
    installed_in(workflows, "breakdown")
    installed_in(workflows, "implement")
    task = make_task(client, project["id"], "Shift sooner")
    script(claude, GRILLED, SPECCED, ONE_CHILD, implemented(), *after_the_child)
    run = dispatched(client, task["id"], "breakdown")
    approved(client, run["id"])
    done = settle(client, run["id"], ends)
    wait_for_supervisor_to_end(client)
    return task, done


def prompts_after_the_child(claude: Path) -> list[str]:
    return [c["stdin"] for c in stand_in_claude.calls(claude)][4:]


LOOP = ("plain", "review", "page-check", "fix")
AFTER = ("stuck-note", "overrule", "look", "tidy")


def test_a_clean_run_is_ready_and_asks_nothing_after_the_plan(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    _, run = looped(client, claude, workflows, gearbox, PLAIN, CLEAN, SUITE, DESCRIBED)

    assert ready(run), run["merge_verdict"]
    assert shape(run, *LOOP) == [
        ("plain", 1, "succeeded"),
        ("review", 1, "succeeded"),
        ("page-check", 1, "skipped"),
        ("fix", 1, "skipped"),
    ]
    assert [took(run)[k] for k in AFTER] == ["skipped"] * 4
    assert took(run)["merge"] == "skipped"  # no GitHub, and the verdict is given all the same
    assert run["merge_verdict"]["test"]["holds"] is True


def test_a_plain_pass_that_gives_nothing_leaves_the_review_to_the_skill(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    _, run = looped(client, claude, workflows, gearbox, {"report": ""}, CLEAN, SUITE, DESCRIBED)

    assert ready(run), run["merge_verdict"]
    review = prompts_after_the_child(claude)[1]
    assert "It is empty where that review gave nothing." in spaced(review)
    assert "{{" not in review


def test_what_blocks_is_fixed_and_pass_2_settles_it_without_another_plain_pass(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    first = judged("fix", MISSING_B, page_check="needed", head="1" * 40)
    second = judged(
        "clean", finding(title="B is missing", basis="spec", state="fixed"), page_check="needed"
    )
    seen = page_checked("fix")
    seen_again = page_checked("clean", finding(title="The button is hidden", state="fixed"))

    _, run = looped(
        client,
        claude,
        workflows,
        gearbox,
        PLAIN,
        first,
        seen,
        fixed(pages="make show-dialog"),
        second,
        seen_again,
        SUITE,
        DESCRIBED,
    )

    assert ready(run), run["merge_verdict"]
    assert shape(run, *LOOP) == [
        ("plain", 1, "succeeded"),
        ("review", 1, "succeeded"),
        ("page-check", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("plain", 2, "skipped"),
        ("review", 2, "succeeded"),
        ("page-check", 2, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    assert set(states(run).values()) == {"fixed"}
    _, _, check_1, fix, review_2, check_2, *_ = prompts_after_the_child(claude)
    assert "Fixed it." in check_1  # the author's pages are in the Child Runs' summaries
    assert seen["brief"] in fix and first["brief"] in fix
    assert f"git diff {'1' * 40}..HEAD" in spaced(review_2)
    assert "#1 blocking, open: B is missing" in review_2
    assert "#1 blocking, open: The button is hidden" in check_2
    assert "make show-dialog" in check_2
    assert all("{{" not in p for p in prompts_after_the_child(claude))


def still_blocking(
    client: TestClient, claude: Path, workflows: Path, project: dict
) -> tuple[dict, dict]:
    last = judged("fix", MISSING_B, note="Both fixes left it wrong.")
    return looped(
        client,
        claude,
        workflows,
        project,
        PLAIN,
        FIX_B,
        fixed("partial"),
        FIX_B,
        fixed(),
        last,
        SUITE,
        DESCRIBED,
        ends="at_gate",
    )


def test_what_still_blocks_after_pass_3_is_noted_and_waits_for_you(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    task, run = still_blocking(client, claude, workflows, gearbox)

    assert run["gate"]["step_key"] == "overrule"
    assert shape(run, "plain", "review", "fix") == [
        ("plain", 1, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("plain", 2, "skipped"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
        ("plain", 3, "skipped"),
        ("review", 3, "succeeded"),
        ("fix", 3, "skipped"),
    ]
    assert "after 3 Passes" in run["gate"]["message"]
    [note] = [n["text"] for n in notes_of(client, task) if "Both fixes" in n["text"]]
    assert "#1 blocking, open: B is missing" in note


@pytest.mark.parametrize("text, state", [("wrong", "rejected"), ("defer", "deferred")])
def test_overruling_what_blocks_goes_on_to_the_suite_and_the_run_is_ready(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, text: str, state: str
) -> None:
    _, waiting = still_blocking(client, claude, workflows, gearbox)

    answer(client, waiting["id"], text)
    run = finished(client, waiting["id"])

    assert ready(run), run["merge_verdict"]
    assert run["merge_verdict"]["reviews"][0]["why"] == "overruled"
    assert took(run)["suite"] == "succeeded"
    assert states(run) == {("review", 1): state}


def test_stopping_at_the_review_merges_nothing_and_is_not_ready(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    _, waiting = still_blocking(client, claude, workflows, gearbox)

    answer(client, waiting["id"], "stop")
    run = finished(client, waiting["id"])

    assert not ready(run)
    assert run["merge_verdict"]["reason"] == STOPPED_AT_THE_REVIEW
    assert_skipped(run, "suite", "describe", "merge", "tell-merged")


@pytest.mark.parametrize("text", ["looked", "stop"])
def test_an_unseen_page_spends_no_fix_and_waits_for_you_to_look(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, text: str
) -> None:
    unseen = page_checked(pages="unseen", unseen="The admin page needs a login.")
    _, waiting = looped(
        client,
        claude,
        workflows,
        gearbox,
        PLAIN,
        judged(page_check="needed"),
        unseen,
        SUITE,
        DESCRIBED,
        ends="at_gate",
    )
    assert waiting["gate"]["step_key"] == "look"
    assert shape(waiting, "fix") == [("fix", 1, "skipped")]

    answer(client, waiting["id"], text)
    run = finished(client, waiting["id"])

    if text == "looked":
        assert ready(run), run["merge_verdict"]
    else:
        assert run["merge_verdict"]["reason"] == STOPPED_AT_THE_PAGES
        assert took(run)["suite"] == "skipped"


def test_tidy_ups_alone_are_fixed_without_another_review(
    client: TestClient,
    git: FakeGit,
    claude: Path,
    workflows: Path,
    gearbox: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commits_in(client, git, monkeypatch, "build", "tidy")
    review = judged("clean", finding(1, **TIDY_UP), tidy_ups="some")

    _, run = looped(
        client, claude, workflows, gearbox, PLAIN, review, tidied((1, "fixed")), SUITE, DESCRIBED
    )

    assert ready(run), run["merge_verdict"]
    assert shape(run, "review", "fix", "tidy") == [
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
        ("tidy", None, "succeeded"),
    ]
    assert states(run) == {("review", 1): "fixed"}


def test_what_you_said_in_a_child_run_reaches_the_combined_review_and_its_fix(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict
) -> None:
    installed_in(workflows, "breakdown")
    installed_in(workflows, "implement")
    task = make_task(client, gearbox["id"], "Shift sooner")
    asked = {**implemented("needs_info"), "summary": "Skip the old format? (Yes)"}
    script(
        claude,
        GRILLED,
        SPECCED,
        ONE_CHILD,
        asked,
        implemented(),
        PLAIN,
        FIX_B,
        fixed(),
        B_FIXED,
        SUITE,
        DESCRIBED,
    )
    run = dispatched(client, task["id"], "breakdown")
    approved(client, run["id"])
    joined = settle(client, run["id"], "at_join")
    child = settle(client, joined["children"][0]["run_id"], "asking")
    assert reply(client, child, "Drop the old format for good.").status_code == 200

    done = settle(client, run["id"], "completed")

    assert ready(done), done["merge_verdict"]
    plain, review, fix = [c["stdin"] for c in stand_in_claude.calls(claude)][5:8]
    for prompt in (plain, review, fix):
        assert "Drop the old format for good." in prompt
        assert "In Child Task T-" in prompt
    wait_for_supervisor_to_end(client)
