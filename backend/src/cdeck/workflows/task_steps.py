"""Task steps: what a Run records in cdeck on its Task, and nothing on GitHub (ADR-0036).

A Task step adds and removes Labels and adds a Note. They are cdeck's own, from that Run: their
origin and author are `cdeck`, and the Run (and for a Note, the step) is kept, so a step carried
out again after a restart or a Retry is told from a first time and adds no second Note. A Label
that is there already keeps its author. Nothing here commits: the caller saves it with the step.
"""

from typing import Any

from sqlmodel import Session, select

from cdeck.board import labels, notes
from cdeck.board.errors import InvalidInput
from cdeck.board.models import Note
from cdeck.board.task_lookup import get_task

# What a Task step may carry, of which at least one is needed. `create` is added with the creation
# of Child Tasks.
FIELDS = ("add", "remove", "note", "create")


def write(
    db: Session,
    run_id: int,
    task_id: int,
    step_key: str,
    definition: dict[str, Any],
    note: str | None,
) -> None:
    """Record the step's Labels and `note` (its text, rendered) on the Task. Raises InvalidInput
    if the Note is empty or too long, before anything is written.
    """
    text = _checked(note) if "note" in definition else None
    get_task(db, task_id)
    for name in definition.get("add", []):
        labels.put_label(db, task_id, name, "cdeck", run_id)
    for name in definition.get("remove", []):
        labels.take_off(db, task_id, name)
    if text is not None and not _written(db, run_id, step_key, task_id):
        db.add(
            Note(task_id=task_id, author=notes.CDECK, text=text, run_id=run_id, step_key=step_key)
        )
        db.flush()


def _checked(text: str | None) -> str:
    text = (text or "").strip()
    if not text:
        raise InvalidInput("note_empty", "The step's Note came out empty.")
    if len(text) > notes.NOTE_MAX_LENGTH:
        raise InvalidInput(
            "note_too_long", f"A Note takes at most {notes.NOTE_MAX_LENGTH} characters."
        )
    return text


def _written(db: Session, run_id: int, step_key: str, task_id: int) -> bool:
    """Whether this step of this Run has put its Note on the Task already."""
    query = select(Note.id).where(
        Note.task_id == task_id, Note.run_id == run_id, Note.step_key == step_key
    )
    return db.exec(query).first() is not None
