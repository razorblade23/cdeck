"""The Notes a Follow-on Run holds beyond the text of the Run before it (ADR-0059).

A Run holds the Task's Notes as they were at its Approval. A Follow-on Run holds those, plus the
Notes the ending Run wrote itself: each Note of a Task step is kept with its Run's id. A Note
added in the meantime by you, a Session or an Agent outside the Run has no such id, so it stays out.
Over a chain the Notes add up, since each Run holds what the one before it held, less those that a
Note written in the chain has superseded since (ADR-0084).
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Note
from cdeck.workflows import task_text
from cdeck.workflows.models import Run


def held_by_follow_on(db: Session, run: Run) -> list[dict[str, Any]]:
    """The Notes the Follow-on Run of `run` holds, oldest first: what `run` held, then the Notes it
    wrote, without those that a Note of the chain has superseded.
    """
    written = _written_by(db, run)
    chain = {note.id for one in _chain(db, run) for note in _written_by(db, one)}
    superseded = set(
        db.exec(
            select(Note.id).where(
                Note.task_id == run.task_id, col(Note.superseded_by_note_id).in_(chain)
            )
        )
    )
    held = [
        *(run.task_notes or []),
        *(task_text.held_note(db, note)._asdict() for note in written),
    ]
    # A Note held by a Run begun before Notes were held with their number stays.
    return [note for note in held if note.get("id") not in superseded]


def _chain(db: Session, run: Run) -> list[Run]:
    """`run` and the Runs it follows on from."""
    chain = [run]
    while (before_id := chain[-1].carried_from_run_id) is not None:
        before = db.get(Run, before_id)
        # A deleted Run's id can be reused: only the Run that says it was followed by this one.
        if before is None or before.follow_on_run_id != chain[-1].id:
            break
        chain.append(before)
    return chain


def _written_by(db: Session, run: Run) -> list[Note]:
    query = select(Note).where(Note.task_id == run.task_id, Note.run_id == run.id)
    # A deleted Run's id can be reused on the Task: only Notes written since this Run began.
    query = query.where(Note.created_at >= run.created_at)
    return list(db.exec(query.order_by(col(Note.created_at), col(Note.id))))
