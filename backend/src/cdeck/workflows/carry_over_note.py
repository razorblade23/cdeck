"""The Carry-over Note cdeck writes when a Run ends by setting or changing the Task's Track
(ADR-0059): what you already said in that Run, so the Follow-on Run does not ask it again.

It is a cdeck Note with the ending Run's id, so `follow_on_notes.held_by_follow_on` holds it.
`said` is the one place that gathers what it says, for `{{ your_words }}` too (`your_words.py`).
"""

from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board import note_marks
from cdeck.board.models import Note, Track
from cdeck.workflows import records
from cdeck.workflows.models import Attempt, Run, Step

OPENING = (
    "Answered before this Task moved from {old} to {new}. Treat these as settled: don't ask "
    "them again. Ask only about what's new, or name the Answer you're revisiting and why."
)
TRIAGE_OPENING = (
    "Answered while this Task was triaged as {new}. Treat these as settled: don't ask them "
    "again. Ask only about what's new, or name the Answer you're revisiting and why."
)


def is_carry_over(text: str) -> bool:
    """Whether a Note's text is a Carry-over Note, by its opening."""
    return text.startswith((OPENING.split("{old}")[0], TRIAGE_OPENING.split("{new}")[0]))


class Said(NamedTuple):
    """One thing you were asked or told a Run: `before`, the Agent's `question` and `after`, in
    that order. Only `question` is not your own words, and it is empty except in an Asking round.
    """

    when: datetime
    before: str
    question: str = ""
    after: str = ""

    @property
    def text(self) -> str:
        return f"{self.before}{self.question}{self.after}"


def gate_note(step: Step) -> Said | None:
    """The note that came with the Answer at the Gate, or None where there is none."""
    note = str((step.output or {}).get("note") or "").strip()
    if not note:
        return None
    answer = (step.output or {}).get("answer")
    when = step.finished_at or step.started_at
    return Said(when, f"Note at Gate {step.key} ({answer}): {note}")


def said(db: Session, run: Run, *, without_step: int | None = None) -> list[Said]:
    """What the Run was told or asked, oldest first: each Steering message (Delivered or
    not), each Asking round that has an Answer, and each Gate whose Answer came with a note.
    Entries are in the order of time (an Attempt by when it ended, a Gate by when it settled),
    ties by Step position then Attempt number. Steering comes just before its Attempt's round.
    Nothing of the Attempts of the Step `without_step` (its id) is in it.
    """
    assert run.id is not None
    found: list[tuple[datetime, int, int, int, Said]] = []
    steps = db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position)))
    for step in steps:
        if step.type == "gate":
            if (entry := gate_note(step)) is not None:
                found.append((entry.when, step.position, 0, 0, entry))
            continue
        assert step.id is not None
        if step.id == without_step:
            continue
        attempts = db.exec(select(Attempt).where(Attempt.step_id == step.id))
        for attempt in attempts:
            when = attempt.finished_at or attempt.started_at
            order = (when, step.position, attempt.number)
            # Steering was sent while the Attempt ran, so before the round it ended in.
            for message in records.steering_messages(Path(attempt.directory)):
                entry = Said(when, f"Steering (step {step.key}): {message.text.strip()}")
                found.append((*order, 0, entry))
            if attempt.answer is not None:
                entry = Said(
                    when,
                    f"Asked (step {step.key}): ",
                    (attempt.questions or "").strip(),
                    f"\nAnswered: {attempt.answer.strip()}",
                )
                found.append((*order, 1, entry))
    found.sort(key=lambda entry: entry[:4])
    return [entry[4] for entry in found]


def entries(db: Session, run: Run) -> list[str]:
    """The text of each thing `said` in the Run, as the Carry-over Note lists it."""
    return [entry.text for entry in said(db, run)]


def describe(assessment: dict[str, Any]) -> str:
    """An Assessment ({kind, effort, areas}) as one line."""
    areas = ", ".join(assessment["areas"]) or "none"
    return f"Kind {assessment['kind']}, Effort {assessment['effort']}, Areas {areas}"


def write(
    db: Session,
    run: Run,
    before: Track | None,
    track: Track,
    reason: str,
    assessments: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> Note | None:
    """Write the Carry-over Note for the Run's Track change, or None where there is nothing to
    carry: no Answer, Gate note or Steering message, and the change is not an Escalate. For an
    Escalate `assessments` are the Assessment before and after, which the note gives.
    """
    found = entries(db, run)
    if not found and before is None:  # a Triage that was not asked or steered
        return None
    opening = (
        TRIAGE_OPENING.format(new=track)
        if before is None
        else OPENING.format(old=before, new=track)
    )
    parts = [opening, f"Reason for the change: {reason.strip()}"]
    if assessments is not None:
        parts.append(
            f"Assessment before: {describe(assessments[0])}\n"
            f"Assessment after: {describe(assessments[1])}"
        )
    parts.extend(found)
    note = Note(
        task_id=run.task_id,
        author=note_marks.CDECK,
        text="\n\n".join(parts),
        run_id=run.id,
        category="carry-over",
    )
    db.add(note)
    db.flush()
    return note
