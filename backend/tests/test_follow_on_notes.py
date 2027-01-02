"""A Follow-on Run holds the Notes its chain's Runs wrote, and no others (ADR-0059)."""

from datetime import timedelta
from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, retry_run
from sqlmodel import Session
from test_track_gate import answer, held
from test_track_handover import TRIAGE, described, returns, triaging
from workflow_helpers import write_workflow

from cdeck.board.attached_paths import with_file
from cdeck.board.models import Note, utcnow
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


def test_a_note_the_run_wrote_before_a_retry_is_held_once(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    failure = stand_in_claude.result(None, subtype="error_during_execution", is_error=True)
    routed = stand_in_claude.result({**DESCRIBED_SMALL, "outcome": "routed", "why": "One file."})
    stand_in_claude.script(
        claude,
        sequence=[{"lines": [stand_in_claude.init(), end]} for end in (failure, routed)],
    )
    failed = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert failed["state"] == "failed", failed
    add_note(client, task["id"], "Before the Retry.", "user")

    retried = retry_run(client, failed["id"])
    assert retried.status_code == 200, retried.text
    ended = finished(client, failed["id"])

    assert task_step_notes(client, ended["follow_on"]["run_id"]) == [
        ("cdeck", "Brief Fix it."),
        ("user", "Before the Retry."),
    ]


HELD = {"id": 900, "author": "cdeck", "text": "Held."}


@pytest.mark.parametrize(
    ("held_entry", "now", "shown"),
    [
        # Marked from outside the chain when the Retry held it: the Run wrote it, so it is current.
        ({**HELD, "superseded_by": "Note 5"}, {}, ["Held."]),
        # You edited it, or added a file to it, since: what was approved stays.
        (HELD, {"text": "Edited.", "edited_at": utcnow()}, ["Held."]),
        (HELD, {"text": with_file("Held.", "/files/shot.png")}, ["Held."]),
        # Deleted, and its number given to a Note the Run wrote later: both are held.
        (HELD, {"text": "Another."}, ["Held.", "Another."]),
        ({**HELD, "author": "user"}, {}, ["Held.", "Held."]),
        # Held before Notes were held with their number: it matches nothing.
        ({"author": "cdeck", "text": "Held."}, {}, ["Held.", "Held."]),
    ],
)
def test_a_held_note_is_the_one_the_run_wrote_only_by_more_than_its_number(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    held_entry: dict[str, object],
    now: dict[str, object],
    shown: list[str],
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    with Session(client.app.state.engine) as db:
        ending = db.get(Run, run["id"])
        assert ending is not None
        ending.task_notes = [held_entry]
        written = {"author": "cdeck", "text": "Held.", **now}
        db.add(Note(id=900, task_id=ending.task_id, run_id=ending.id, **written))
        db.commit()

        notes = follow_on_notes.held_by_follow_on(db, ending)

    assert [(n["text"], n.get("superseded_by")) for n in notes] == [(text, None) for text in shown]


def test_a_note_edited_since_it_was_held_is_left_out_once_the_chain_supersedes_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    with Session(client.app.state.engine) as db:
        ending = db.get(Run, run["id"])
        assert ending is not None
        ending.task_notes = [HELD]
        ids = {"task_id": ending.task_id, "author": "cdeck", "run_id": ending.id}
        db.add(Note(id=901, text="Newer.", **ids))
        db.add(Note(id=900, text="Edited.", edited_at=utcnow(), superseded_by_note_id=901, **ids))
        db.commit()

        held_texts = [n["text"] for n in follow_on_notes.held_by_follow_on(db, ending)]

    assert held_texts == ["Newer."]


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


def test_a_note_the_run_wrote_is_held_as_current_though_marked_since_the_run_wrote_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    run = held(client, task, claude)
    [brief] = client.get(f"/api/tasks/{task['id']}/notes").json()
    added = client.post(
        f"/api/tasks/{task['id']}/notes", json={"text": "Note X.", "supersedes": [brief["id"]]}
    )
    assert added.status_code == 201, added.text

    assert answer(client, run["id"], "go").status_code == 200

    follow_id = get_run(client, run["id"])["follow_on"]["run_id"]
    with Session(client.app.state.engine) as db:
        follow = db.get(Run, follow_id)
        assert follow is not None
        shown = {n["text"]: n["superseded_by"] for n in follow.task_notes or []}
    assert shown["Brief Fix it."] is None
    assert "Note X." not in shown


@pytest.mark.parametrize(
    ("age", "text", "kept"),
    [
        # Deleted, and its number given to a Note written since the Run began: the held one stays.
        (timedelta(seconds=1), "Another Note with the same number.", True),
        # Older than the Run: the same Note, whatever you have edited of it since.
        (timedelta(days=-1), "Held, and edited since.", False),
        # Added after the Run began, and held by a Retry or an Accept.
        (timedelta(seconds=1), "Held.", False),
    ],
)
def test_a_held_note_is_dropped_only_if_the_chain_superseded_that_note_and_not_its_number(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    age: timedelta,
    text: str,
    kept: bool,
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", BRIEFING)
    run = held(client, task, claude)
    [brief] = client.get(f"/api/tasks/{task['id']}/notes").json()
    with Session(client.app.state.engine) as db:
        ending = db.get(Run, run["id"])
        assert ending is not None
        ending.task_notes = [{"id": 900, "author": "agent", "text": "Held."}]
        db.add(
            Note(
                id=900,
                task_id=ending.task_id,
                author="agent",
                text=text,
                created_at=ending.created_at + age,
                superseded_by_note_id=brief["id"],
            )
        )
        db.commit()

        held_texts = [n["text"] for n in follow_on_notes.held_by_follow_on(db, ending)]

    assert ("Held." in held_texts) is kept
