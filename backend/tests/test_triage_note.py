"""`assess.note` (ADR-0089): what a Step that assesses understood about the Task is written on it
as a Note of the Category `triage`, by cdeck, once per Step of a Run.
"""

from pathlib import Path

import stand_in_claude
import yaml
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, retry_run
from sqlmodel import Session, select
from test_follow_on_notes import held_notes
from test_track_handover import TRIAGE, described, runs_of, triaging
from track_helpers import add_kinds, pick, set_track
from workflow_helpers import write_workflow

from cdeck.workflows.models import Attempt, Run, Step

NOTING = TRIAGE.replace("      reason: why\n", "      reason: why\n      note: found\n").replace(
    "        why: {type: string}\n", "        why: {type: string}\n        found: {type: string}\n"
)

# A triaged Task's step, which revises nothing that moves it (an Escalate on the same Track).
WORK = """\
version: 1
projects: [mine]
steps:
  - id: work
    type: agent
    changes_files: false
    prompt: Work on it.
    assess:
      when: { outcome: [escalate] }
      effort: effort
      reason: why
      note: found
    output:
      type: object
      required: [outcome, why]
      properties:
        outcome: {type: string, enum: [done, escalate]}
        effort: {type: string, enum: [trivial, small, large]}
        why: {type: string}
        found: {type: string}
  - id: tell
    type: notify
    message: later
"""


def assessed(found: str, **output: object) -> dict:
    return {"outcome": "routed", **described("small"), "why": "Because.", "found": found, **output}


def says(claude: Path, *outputs: dict) -> None:
    """The Agent returns these in turn, and the last from then on."""
    sequence = [{"lines": [stand_in_claude.init(), stand_in_claude.result(o)]} for o in outputs]
    stand_in_claude.script(claude, sequence=sequence)


def escalating(found: str, effort: str = "small", **output: object) -> dict:
    return {"outcome": "escalate", "effort": effort, "why": "Seen.", "found": found, **output}


