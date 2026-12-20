"""The reference Workflows of the Tracks, as shipped in `docs/workflows/`: `trivial.yaml` and
`small.yaml` (and the `escalate` outcome of every Track Workflow), checked through the HTTP API with
the stand-in Agent. Triage and Breakdown have their own files.
"""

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
from run_helpers import approved_text, dispatched, finished, get_run
from test_backends import add as add_backend
from test_sync import sync
from test_tasks import board, make_task
from test_triage_pipeline import REPO, a_project
from test_web_push import register
from track_helpers import pick, set_track
from workflow_helpers import install_unverified, listed
from worktree_helpers import updated

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
BRIEF = "## Agent brief\nFix the crash on startup."
SKILLS = [
    "mattpocock-skills:triage",
    "mattpocock-skills:implement",
    "mattpocock-skills:code-review",
]
NOT_ESCALATING = {"reason": "-"}


def installed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, *files: str
) -> tuple[dict, dict]:
    """Project `cdeck` with the shipped `files` installed, all picked for their Tracks, and a Task
    of Issue 1."""
    for name in files:
        install_unverified(WORKFLOWS / f"{name}.yaml", workflows)
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=True)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    picks = {"triage": "triage", "trivial": "trivial", "small": "small", "large": "breakdown"}
    pick(client, project["id"], **{k: v for k, v in picks.items() if v in files})
    return project, task


def script(claude: Path, *results: dict) -> None:
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )


def brief(category: str = "bug", outcome: str = "done") -> dict:
    return {"outcome": outcome, "category": category, "brief": BRIEF}


def implemented(outcome: str = "done", **more: str) -> dict:
    return {"outcome": outcome, "summary": "Fixed it.", **NOT_ESCALATING, **more}


SUITE = {"outcome": "passed", "summary": "No test failed."}


def reviewed(verdict: str = "clean", **more: str) -> dict:
    """The output of a review or recheck: every field is required."""
    found = {
        "verdict": verdict,
        "brief": "" if verdict == "clean" else "Fix the off-by-one in parse().",
        "judgement": (
            "1. Spec: fix. 2. Standards: reject, tooling enforces it. 3. Spec: defer, other module."
        ),
        "standards": "One nit.",
        "spec": "All met.",
        "questions": "",
    }
    return {**found, **more}


def fixed(outcome: str = "fixed") -> dict:
    return {"outcome": outcome, "summary": "Fixed parse().", "questions": ""}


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


def steps_of(name: str) -> dict[str, dict]:
    found: dict[str, dict] = {}

    def walk(steps: list[dict]) -> None:
        for step in steps:
            found[step["id"]] = step
            for branch in (step.get("cases") or {}).values():
                walk(branch)
            walk(step.get("otherwise") or [])

    walk(yaml.safe_load((WORKFLOWS / f"{name}.yaml").read_text())["steps"])
    return found


@pytest.mark.parametrize(
    ("name", "step", "field", "ends"),
    [
        ("trivial", "implement", "outcome", "escalate"),
        ("small", "implement", "outcome", "escalate"),
        ("breakdown", "grill", "outcome", "escalate"),
        ("breakdown", "review", "verdict", "escalate"),
    ],
)
def test_the_implement_spec_and_review_steps_offer_an_escalate_outcome(
    name: str, step: str, field: str, ends: str
) -> None:
    found = steps_of(name)[step]

    assert ends in found["output"]["properties"][field]["enum"]
    assert found["assess"]["when"] == {field: [ends]}
    assert "track" not in found


def agent_steps_with_verify(value: object) -> list[dict]:
    """Every Step with `verify:` anywhere in a Workflow file's data."""
    if isinstance(value, list):
        return [s for item in value for s in agent_steps_with_verify(item)]
    if not isinstance(value, dict):
        return []
    found = [value] if "verify" in value else []
    return found + [s for item in value.values() for s in agent_steps_with_verify(item)]


