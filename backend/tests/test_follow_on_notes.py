"""A Follow-on Run holds the Notes its chain's Runs wrote, and no others (ADR-0059)."""

from datetime import timedelta
from pathlib import Path

import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session
from test_track_gate import answer, held
from test_track_handover import TRIAGE, described, returns, triaging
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


DESCRIBED_SMALL = described("small")
DESCRIBED_LARGE = described("large")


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


def test_a_move_through_the_gate_holds_the_notes_the_run_wrote(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    run = held(client, task, claude)
    add_note(client, task["id"], "While it waited.", "user")

    assert answer(client, run["id"], "go").status_code == 200

    follow_id = get_run(client, run["id"])["follow_on"]["run_id"]
    assert task_step_notes(client, follow_id) == [("cdeck", "Brief Fix it.")]


def test_the_notes_of_two_runs_in_a_row_add_up(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    write_workflow(workflows, "small", BRIEFING.replace("Brief", "Second"))
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(), stand_in_claude.result(output)]}
            for output in (
                {**DESCRIBED_SMALL, "outcome": "routed", "why": "One file."},
                {**DESCRIBED_LARGE, "outcome": "escalate", "why": "Bigger than it looked."},
            )
        ],
    )
    first = finished(client, dispatched(client, task["id"], "triage")["id"])
    second = finished(client, first["follow_on"]["run_id"])
    add_note(client, task["id"], "Between the Runs.", "user")
    assert answer(client, second["id"], "go").status_code == 200

    third_id = get_run(client, second["id"])["follow_on"]["run_id"]

    assert task_step_notes(client, third_id) == [
        ("cdeck", "Brief Fix it."),
        ("cdeck", "Second Fix it."),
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


def test_a_note_superseded_by_a_note_of_the_chain_is_left_out_even_if_already_held(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    add_note(client, task["id"], "The old brief.", "agent")
    add_note(client, task["id"], "Superseded by an outsider.", "agent")
    add_note(client, task["id"], "Untouched.", "user")
    run = held(client, task, claude)
    add_note(client, task["id"], "Written outside the Run.", "agent")
    ids = {n["text"]: n["id"] for n in client.get(f"/api/tasks/{task['id']}/notes").json()}
    for old, new in (
        ("The old brief.", "Brief Fix it."),
        ("Superseded by an outsider.", "Written outside the Run."),
    ):
        marked = client.patch(
            f"/api/notes/{ids[old]}/mark", json={"superseded_by_note_id": ids[new]}
        )
        assert marked.status_code == 200, marked.text

    assert answer(client, run["id"], "go").status_code == 200

    follow_id = get_run(client, run["id"])["follow_on"]["run_id"]
    assert task_step_notes(client, follow_id) == [
        ("agent", "Superseded by an outsider."),
        ("user", "Untouched."),
        ("cdeck", "Brief Fix it."),
    ]
