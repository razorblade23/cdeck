"""Task steps: what a Run records in cdeck on its Task, and nothing on GitHub (ADR-0036).

A Task step adds and removes Labels and adds a Note, which may have a Category and supersede the
earlier ones of it (ADR-0084). They are cdeck's own, from that Run: their origin and author are
`cdeck`, and the Run (and for a Note, the step) is kept, so a step carried out again after a restart
or a Retry is told from a first time and adds no second Note. A Label that is there already keeps
its author. Nothing here commits: the caller saves it with the step.
"""

from typing import Any

from sqlmodel import Session, select

from cdeck.board import labels, note_marks, notes
from cdeck.board.errors import InvalidInput
from cdeck.board.models import Note
from cdeck.board.task_lookup import get_task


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
        note_row = Note(
            task_id=task_id,
            author=notes.CDECK,
            text=text,
            category=definition.get("category"),
            run_id=run_id,
            step_key=step_key,
        )
        db.add(note_row)
        db.flush()
        if definition.get("supersedes"):
            _supersede_earlier(db, note_row)


def _supersede_earlier(db: Session, new: Note) -> None:
    """Mark the Task's other current Notes of the new one's Category as Superseded by it, those by
    Agents or cdeck only: yours stay (ADR-0084).
    """
    for old in note_marks.current_notes(db, new.task_id):
        if old.id != new.id and old.category == new.category and old.author != "user":
            note_marks.supersede(db, old, by=note_marks.CDECK, note_id=new.id)


def _checked(text: str | None) -> str:
    text = (text or "").strip()
    if not text:
        raise InvalidInput("note_empty", "The step's Note came out empty.")
    if len(text) > notes.NOTE_MAX_LENGTH:
        raise InvalidInput(
            "note_too_long", f"A Note takes at most {notes.NOTE_MAX_LENGTH:,} characters."
        )
    return text


def _written(db: Session, run_id: int, step_key: str, task_id: int) -> bool:
    """Whether this step of this Run has put its Note on the Task already."""
    query = select(Note.id).where(
        Note.task_id == task_id, Note.run_id == run_id, Note.step_key == step_key
    )
    return db.exec(query).first() is not None
