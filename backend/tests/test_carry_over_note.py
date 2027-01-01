"""A Run that sets the Assessment writes a Carry-over Note, which the Follow-on Run holds
(ADR-0059).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session, select
from test_asking import reply
from test_follow_on_notes import held_notes
from test_track_gate import answer as answer_gate
from test_track_gate import held
from test_track_handover import described, returns, triaging
from track_helpers import set_track
from workflow_helpers import write_workflow

from cdeck.board.models import Note
from cdeck.workflows import carry_over_note, records
from cdeck.workflows.models import Attempt, Run, Step


def outputs(claude: Path, *results: dict) -> None:
    stand_in_claude.script(
        claude,
        sequence=[{"lines": [stand_in_claude.init(), stand_in_claude.result(r)]} for r in results],
    )


def carry_over(client: TestClient, run_id: int) -> list[str]:
    """The texts of the cdeck Notes the Run held that open as a Carry-over Note."""
    return [
        text
        for author, text in held_notes(client, run_id)
        if author == "cdeck" and carry_over_note.is_carry_over(text)
    ]


def test_a_triage_that_asked_nothing_writes_no_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert held_notes(client, ended["follow_on"]["run_id"]) == []


def test_triage_that_asked_writes_a_note_for_the_first_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("small"), "why": "Version 2, one file."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert run["state"] == "asking"
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    ended = finished(client, run["id"])

    [text] = carry_over(client, ended["follow_on"]["run_id"])
    written = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert [n["category"] for n in written if n["text"] == text] == ["carry-over"]

    assert text == (
        "Answered while this Task was triaged as small. Treat these as settled: don't ask them "
        "again. Ask only about what's new, or name the Answer you're revisiting and why.\n\n"
        "Reason for the change: Version 2, one file.\n\n"
        "Asked (step triage): Which version?\n"
        "Answered: Version 2."
    )


def test_go_with_recommended_appears_as_given(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("small"), "why": "Done."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "recommended").status_code == 200
    ended = finished(client, run["id"])

    [text] = carry_over(client, ended["follow_on"]["run_id"])

    assert "Answered: Go with recommended" in text


def test_a_round_carried_on_without_an_answer_is_left_out(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "trivial")
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "needs_info", **described("small"), "why": "Which OS?"},
        {"outcome": "routed", **described("small"), "why": "Done."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    run = finished(client, run["id"])
    assert run["state"] == "asking"
    assert reply(client, run, "carry_on").status_code == 200
    ended = finished(client, run["id"])

    with Session(client.app.state.engine) as db:
        found = carry_over_note.entries(db, db.get(Run, ended["id"]))

    assert found == ["Asked (step triage): Which version?\nAnswered: Version 2."]


def test_an_escalate_writes_a_note_with_the_reason_and_the_assessment_before_and_after(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    assert answer_gate(client, run["id"], "go").status_code == 200

    follow_id = get_run(client, run["id"])["follow_on"]["run_id"]
    [text] = carry_over(client, follow_id)
    assert text == (
        "Answered before this Task moved from trivial to large. Treat these as settled: don't "
        "ask them again. Ask only about what's new, or name the Answer you're revisiting and "
        "why.\n\nReason for the change: Bigger than it looked.\n\n"
        "Assessment before: Kind technical, Effort trivial, Areas none\n"
        "Assessment after: Kind technical, Effort large, Areas none"
    )


def test_the_note_at_the_go_gate_is_included(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    response = client.post(
        f"/api/runs/{run['id']}/answer", json={"answer": "go", "note": "Mind the API."}
    )
    assert response.status_code == 200

    [text] = carry_over(client, get_run(client, run["id"])["follow_on"]["run_id"])
    assert text.endswith("Note at Gate cdeck:track (go): Mind the API.")


def test_no_at_the_escalate_gate_writes_no_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    response = client.post(
        f"/api/runs/{run['id']}/answer", json={"answer": "no", "note": "Keep it small."}
    )
    assert response.status_code == 200

    assert get_run(client, run["id"])["follow_on"] is None
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(Note).where(Note.author == "cdeck"))) == []


def test_each_run_of_a_chain_adds_its_own_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "small", (workflows / "triage.yaml").read_text())
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("small"), "why": "One file."},
        {"outcome": "escalate", **described("large"), "why": "Bigger than it looked."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    first = finished(client, run["id"])
    second = finished(client, first["follow_on"]["run_id"])
    assert answer_gate(client, second["id"], "go").status_code == 200

    third_id = get_run(client, second["id"])["follow_on"]["run_id"]

    [triaged, moved] = carry_over(client, third_id)
    assert triaged.startswith("Answered while this Task was triaged as small")
    assert moved.startswith("Answered before this Task moved from small to large")
    assert "Which version?" in triaged
    assert "Which version?" not in moved


def test_a_move_down_writes_a_note_with_the_moved_opening(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "large")
    returns(claude, "small", "Smaller than it looked.", outcome="escalate")
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert answer_gate(client, run["id"], "go").status_code == 200

    [text] = carry_over(client, get_run(client, run["id"])["follow_on"]["run_id"])

    assert text.startswith("Answered before this Task moved from large to small.")
    assert "Reason for the change: Smaller than it looked." in text


def test_a_move_to_human_by_an_escalate_writes_a_note_and_begins_no_follow_on_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "small")
    returns(claude, "human", "Needs a call.", outcome="escalate")

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert ended["follow_on"] is None
    [text] = cdeck_notes(client, task["id"])
    assert text.startswith("Answered before this Task moved from small to human.")
    assert "Reason for the change: Needs a call." in text


def steer_attempts(client: TestClient, run_id: int, *messages: tuple[int, str, bool]) -> None:
    """Leave Steering messages in the directory of the Run's Attempt of each number, as
    (number, text, delivered)."""
    with Session(client.app.state.engine) as db:
        attempts = {a.number: a for a in db.exec(select(Attempt)).all() if a.step_id}
        run_steps = {s.id for s in db.exec(select(Step).where(Step.run_id == run_id))}
        by_number = {n: a for n, a in attempts.items() if a.step_id in run_steps}
        for number, text, delivered in messages:
            directory = Path(by_number[number].directory)
            message_id = f"m{number}{len(text)}"
            records.write_steering(directory, message_id, text)
            if delivered:
                with (directory / "events.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"kind": records.STEERING_DELIVERED, "id": message_id}))
                    f.write("\n")


def test_steering_messages_are_carried_in_order_with_the_rounds_delivered_or_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("small"), "why": "Done."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    ended = finished(client, run["id"])
    steer_attempts(
        client,
        ended["id"],
        (1, "Mind the tests.", True),
        (2, "Keep it small.", False),
    )

    with Session(client.app.state.engine) as db:
        found = carry_over_note.entries(db, db.get(Run, ended["id"]))

    assert found == [
        "Steering (step triage): Mind the tests.",
        "Asked (step triage): Which version?\nAnswered: Version 2.",
        "Steering (step triage): Keep it small.",
    ]


def test_a_run_whose_only_input_was_steering_still_writes_a_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")
    ended = finished(client, dispatched(client, task["id"], "triage")["id"])
    steer_attempts(client, ended["id"], (1, "Use the v2 API.", False))

    with Session(client.app.state.engine) as db:
        note = carry_over_note.write(db, db.get(Run, ended["id"]), None, "small", "Clear.")

    assert note is not None
    assert note.text.endswith("Steering (step triage): Use the v2 API.")


def cdeck_notes(client: TestClient, task_id: int) -> list[str]:
    with Session(client.app.state.engine) as db:
        found = db.exec(select(Note).where(Note.task_id == task_id, Note.author == "cdeck"))
        return [n.text for n in found if carry_over_note.is_carry_over(n.text)]


def test_a_move_to_human_after_a_question_writes_a_note_and_begins_no_follow_on_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("human"), "why": "Needs a call."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    ended = finished(client, run["id"])

    assert ended["follow_on"] is None
    [text] = cdeck_notes(client, task["id"])
    assert text.startswith("Answered while this Task was triaged as human.")
    assert "Reason for the change: Needs a call." in text


def test_entries_are_in_time_order_where_position_order_differs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    outputs(
        claude,
        {"outcome": "needs_info", **described("small"), "why": "Which version?"},
        {"outcome": "routed", **described("small"), "why": "Done."},
    )
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert reply(client, run, "answer", "Version 2.").status_code == 200
    ended = finished(client, run["id"])
    steer_attempts(client, ended["id"], (2, "Keep it small.", False))
    with Session(client.app.state.engine) as db:
        step_ids = {s.id for s in db.exec(select(Step).where(Step.run_id == ended["id"]))}
        for attempt in db.exec(select(Attempt)):
            if attempt.step_id in step_ids:
                # Attempt 2 ended before attempt 1 did.
                attempt.finished_at = datetime(
                    2026, 1, 1, 12, 0, 10 - 5 * attempt.number, tzinfo=UTC
                )
                db.add(attempt)
        db.commit()

    with Session(client.app.state.engine) as db:
        found = carry_over_note.entries(db, db.get(Run, ended["id"]))

    assert found == [
        "Steering (step triage): Keep it small.",
        "Asked (step triage): Which version?\nAnswered: Version 2.",
    ]