def test_the_shipped_workflows_verify_lint_where_an_agent_changes_the_work() -> None:
    lint = {
        "rounds": 2,
        "commands": [
            {"run": "uv run ruff check .", "dir": "backend"},
            {"run": "uv run ruff format --check .", "dir": "backend"},
            {"run": "npm run lint", "dir": "frontend"},
        ],
    }

    found = {
        (path.stem, step["id"]): step["verify"]
        for path in WORKFLOWS.glob("*.yaml")
        for step in agent_steps_with_verify(yaml.safe_load(path.read_text()))
    }

    assert found == {
        key: lint
        for key in [
            ("implement", "build"),
            ("small", "implement"),
            ("small", "fix"),
            ("trivial", "implement"),
            ("breakdown", "fix"),
        ]
    }


def test_the_implement_workflow_declares_no_assessment() -> None:
    assert not any("assess" in s or "track" in s for s in steps_of("implement").values())


def test_every_track_workflow_is_valid_and_usable_for_a_task_of_its_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    names = ("triage", "trivial", "small", "breakdown", "implement")
    _, task = installed(client, github, tmp_path, workflows, *names)

    entries = {e["id"]: e for e in listed(client, task["id"])}

    assert set(entries) == set(names)
    for entry in entries.values():
        assert entry["usable"] is True, entry["unusable_reason"]


@pytest.mark.parametrize("name", ["trivial", "small"])
def test_the_files_that_change_files_are_unusable_where_parallel_sessions_are_off(
    name: str, client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    shutil.copy(WORKFLOWS / f"{name}.yaml", workflows / f"{name}.yaml")
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=False)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "Parallel Sessions" in entry["unusable_reason"]