def triage(client: TestClient, task: dict) -> dict:
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def noting(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", NOTING)
    return project, task


def working(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    _, task = noting(client, tmp_path, workflows)
    write_workflow(workflows, "work", WORK)
    set_track(client, task["id"], "small")
    return task


def notes_of(client: TestClient, task: dict) -> list[dict]:
    return client.get(f"/api/tasks/{task['id']}/notes").json()


def triage_notes(client: TestClient, task: dict) -> list[str]:
    return [n["text"] for n in notes_of(client, task) if n["category"] == "triage"]


def add_note(client: TestClient, task: dict, text: str, category: str, author: str) -> None:
    response = client.post(
        f"/api/tasks/{task['id']}/notes",
        json={"text": text, "category": category},
        headers={"X-Cdeck-Author": "agent"} if author == "agent" else {},
    )
    assert response.status_code == 201, response.text


def superseded(client: TestClient, task: dict) -> dict[str, bool]:
    return {n["text"]: n["superseded"] is not None for n in notes_of(client, task)}


def test_the_note_is_written_by_cdeck_with_the_run_and_the_follow_on_run_holds_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # A Project unlike cdeck: a book, with a Kind and an Area of its own and no Kind for bugs.
    project, task = noting(client, tmp_path, workflows)
    add_kinds(client, project["id"], translate="Into another language.")
    glossary = {"areas": [{"name": "glossary", "description": "The terms of the book."}]}
    assert client.patch(f"/api/projects/{project['id']}", json=glossary).status_code == 200
    pick(client, project["id"], translate="small")
    says(claude, assessed("Chapter 3.", kind="translate", areas=["glossary"]))

    run = triage(client, task)

    assert run["state"] == "completed", run["steps"]
    [note] = notes_of(client, task)
    assert (note["author"], note["category"], note["text"], note["run_id"]) == (
        "cdeck",
        "triage",
        "Chapter 3.",
        run["id"],
    )
    [_, follow] = runs_of(client, task)
    assert ("cdeck", "Chapter 3.") in held_notes(client, follow["id"])


def test_a_second_triage_supersedes_the_earlier_triage_notes_but_never_yours(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = noting(client, tmp_path, workflows)
    add_note(client, task, "agent's", "triage", "agent")
    add_note(client, task, "yours", "triage", "user")
    add_note(client, task, "research", "research", "agent")
    says(claude, assessed("first"))
    triage(client, task)
    for run in runs_of(client, task)[1:]:
        finished(client, run["id"])
        assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    assert client.delete(f"/api/tasks/{task['id']}/assessment").status_code == 200
    says(claude, assessed("second"))

    triage(client, task)

    assert superseded(client, task) == {
        "agent's": True,
        "yours": False,
        "research": False,
        "first": True,
        "second": False,
    }


def test_an_empty_note_writes_none_and_marks_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = noting(client, tmp_path, workflows)
    add_note(client, task, "agent's", "triage", "agent")
    says(claude, assessed("  \n "))

    assert triage(client, task)["state"] == "completed"

    assert superseded(client, task) == {"agent's": False}


def test_no_note_is_written_where_nothing_is_assessed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = noting(client, tmp_path, workflows)
    says(claude, assessed("asking", outcome="needs_info"))
    asked = triage(client, task)
    assert asked["state"] == "asking"
    assert notes_of(client, task) == []
    client.post(f"/api/runs/{asked['id']}/cancel")
    says(claude, assessed("unassessed", outcome="other"))

    finished(client, dispatched(client, task["id"], "triage")["id"])

    assert notes_of(client, task) == []


def test_an_escalate_that_waits_at_its_gate_has_written_its_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = working(client, tmp_path, workflows)
    says(claude, escalating("Bigger.", effort="large"))

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "at_gate"
    assert triage_notes(client, task) == ["Bigger."]


def test_a_step_carried_out_again_after_a_restart_writes_no_second_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = working(client, tmp_path, workflows)
    write_workflow(workflows, "work", WORK.split("  - id: tell\n")[0])
    says(claude, escalating("first"))
    run = finished(client, dispatched(client, task["id"], "work")["id"])
    assert triage_notes(client, task) == ["first"]
    # A restart caught the Run after it wrote: the Attempt is settled again from its record.
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run["id"], Step.key == "work")).one()
        attempt = db.exec(select(Attempt).where(Attempt.step_id == step.id)).one()
        step.state, step.finished_at = "running", None
        attempt.state, attempt.finished_at = "running", None
        db.get(Run, run["id"]).state = "running"
        db.commit()

    again = finished(client, run["id"])

    assert again["state"] == "completed"
    assert len(again["assessment_changes"]) == 2  # the output was carried on from again
    assert triage_notes(client, task) == ["first"]


def test_a_later_pass_and_a_retry_write_no_second_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = working(client, tmp_path, workflows)
    [work, _] = yaml.safe_load(WORK)["steps"]
    work["assess"]["when"]["outcome"] = ["escalate", "done"]
    work["output"]["properties"]["outcome"]["enum"].append("stuck")
    work["fails_on"] = {"outcome": ["stuck"]}
    repeat = {
        "id": "again",
        "type": "repeat",
        "max": 2,
        "until": {"value": "work.outcome", "in": ["done"]},
        "steps": [work],
    }
    document = {"version": 2, "projects": ["mine"], "steps": [repeat]}
    write_workflow(workflows, "work", yaml.safe_dump(document))
    says(
        claude,
        escalating("pass 1"),
        escalating("pass 2", outcome="stuck"),
        escalating("retried", outcome="done"),
    )
    failed = finished(client, dispatched(client, task["id"], "work")["id"])
    assert failed["state"] == "failed", failed

    assert retry_run(client, failed["id"]).status_code == 200

    assert finished(client, failed["id"])["state"] == "completed"
    assert triage_notes(client, task) == ["pass 1"]
