"""A Follow-on Run holds the Notes its chain's Runs wrote, and no others (ADR-0059)."""

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from sqlmodel import Session
from test_track_handover import TRIAGE, returns, triaging
from workflow_helpers import write_workflow

from cdeck.board.models import Note
from cdeck.workflows import carry_over_note, follow_on_notes
from cdeck.workflows.models import Run

# A Task step posts a Note, then the Agent step routes the Task.
BRIEFING = TRIAGE.replace(
    "steps:\n",
    "steps:\n  - id: brief\n    type: task\n    note: 'Brief {{ task.title }}.'\n",
    1,
)


def held_notes(client: TestClient, run_id: int) -> list[tuple[str, str]]:
    with Session(client.app.state.engine) as db:
        run = db.get(Run, run_id)
        assert run is not None
        return [(n["author"], n["text"]) for n in run.task_notes or []]


def task_step_notes(client: TestClient, run_id: int) -> list[tuple[str, str]]:
    """The held Notes apart from the Carry-over Note (T-836)."""
    return [n for n in held_notes(client, run_id) if not carry_over_note.is_carry_over(n[1])]


def add_note(client: TestClient, task_id: int, text: str, author: str) -> None:
    response = client.post(
        f"/api/tasks/{task_id}/notes", json={"text": text}, headers={"X-Cdeck-Author": author}
    )
    assert response.status_code == 201, response.text


def test_a_move_without_a_gate_holds_the_notes_the_run_wrote_and_none_added_since(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    add_note(client, task["id"], "Before the Run.", "user")
    returns(claude, "small")
    run = dispatched(client, task["id"], "triage")
    add_note(client, task["id"], "During, by you.", "user")
    add_note(client, task["id"], "During, by an Agent.", "agent")

    ended = finished(client, run["id"])

    assert held_notes(client, run["id"]) == [("user", "Before the Run.")]
    assert held_notes(client, ended["follow_on"]["run_id"]) == [
        ("user", "Before the Run."),
        ("cdeck", "Brief Fix it."),
    ]


def test_a_note_of_a_deleted_run_with_the_same_id_is_not_held(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    with Session(client.app.state.engine) as db:
        ending = db.get(Run, run["id"])
        assert ending is not None
        db.add(
            Note(
                task_id=ending.task_id,
                author="cdeck",
                text="From a deleted Run.",
                run_id=ending.id,
                created_at=ending.created_at - timedelta(days=1),
            )
        )
        db.commit()

        held_texts = [n["text"] for n in follow_on_notes.held_by_follow_on(db, ending)]

    assert "From a deleted Run." not in held_texts
