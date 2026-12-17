"""The reference Workflows of the Tracks, as shipped in `docs/workflows/`: `trivial.yaml` and
`small.yaml` (and the `escalate` outcome of every Track Workflow), checked through the HTTP API with
the stand-in Agent. Triage and Breakdown have their own files.
"""

import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from test_backends import add as add_backend
from test_sync import sync
from test_tasks import board, make_task
from test_track_run import pick, set_track
from test_triage_pipeline import REPO, a_project
from workflow_helpers import listed

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
BRIEF = "## Agent brief\nFix the crash on startup."
SKILLS = ["mattpocock-skills:triage", "mattpocock-skills:implement"]
NOT_ESCALATING = {"track": "large", "reason": "-"}


def installed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, *files: str
) -> tuple[dict, dict]:
    """Project `cdeck` with the shipped `files` installed, all picked for their Tracks, and a Task
    of Issue 1."""
    for name in files:
        shutil.copy(WORKFLOWS / f"{name}.yaml", workflows / f"{name}.yaml")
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
    assert found["track"]["when"] == {field: [ends]}


def test_the_implement_workflow_declares_no_track() -> None:
    assert not any("track" in s for s in steps_of("implement").values())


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
    script(claude, implemented(), SUITE)
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done) == {
        "implement": "succeeded",
        "implemented": "succeeded",
        "suite": "succeeded",
        "report-tested": "succeeded",
        "report": "skipped",
    }
    implement, suite = stand_in_claude.calls(claude)
    assert "Implement the Task below" in implement["stdin"] + " ".join(implement["argv"])
    assert "full test suite once" in suite["stdin"] + " ".join(suite["argv"])
    assert github.writes == []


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


def test_trivial_escalating_to_human_ends_the_run_and_sets_the_track(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial")
    script(claude, implemented("escalate", track="human", reason="Needs a decision."))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["report"] == "skipped"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert (stored["track"], stored["track_reason"]) == ("human", "Needs a decision.")


def test_trivial_escalating_up_is_held_at_a_gate_cdeck_adds(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = installed(client, github, tmp_path, workflows, "trivial", "small")
    set_track(client, task["id"], "trivial")
    script(claude, implemented("escalate", track="small", reason="Touches two modules."))
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    gated = at_a_gate(client, run["id"])

    assert gated["gate"]["track_change"]["to_track"] == "small"
    assert client.get(f"/api/tasks/{task['id']}").json()["track"] == "trivial"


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
    script(claude, brief(category), implemented(), SUITE)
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
    _, call, _suite = stand_in_claude.calls(claude)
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
    script(claude, brief(), implemented("escalate", track="large", reason="Many parts."))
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