def test_every_example_is_usable_on_a_local_task(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add_backend(client)  # For triage-local.
    examples = sorted(WORKFLOWS.glob("*.yaml"))
    for path in examples:
        shutil.copy(path, workflows / path.name)
    project = a_project(client, tmp_path, parallel=True)
    task = make_task(client, project["id"], "It crashes")

    entries = listed(client, task["id"])

    assert len(entries) == len(examples)
    assert [e["unusable_reason"] for e in entries if not e["usable"]] == []


def test_trivial_implements_at_once_with_no_gate_and_reports(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    script(claude, implemented(), reviewed(), SUITE)
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done) == {
        "implement": "succeeded",
        "implemented": "succeeded",
        "review": "succeeded",
        "reviewed": "succeeded",
        "suite": "succeeded",
        "tested": "succeeded",
        "merge": "skipped",  # the Project's switch is off
        "report-merged": "succeeded",
        "report-tested": "skipped",
        "report": "skipped",
        "report-unreviewed": "skipped",
        **{k: "skipped" for k in FIX_PATH},
    }
    implement, _review, suite = stand_in_claude.calls(claude)
    assert "Implement the Task below" in implement["stdin"] + " ".join(implement["argv"])
    assert "full test suite once" in suite["stdin"] + " ".join(suite["argv"])
    assert github.writes == []


# --- the Merge step of trivial and small ------------------------------------------------------


FIX_PATH = (
    "fix",
    "recheck",
    "suite-fixed",
    "rechecked",
    "fixed-tested",
    "merge-fixed",
    "report-fixed-merged",
    "report-fixed-tested",
    "report-fixed-left",
)


def kinds(github: FakeGitHub) -> list[str]:
    return [write[0] for write in github.writes]


def a_run_of(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    results: list[dict],
    *,
    allowed: bool,
) -> dict:
    """The Workflow `name` run to its end, scripted to return `results` in turn."""
    git.commits_on_add = True
    github.add_repo(REPO)
    project, task = installed(client, github, tmp_path, workflows, name)
    if allowed:
        updated(client, project["id"], merge_without_you=True)
    script(claude, *results)
    run = dispatched(client, task["id"], name, approved_text("It crashes", "Help."))
    if name == "small":
        at_a_gate(client, run["id"])
        answer(client, run["id"], "go")
    return finished(client, run["id"])


def the_passing_path(name: str) -> list[dict]:
    if name == "trivial":
        return [implemented(), reviewed(), SUITE]
    return [brief(), implemented(), reviewed(), SUITE]


@pytest.mark.parametrize("name", ["trivial", "small"])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_passing_run_merges_with_the_switch_on(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = a_run_of(
        name, client, git, github, tmp_path, workflows, claude, the_passing_path(name), allowed=True
    )

    assert done["state"] == "completed", done
    assert (took(done)["merge"], took(done)["report-merged"]) == ("succeeded", "succeeded")
    assert took(done)["report-tested"] == "skipped"
    assert kinds(github) == ["create_ready_pull_request", "merge"]


@pytest.mark.parametrize("name", ["trivial", "small"])
def test_a_passing_run_skips_the_merge_step_with_the_switch_off(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = a_run_of(
        name,
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        the_passing_path(name),
        allowed=False,
    )

    assert done["state"] == "completed", done
    assert (took(done)["merge"], took(done)["report-merged"]) == ("skipped", "succeeded")
    assert github.writes == []


@pytest.mark.parametrize("name", ["trivial", "small"])
@pytest.mark.parametrize("suite", ["failed", "not_run"])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_suite_that_did_not_pass_merges_nothing_and_the_report_says_so(
    name: str,
    suite: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    results = the_passing_path(name)[:-1] + [{"outcome": suite, "summary": "It broke."}]
    done = a_run_of(name, client, git, github, tmp_path, workflows, claude, results, allowed=True)

    assert done["state"] == "completed", done
    assert (took(done)["merge"], took(done)["report-tested"]) == ("skipped", "succeeded")
    assert took(done)["report-merged"] == "skipped"
    assert github.writes == []
    message = the_message(push_sender)
    assert f"full test suite {suite}" in message
    assert "Nothing was merged" in message


@pytest.mark.parametrize("outcome", ["blocked", "escalate"])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_work_that_is_not_done_never_reaches_the_merge_step(
    outcome: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = a_run_of(
        "trivial",
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        [implemented(outcome)],
        allowed=True,
    )

    assert took(done).get("merge", "skipped") == "skipped"
    assert github.writes == []


@pytest.mark.parametrize("name", ["trivial", "small"])
def test_nothing_but_a_condition_or_a_notify_step_follows_the_merge_step(name: str) -> None:
    steps = steps_of(name)
    [tested] = [s for s in steps.values() if s["id"] == "tested"]

    assert [s["type"] for s in tested["cases"]["passed"]] == ["merge", "notify"]
    assert [s["type"] for s in tested["otherwise"]] == ["notify"]
    assert tested["value"] == "suite.outcome"
    # What the Notify steps read must exist on their path: the Merge step has no output to read.
    assert "{{ merge." not in tested["cases"]["passed"][1]["message"]


@pytest.mark.parametrize("name", ["trivial", "small", "implement"])
def test_the_agent_that_implements_is_told_not_to_run_the_full_suite(name: str) -> None:
    step = steps_of(name)["build" if name == "implement" else "implement"]

    assert "Never run the repository's full test suite" in step["prompt"]


def test_trivial_runs_no_full_suite_on_work_that_is_not_done(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    script(claude, implemented("blocked"))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert (took(done)["suite"], took(done)["report"]) == ("skipped", "succeeded")


def test_trivial_escalating_to_human_ends_the_run_and_sets_the_assessment(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    set_track(client, task["id"], "trivial")
    script(claude, implemented("escalate", kind="human", reason="Needs a decision."))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["report"] == "skipped"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert (stored["track"], stored["assessment_reason"]) == ("human", "Needs a decision.")
    assert (stored["kind"], stored["effort"]) == ("human", "trivial")


def test_trivial_escalating_up_is_held_at_a_gate_cdeck_adds(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial", "small")
    set_track(client, task["id"], "trivial")
    script(claude, implemented("escalate", effort="small", reason="Touches two modules."))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["track_change"]["to_track"] == "small"
    now = client.get(f"/api/tasks/{task['id']}").json()
    assert (now["effort"], now["track"]) == ("trivial", "trivial")
    answer(client, run["id"], "go")
    follow = get_run(client, get_run(client, run["id"])["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]["answer"]) == ("small", "go")


def test_small_waits_at_a_gate_having_written_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "small")
    script(claude, brief())
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))

    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["step_key"] == "approve"
    assert gated["gate"]["answers"] == ["go", "no"]
    assert github.writes == []
    assert len(stand_in_claude.calls(claude)) == 1


@pytest.mark.parametrize("category", ["bug", "enhancement"])
def test_go_labels_notes_the_brief_then_implements_with_the_brief_in_the_worktree(
    category: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "small")
    script(claude, brief(category), implemented(), reviewed(), SUITE)
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))
    at_a_gate(client, run["id"])

    answer(client, run["id"], "go")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)[f"label-{category}-ready"] == "succeeded"
    assert took(done)["post-brief"] == "succeeded"
    assert took(done)["implement"] == "succeeded"
    stored_labels = client.get(f"/api/tasks/{task['id']}").json()["labels"]
    assert {(x["name"], x["origin"]) for x in stored_labels} == {
        (category, "cdeck"),
        ("ready-for-agent", "cdeck"),
    }
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["author"], note["text"]) == ("cdeck", BRIEF)
    assert github.writes == []
    _, call, _review, _suite = stand_in_claude.calls(claude)
    prompt = call["stdin"] + " ".join(call["argv"])
    assert "{{" not in prompt
    assert BRIEF in prompt
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert Path(call["cwd"]).resolve() == Path(stored["worktree_path"]).resolve()


def test_no_writes_nothing_runs_no_implement_and_completes(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "small")
    script(claude, brief())
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))
    at_a_gate(client, run["id"])

    answer(client, run["id"], "no")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["implement"] == "skipped"
    assert github.writes == []
    assert len(stand_in_claude.calls(claude)) == 1


def test_a_brief_that_asks_questions_asks_you_first(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "small")
    script(claude, brief(outcome="needs_info"))
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))

    asking = finished(client, run["id"])

    assert asking["state"] == "asking"
    assert asking["asking"]["step_key"] == "brief"
    assert github.writes == []


