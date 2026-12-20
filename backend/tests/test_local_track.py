"""An Assessment given by an Attempt on a local Backend is set on the Task, but its Run's
Approval does not pass on: no Follow-on Run begins, and the Run and the Card say it waits for
your Dispatch (ADR-0028, an exception to ADR-0026).
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session, select
from stand_in_ollama import StandInOllama
from test_file_changing_steps import wait_until_called
from test_projects import make_project
from test_tasks import make_task
from test_track_handover import described, runs_of, task_of
from test_track_run import track_run
from track_helpers import pick, set_track
from workflow_helpers import minimal, write_workflow

from cdeck.workflows.models import Attempt, Step

MODEL_STEP = """\
version: 1
projects: [mine]
steps:
  - id: triage
    type: model
    prompt: Triage it.
{backend}    assess:
      when: {{ outcome: [routed, escalate] }}
      kind: kind
      effort: effort
      areas: areas
      reason: why
      overlaps: near
    output:
      type: object
      required: [outcome, kind, effort, areas, why, near]
      properties:
        outcome: {{type: string, enum: [routed, escalate, other]}}
        kind: {{type: string}}
        effort: {{type: string, enum: [trivial, small, large]}}
        areas: {{type: array, items: {{type: string}}}}
        why: {{type: string}}
        near: {{type: array, items: {{type: integer}}}}
"""


def answers(output: dict) -> dict:
    """The model's output for `track=`: what a Task that `pick` routes there is described as."""
    track = output.pop("track", "small")
    return {"outcome": "routed", "why": "It is so.", "near": [], **described(track), **output}


@pytest.fixture
def ollama(claude: Path) -> Iterator[StandInOllama]:
    server = StandInOllama()
    server.start()
    yield server
    server.stop()


def triaging(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, *, local: bool
):
    assert (
        client.post(
            "/api/backends",
            json={"name": "local", "address": ollama.address, "model": "gemma4:e4b"},
        ).status_code
        == 201
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(
        workflows, "triage", MODEL_STEP.format(backend="    backend: local\n" if local else "")
    )
    for file_id in ("trivial", "small", "large"):
        minimal(workflows, file_id, "mine")
    pick(client, project["id"], triage="triage", trivial="trivial", small="small", large="large")
    return make_task(client, project["id"], "Fix it")


def triage_on_local(client: TestClient, task: dict, ollama: StandInOllama, **output: str) -> dict:
    ollama.content = json.dumps(answers(output))
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def test_an_assessment_a_local_attempt_gave_is_stored_but_begins_no_follow_on_run(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)

    ended = triage_on_local(client, task, ollama, track="small", why="One file.")

    assert ended["state"] == "completed"
    now = task_of(client, task)
    assert (now["track"], now["assessment_source"], now["assessment_reason"]) == (
        "small",
        "triage",
        "One file.",
    )
    assert now["assessment_run_id"] == ended["id"]
    assert len(runs_of(client, task)) == 1  # the ending Run only
    assert ended["follow_on"] is None
    assert (ended["track_to"], ended["track_to_reason"]) == ("small", "One file.")
    assert "local Backend" in ended["track_note"]
    assert "▷ Run" in ended["track_note"]
    assert now["track_awaits_dispatch"] is True


def test_dispatching_the_tracks_workflow_by_hand_works_and_ends_the_waiting(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)
    triage_on_local(client, task, ollama, track="small")

    started = track_run(client, task["id"])

    assert started.status_code == 201, started.text
    run = get_run(client, started.json()["id"])
    assert (run["workflow_id"], run["state"]) == ("small", "at_gate")
    assert run["carried_from"] is None
    assert task_of(client, task)["track_awaits_dispatch"] is False


def test_a_move_by_a_local_escalate_still_needs_the_gate_cdeck_adds(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)
    set_track(client, task["id"], "trivial")

    held = triage_on_local(client, task, ollama, track="large", outcome="escalate")

    assert held["state"] == "at_gate"
    assert held["gate"]["track_change"]["to_track"] == "large"
    now = task_of(client, task)
    assert (now["track"], now["effort"]) == ("trivial", "trivial")
    answered = client.post(f"/api/runs/{held['id']}/answer", json={"answer": "go"})
    assert answered.status_code == 200
    follow = get_run(client, get_run(client, held["id"])["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]["answer"]) == ("large", "go")


def test_a_local_escalate_that_keeps_the_track_carries_on(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)
    pick(client, task["project_id"], small="triage")  # the Run is on its Track's Workflow
    set_track(client, task["id"], "small")

    ended = triage_on_local(client, task, ollama, track="small", outcome="escalate")

    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert len(ended["assessment_changes"]) == 1
    assert task_of(client, task)["assessment_source"] == "escalation"


def test_a_track_a_claude_attempt_chose_passes_approval_on_as_usual(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=False)
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(answers({"track": "small"}))],
    )

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert ended["state"] == "completed"
    assert ended["track_note"] is None
    [_, follow] = runs_of(client, task)
    assert get_run(client, follow["id"])["carried_from"]["run_id"] == ended["id"]
    assert task_of(client, task)["track_awaits_dispatch"] is False


def test_your_change_of_the_assessment_ends_the_waiting(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)
    triage_on_local(client, task, ollama, track="small")

    set_track(client, task["id"], "large")

    assert task_of(client, task)["track_awaits_dispatch"] is False


def test_a_claude_attempt_after_a_failed_local_one_still_waits_for_your_dispatch(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=False)
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(answers({"track": "small"}))],
        wait_for=str(gate),
    )
    run = dispatched(client, task["id"], "triage")
    wait_until_called(claude)
    with Session(client.app.state.engine) as db:  # the fallback's earlier, failed local Attempt
        [step] = db.exec(select(Step).where(Step.run_id == run["id"]))
        [claude_attempt] = db.exec(select(Attempt).where(Attempt.step_id == step.id))
        db.add(
            Attempt(
                step_id=step.id,
                number=0,
                state="failed",
                reason="error_result",
                conversation_id="local",
                directory=claude_attempt.directory,
                backend="local",
                limits={},
            )
        )
        db.commit()
    gate.touch()

    ended = finished(client, run["id"])

    assert ended["follow_on"] is None
    assert len(runs_of(client, task)) == 1
    assert task_of(client, task)["track"] == "small"
    assert task_of(client, task)["track_awaits_dispatch"] is True


@pytest.mark.parametrize(
    ("near", "reason"),
    [
        ([12, 34], "One file. Overlaps open #12, #34."),
        ([34, 12, 34, 12], "One file. Overlaps open #34, #12."),
        ([], "One file.  \n"),
    ],
)
def test_overlapping_issues_are_added_to_the_reason_and_nothing_else(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, near, reason
) -> None:
    task = triaging(client, tmp_path, workflows, ollama, local=True)

    ended = triage_on_local(client, task, ollama, track="small", why="One file.  \n", near=near)

    now = task_of(client, task)
    assert (now["track"], now["assessment_reason"]) == ("small", reason)
    assert ended["track_to_reason"] == reason
