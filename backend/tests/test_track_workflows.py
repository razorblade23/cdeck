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
from reference_helpers import (
    BRIEF,
    DESCRIBED,
    NOT_RUN,
    SUITE,
    WORKFLOWS,
    a_run_of,
    answer,
    at_a_gate,
    brief,
    fixed,
    implemented,
    installed,
    kinds,
    prompt_of,
    reviewed,
    script,
    took,
)
from run_helpers import approved_text, dispatched, finished, get_run
from test_backends import add as add_backend
from test_projects import make_project
from test_sync import sync
from test_tasks import board, make_task
from test_triage_pipeline import REPO, a_project
from test_web_push import register
from track_helpers import set_track
from workflow_helpers import listed


def steps_of(name: str) -> dict[str, dict]:
    return steps_of_file(WORKFLOWS / f"{name}.yaml")


def steps_of_file(path: Path) -> dict[str, dict]:
    found: dict[str, dict] = {}

    def walk(steps: list[dict]) -> None:
        for step in steps:
            found[step["id"]] = step
            for branch in (step.get("cases") or {}).values():
                walk(branch)
            walk(step.get("otherwise") or [])
            walk(step.get("steps") or [])

    walk(yaml.safe_load(path.read_text())["steps"])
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


def test_no_shipped_workflow_carries_checks_of_one_repository() -> None:
    for path in WORKFLOWS.glob("*.yaml"):
        text = path.read_text()

        assert agent_steps_with_verify(yaml.safe_load(text)) == [], path.name
        assert "UV_CACHE_DIR" not in text, path.name


def with_examples_uncommented(text: str) -> str:
    """The text with each commented `verify:` example made part of the file."""
    return re.sub(
        r"(?m)^( *)# verify:\n(?:\1#   .*\n)+",
        lambda block: re.sub(r"(?m)^( *)# ", r"\1", block[0]),
        text,
    )


@pytest.mark.parametrize(
    ("name", "steps"),
    [
        ("small", ["implement", "fix"]),
        ("trivial", ["implement"]),
        ("implement", ["build"]),
        ("breakdown", ["fix"]),
    ],
)
def test_the_commented_verify_examples_are_valid_once_uncommented(
    client: TestClient, tmp_path: Path, name: str, steps: list[str]
) -> None:
    make_project(client, tmp_path, "cdeck")
    text = with_examples_uncommented((WORKFLOWS / f"{name}.yaml").read_text())

    response = client.post("/api/workflow-check", json={"id": name, "text": text})

    assert response.status_code == 200, response.text
    assert response.json()["error"] is None
    found = agent_steps_with_verify(yaml.safe_load(text))
    assert [s["id"] for s in found] == steps
    for step in found:
        assert step["verify"] == {
            "rounds": 2,
            "commands": [
                {"run": "your-lint-command", "dir": "your-directory"},
                {"run": "your-format-check-command", "dir": "your-directory"},
            ],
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
    script(claude, implemented(), reviewed(), SUITE, DESCRIBED)
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done) == {
        "implement": "succeeded",
        "polish": "succeeded",
        "review": "succeeded",
        "fix": "skipped",  # the review was clean
        "suite": "succeeded",
        "describe": "succeeded",
        "merge": "skipped",  # the Project's switch is off
        "report-merged": "succeeded",
    }
    implement, _review, suite, _describe = stand_in_claude.calls(claude)
    assert "Implement the Task below" in implement["stdin"] + " ".join(implement["argv"])
    assert "full test suite once" in suite["stdin"] + " ".join(suite["argv"])
    assert github.writes == []


# --- the Merge step of trivial and small ------------------------------------------------------


def the_passing_path(name: str) -> list[dict]:
    if name == "trivial":
        return [implemented(), reviewed(), SUITE, DESCRIBED]
    return [brief(), implemented(), reviewed(), SUITE, DESCRIBED]


@pytest.mark.parametrize("name", ["trivial"])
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
    assert took(done)["describe"] == "succeeded"
    assert (took(done)["merge"], took(done)["report-merged"]) == ("succeeded", "succeeded")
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
    assert took(done)["describe"] == "succeeded"
    assert (took(done)["merge"], took(done)["report-merged"]) == ("skipped", "succeeded")
    assert github.writes == []