def test_small_escalating_up_to_large_is_held_at_a_gate_cdeck_adds(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "small", "breakdown", "implement")
    set_track(client, task["id"], "small")
    script(claude, brief(), implemented("escalate", effort="large", reason="Many parts."))
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))
    at_a_gate(client, run["id"])
    answer(client, run["id"], "go")

    deadline = time.monotonic() + 20
    while get_run(client, run["id"])["gate"] is None or (
        get_run(client, run["id"])["gate"]["step_key"] == "approve"
    ):
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.05)

    gated = get_run(client, run["id"])
    assert gated["state"] == "at_gate"
    assert gated["gate"]["track_change"]["to_track"] == "large"


def test_the_implement_workflow_has_no_merge_step() -> None:
    # It runs no checks, and as a Child Run's Workflow its step would always be Skipped.
    assert "merge" not in [s["type"] for s in steps_of("implement").values()]


# --- the review, fix and recheck of trivial (ADR-0045) ------------------------------------------


def prompt_of(call: dict) -> str:
    return call["stdin"] + " ".join(call["argv"])


def a_trivial_run(*args, results: list[dict], allowed: bool = True) -> dict:
    client, git, github, tmp_path, workflows, claude = args
    return a_run_of(
        "trivial", client, git, github, tmp_path, workflows, claude, results, allowed=allowed
    )


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_fix_review_fixes_on_the_brief_alone_rechecks_runs_the_suite_and_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    brief_text = "Fix the off-by-one in parse()."
    results = [
        implemented(),
        reviewed("fix", brief=brief_text),
        fixed(),
        reviewed("clean"),
        SUITE,
    ]

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "completed", done
    state = took(done)
    assert [state[k] for k in ("review", "fix", "recheck", "suite-fixed", "merge-fixed")] == [
        "succeeded"
    ] * 5
    assert (state["suite"], state["merge"]) == ("skipped", "skipped")
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    _, review, fix, recheck, _suite = stand_in_claude.calls(claude)
    assert brief_text in prompt_of(fix)
    assert "{{" not in prompt_of(fix)
    # Nothing else of the review reaches the fixer.
    assert "One nit." not in prompt_of(fix)
    assert "reject, tooling enforces it" not in prompt_of(fix)
    assert brief_text in prompt_of(recheck)
    assert "Fixed parse()." in prompt_of(recheck)
    assert "code-review" in prompt_of(review)
    message = the_message(push_sender)
    assert "full test suite passed" in message
    assert "reject, tooling" not in message  # free Agent output is left to the Run page


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_recheck_that_still_says_fix_merges_nothing_and_the_report_says_what_is_left(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    results = [
        implemented(),
        reviewed("fix"),
        fixed("partial"),
        reviewed("fix", brief="The second item is still wrong."),
        SUITE,
    ]

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "completed", done
    assert took(done)["report-fixed-left"] == "succeeded"
    assert (took(done)["merge-fixed"], took(done)["fix"]) == ("skipped", "succeeded")
    assert len(stand_in_claude.calls(claude)) == 5  # no second fix
    assert github.writes == []
    message = the_message(push_sender)
    assert "recheck fix" in message
    assert "The second item" not in message
    assert "Nothing was merged" in message


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_failed_suite_after_a_fix_merges_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    results = [
        implemented(),
        reviewed("fix"),
        fixed(),
        reviewed(),
        {"outcome": "failed", "summary": "test_parse failed."},
    ]

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert took(done)["report-fixed-tested"] == "succeeded"
    assert github.writes == []
    assert "full test suite failed" in the_message(push_sender)


@pytest.mark.parametrize("step", ["review", "recheck"])
def test_a_review_that_needs_info_makes_the_run_asking_with_its_questions(
    step: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asking_review = reviewed("needs_info", questions="Is 0 valid? Recommended: yes.")
    results = (
        [implemented(), asking_review]
        if step == "review"
        else [implemented(), reviewed("fix"), fixed(), asking_review]
    )

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "asking"
    assert done["asking"]["step_key"] == step
    assert "Is 0 valid?" in json.dumps(done["asking"])
    assert github.writes == []


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_carrying_on_without_answering_a_review_fixes_and_merges_nothing_and_says_what_waits(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    questions = "Is 0 valid? Recommended: yes."
    asking = a_trivial_run(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        results=[implemented(), reviewed("needs_info", questions=questions)],
    )
    assert asking["state"] == "asking"

    response = client.post(
        f"/api/runs/{asking['id']}/asking",
        json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert response.status_code == 200, response.text
    done = finished(client, asking["id"])

    assert done["state"] == "completed"
    steps = took(done)
    assert steps["review"] == "succeeded"
    assert steps["report-unreviewed"] == "succeeded"
    for skipped in ("fix", "recheck", "suite", "merge", "report-merged"):
        assert steps.get(skipped, "skipped") == "skipped"
    message = the_message(push_sender)
    assert "waits on your decisions" in message
    assert questions not in message
    assert "Session" in message
    assert github.writes == []


def test_a_fix_that_needs_info_makes_the_run_asking(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asking = {"outcome": "needs_info", "summary": "-", "questions": "Which one? Recommended: A."}

    done = a_trivial_run(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        results=[implemented(), reviewed("fix"), asking],
    )

    assert done["state"] == "asking"
    assert done["asking"]["step_key"] == "fix"


def test_the_review_and_the_recheck_are_the_same_read_only_orchestrator() -> None:
    steps = steps_of("trivial")

    for key in ("review", "recheck"):
        step = steps[key]
        assert step["skill"] == "mattpocock-skills:code-review"
        assert step["changes_files"] is False
        assert step["model"] == "opus"
        assert step["limits"] == {"minutes": 30, "usd": 5}
        assert step["grants"] == ["python"]
        assert "assess" not in step  # a finding never escalates the Assessment
        required = set(step["output"]["required"])
        assert required == {"verdict", "brief", "judgement", "standards", "spec", "questions"}
        assert step["output"]["properties"]["verdict"]["enum"] == ["clean", "fix", "needs_info"]
        assert step["ask"]["when"] == {"verdict": ["needs_info"]}
        assert "Sonnet" in step["prompt"] and "Opus" in step["prompt"]
        assert "issue tracker" in step["prompt"]
        assert "merge-base" in step["prompt"]


def test_the_fixer_takes_the_default_model_and_works_from_the_brief_alone() -> None:
    fix = steps_of("trivial")["fix"]

    assert "model" not in fix
    assert fix["limits"] == {"minutes": 60, "usd": 10}
    assert fix.get("changes_files", True) is True
    assert "gate" not in [s["type"] for s in steps_of("trivial").values()]
    assert re.findall(r"{{ *([^}]*?) *}}", fix["prompt"]) == ["review.brief"]


def test_the_agent_that_implements_is_told_not_to_run_the_review() -> None:
    assert "Do not run `code-review`" in steps_of("trivial")["implement"]["prompt"]


# --- the review, fix and recheck of small (T-686): checked against the Task and the brief ------


def a_small_run(*args, results: list[dict], allowed: bool = True) -> dict:
    client, git, github, tmp_path, workflows, claude = args
    return a_run_of(
        "small", client, git, github, tmp_path, workflows, claude, results, allowed=allowed
    )


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_small_review_is_given_the_task_and_the_brief_and_a_clean_one_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    done = a_small_run(
        client, git, github, tmp_path, workflows, claude, results=the_passing_path("small")
    )

    assert done["state"] == "completed", done
    state = took(done)
    assert (state["review"], state["suite"], state["merge"]) == ("succeeded",) * 3
    assert all(state[k] == "skipped" for k in FIX_PATH)
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    _, implement, review, _suite = stand_in_claude.calls(claude)
    assert "code-review" in prompt_of(review)
    assert "It crashes" in prompt_of(review)
    assert BRIEF in prompt_of(review)
    assert "{{" not in prompt_of(review)
    assert "Do not run `code-review`" in prompt_of(implement)


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_small_fix_review_fixes_on_the_brief_rechecks_against_the_same_spec_and_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    fix_brief = "Fix the off-by-one in parse()."
    results = [
        brief(),
        implemented(),
        reviewed("fix", brief=fix_brief),
        fixed(),
        reviewed("clean"),
        SUITE,
    ]

    done = a_small_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "completed", done
    assert took(done)["merge-fixed"] == "succeeded"
    assert (took(done)["suite"], took(done)["merge"]) == ("skipped", "skipped")
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    _, _implement, _review, fix, recheck, _suite = stand_in_claude.calls(claude)
    assert fix_brief in prompt_of(fix)
    assert BRIEF not in prompt_of(fix)
    assert fix_brief in prompt_of(recheck)
    assert BRIEF in prompt_of(recheck)
    assert "It crashes" in prompt_of(recheck)
    message = the_message(push_sender)
    assert "full test suite passed" in message
    assert "reject, tooling" not in message


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_small_recheck_that_still_says_fix_merges_nothing_and_says_what_is_left(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    results = [
        brief(),
        implemented(),
        reviewed("fix"),
        fixed("partial"),
        reviewed("fix", brief="The second item is still wrong."),
        SUITE,
    ]

    done = a_small_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert took(done)["report-fixed-left"] == "succeeded"
    assert took(done)["merge-fixed"] == "skipped"
    assert github.writes == []
    assert "recheck fix" in the_message(push_sender)


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_small_failed_suite_after_a_clean_review_merges_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    results = [brief(), implemented(), reviewed(), {"outcome": "failed", "summary": "Broke."}]

    done = a_small_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert took(done)["report-tested"] == "succeeded"
    assert github.writes == []


def test_small_review_that_needs_info_makes_the_run_asking(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asking = reviewed("needs_info", questions="Is 0 valid? Recommended: yes.")

    done = a_small_run(
        client, git, github, tmp_path, workflows, claude, results=[brief(), implemented(), asking]
    )

    assert done["state"] == "asking"
    assert done["asking"]["step_key"] == "review"
    assert "Is 0 valid?" in json.dumps(done["asking"])


def test_small_review_and_recheck_match_the_trivial_ones_and_take_the_brief_as_well() -> None:
    small, trivial = steps_of("small"), steps_of("trivial")

    for key in ("review", "recheck"):
        step = small[key]
        assert step["skill"] == "mattpocock-skills:code-review"
        assert step["changes_files"] is False
        assert step["limits"] == {"minutes": 30, "usd": 5}
        assert step["output"] == trivial[key]["output"]
        assert step["ask"] == trivial[key]["ask"]
        assert re.findall(r"{{ *([^}]*?) *}}", step["prompt"]).count("brief.brief") >= 1
        assert "task" in re.findall(r"{{ *([^}]*?) *}}", step["prompt"])
    assert re.findall(r"{{ *([^}]*?) *}}", small["fix"]["prompt"]) == ["review.brief"]


def test_the_small_agent_that_implements_is_told_not_to_run_the_review() -> None:
    assert "Do not run `code-review`" in steps_of("small")["implement"]["prompt"]
