"""The Note a Step's `assess.note` leaves on the Task (ADR-0089): what Triage understood about it,
of the Category `triage`, by cdeck and with the Run.

A Step of a Run writes one such Note, however often it is carried out: after a restart, a Retry or
a later Pass of a Repeat, the first one stays as it is. Nothing here commits: the caller saves the
Note with what the Step's output came to.
"""

from sqlmodel import Session, select

from cdeck.board import note_marks, notes
from cdeck.board.models import Note
from cdeck.workflows.models import Run

CATEGORY = "triage"


def write(db: Session, run: Run, task_id: int, step_key: str, text: str | None) -> None:
    """Write `text` on the Task and have it supersede the earlier current `triage` Notes, but never
    yours. Nothing is written, or marked, for an empty one or where this Step of the Run has
    written its Note. A text longer than a Note may be is cut off.
    """
    text = (text or "").strip()[: notes.NOTE_MAX_LENGTH]
    assert run.id is not None
    if not text or _written(db, run, task_id, step_key):
        return
    note = Note(
        task_id=task_id,
        author=note_marks.CDECK,
        text=text,
        category=CATEGORY,
        run_id=run.id,
        step_key=step_key,
    )
    db.add(note)
    db.flush()
    note_marks.supersede_earlier(db, note)


def _written(db: Session, run: Run, task_id: int, step_key: str) -> bool:
    query = select(Note.id).where(
        Note.task_id == task_id,
        Note.run_id == run.id,
        Note.step_key == step_key,
        Note.category == CATEGORY,
        # A deleted Run's id can be reused: only a Note written since this Run began.
        Note.created_at >= run.created_at,
    )
    return db.exec(query).first() is not None