@pytest.mark.parametrize("name", ["trivial"])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_failed_suite_merges_nothing_and_the_report_says_so(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    results = the_passing_path(name)[:-2] + [{"outcome": "failed", "summary": "It broke."}]
    done = a_run_of(name, client, git, github, tmp_path, workflows, claude, results, allowed=True)

    assert done["state"] == "completed", done
    assert (took(done)["suite"], took(done)["merge"]) == ("succeeded", "skipped")
    assert (took(done)["describe"], took(done)["report-merged"]) == ("skipped", "skipped")
    assert github.writes == []
    message = the_message(push_sender)
    assert "full test suite failed" in message
    assert "Nothing was merged" in message


@pytest.mark.parametrize("name", ["trivial"])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_suite_that_was_not_run_fails_the_run(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    results = the_passing_path(name)[:-2] + [NOT_RUN]
    done = a_run_of(name, client, git, github, tmp_path, workflows, claude, results, allowed=True)

    assert done["state"] == "failed", done
    suite = next(s for s in done["steps"] if s["key"] == "suite")
    assert (suite["state"], suite["failure_reason"]) == ("failed", "fails_on")
    assert not {"describe", "merge", "report-merged"} & set(took(done))
    assert github.writes == []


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


@pytest.mark.parametrize("name", ["trivial"])
def test_nothing_but_a_condition_or_a_notify_step_follows_the_merge_step(name: str) -> None:
    steps = yaml.safe_load((WORKFLOWS / f"{name}.yaml").read_text())["steps"]

    assert [s["type"] for s in steps[-2:]] == ["merge", "notify"]
    # What the Notify step reads must exist on its path: the Merge step has no output to read.
    assert "{{ merge." not in steps[-1]["message"]
    assert [s["id"] for s in steps[-4:-2]] == ["suite", "describe"]
    assert steps[-4]["guard"]["when"] == {"outcome": ["passed"]}  # the suite's Guard


@pytest.mark.parametrize("name", ["trivial", "small", "implement"])
def test_the_agent_that_implements_is_told_not_to_run_the_full_suite(name: str) -> None:
    step = steps_of(name)["build" if name == "implement" else "implement"]

    assert "Never run the repository's full test suite" in step["prompt"]


def test_trivial_runs_no_full_suite_on_work_that_is_not_done(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    script(claude, implemented("blocked"))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert took(done)["suite"] == "skipped"
    assert "Implement blocked" in the_message(push_sender)


def test_trivial_escalating_to_human_ends_the_run_and_sets_the_assessment(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    set_track(client, task["id"], "trivial")
    script(claude, implemented("escalate", kind="human", reason="Needs a decision."))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["suite"] == "skipped"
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
    script(claude, brief(category), implemented(), reviewed(), SUITE, DESCRIBED)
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
    _, call, _review, _suite, _describe = stand_in_claude.calls(claude)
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
        DESCRIBED,
    ]

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "completed", done
    state = took(done)
    assert [state[k] for k in ("review", "suite", "merge")] == ["succeeded"] * 3
    assert [
        (s["key"], s["pass_number"], s["state"]) for s in done["steps"] if s["key"] == "fix"
    ] == [
        ("fix", 1, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    _, review, fix, recheck, _suite, _describe = stand_in_claude.calls(claude)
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
def test_a_review_that_still_says_fix_in_pass_2_fixes_again_and_merges_nothing(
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
        fixed(),
    ]

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "completed", done
    assert (took(done)["suite"], took(done)["merge"]) == ("skipped", "skipped")
    assert took(done)["fix"] == "succeeded"
    # The change from version 1: the fixer runs a second time, and nothing reviews it.
    assert len(stand_in_claude.calls(claude)) == 5
    assert github.writes == []
    message = the_message(push_sender)
    assert "review fix after 2 Passes" in message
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

    assert (took(done)["suite"], took(done)["merge"]) == ("succeeded", "skipped")
    assert github.writes == []
    assert "full test suite failed" in the_message(push_sender)


@pytest.mark.parametrize("pass_number", [1, 2])
def test_a_review_that_needs_info_makes_the_run_asking_with_its_questions(
    pass_number: int,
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
        if pass_number == 1
        else [implemented(), reviewed("fix"), fixed(), asking_review]
    )

    done = a_trivial_run(client, git, github, tmp_path, workflows, claude, results=results)

    assert done["state"] == "asking"
    assert done["asking"]["step_key"] == "review"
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
    for skipped in ("fix", "suite", "merge", "report-merged"):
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


def test_the_review_is_a_read_only_orchestrator_and_its_second_pass_confirms_the_brief() -> None:
    steps = steps_of("trivial")

    for key in ("review",):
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
        assert "{{ polish.pass }}" in step["prompt"]
        assert "confirm that each item of the brief" in step["prompt"]
        assert "{{ fix.summary }}" in step["prompt"]


def test_the_fixer_takes_the_default_model_and_works_from_the_brief_alone() -> None:
    fix = steps_of("trivial")["fix"]

    assert "model" not in fix
    assert fix["limits"] == {"minutes": 60, "usd": 10}
    assert fix.get("changes_files", True) is True
    assert "gate" not in [s["type"] for s in steps_of("trivial").values()]
    assert re.findall(r"{{ *([^}]*?) *}}", fix["prompt"]) == ["parallel_work", "review.brief"]


def test_the_agent_that_implements_is_told_not_to_run_the_review() -> None:
    assert "Do not run `code-review`" in steps_of("trivial")["implement"]["prompt"]


# The review, fix and Guards of small are checked in test_reference_small_v2.py (T-911).


def test_the_small_agent_that_implements_is_told_not_to_run_the_review() -> None:
    assert "Do not run `code-review`" in steps_of("small")["implement"]["prompt"]


SHIPPED = [
    WORKFLOWS,
    Path(__file__).parents[1] / "src" / "cdeck" / "workflows" / "templates",
]


@pytest.mark.parametrize("folder", SHIPPED, ids=["docs", "templates"])
def test_every_shipped_merge_step_has_resolve_with_no_settings(folder: Path) -> None:
    blocks = {
        path.stem: steps_of_file(path)["merge"].get("resolve")
        for path in folder.glob("*.yaml")
        if "merge" in steps_of_file(path)
    }

    assert blocks == {"trivial": {}, "small": {}, "breakdown": {}}
