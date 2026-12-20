"""The Notes a Follow-on Run holds beyond the text of the Run before it (ADR-0059).

A Run holds the Task's Notes as they were at its Approval. A Follow-on Run holds those, plus the
Notes the ending Run wrote itself: each Note of a Task step is kept with its Run's id. A Note
added in the meantime by you, a Session or an Agent outside the Run has no such id, so it stays out.
Over a chain the Notes add up, since each Run holds what the one before it held.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Note
from cdeck.workflows.models import Run


def held_by_follow_on(db: Session, run: Run) -> list[dict[str, Any]]:
    """The Notes the Follow-on Run of `run` holds, as {author, text} each, oldest first: what
    `run` held, then the Notes it wrote.
    """
    query = select(Note).where(Note.task_id == run.task_id, Note.run_id == run.id)
    # A deleted Run's id can be reused on the Task: only Notes written since this Run began.
    query = query.where(Note.created_at >= run.created_at)
    written = db.exec(query.order_by(col(Note.created_at), col(Note.id)))
    return [
        *(run.task_notes or []),
        *({"author": note.author, "text": note.text} for note in written),
    ]
