"""The Notes a Follow-on Run holds beyond the text of the Run before it (ADR-0059).

A Run holds the Task's Notes as they were at its Approval. A Follow-on Run holds those, plus the
Notes the ending Run wrote itself: each Note of a Task step is kept with its Run's id. A Note
added in the meantime by you, a Session or an Agent outside the Run has no such id, so it stays out.
Over a chain the Notes add up, since each Run holds what the one before it held, less those that a
Note written in the chain has superseded since (ADR-0084). A mark from outside the chain, set after
a Run began, takes nothing from it: what the Run wrote is held as current.
A Retry or an Accept may have made the Run hold a Note it wrote itself: that one is held once, with
the text it was approved with.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.attached_paths import with_files_added_since
from cdeck.board.models import Note, as_utc
from cdeck.workflows import task_text
from cdeck.workflows.models import Run


def held_by_follow_on(db: Session, run: Run) -> list[dict[str, Any]]:
    """The Notes the Follow-on Run of `run` holds, oldest first: what `run` held, then the Notes it
    wrote, without those that a Note of the chain has superseded.
    """
    written = {note.id: note for note in _written_by(db, run)}
    chain = {note.id for one in _chain(db, run) for note in _written_by(db, one)}
    query = select(Note).where(
        Note.task_id == run.task_id, col(Note.superseded_by_note_id).in_(chain)
    )
    superseded = {note.id: note for note in db.exec(query)}
    held = []
    for entry in run.task_notes or []:
        own = written.get(entry.get("id"))
        if own is not None and _is_as_held(own, entry):
            del written[own.id]
            if own.id not in superseded:
                held.append({**entry, "superseded_by": None})
        elif not _is_one_of(entry, superseded, run):
            held.append(entry)
    # Marked by the chain, it is left out; marked by anyone else, that was since.
    return held + [
        task_text.held_note(db, note)._replace(superseded_by=None)._asdict()
        for note in written.values()
        if note.id not in superseded
    ]


def _is_as_held(note: Note, held: dict[str, Any]) -> bool:
    """Whether a Note the Run wrote is the one held under its number, not one given that number
    after the held one was deleted: it has the author held, and the text held, perhaps with files
    added since, unless you have edited it.
    """
    if note.author != held["author"]:
        return False
    with_files = with_files_added_since(note.text, held["text"], held["text"])
    return note.edited_at is not None or note.text == with_files


def _is_one_of(held: dict[str, Any], notes: dict[int | None, Note], run: Run) -> bool:
    """Whether the held Note is one of `notes`, by their numbers. SQLite gives the highest number
    again once its Note is deleted, so the Note now under it must be older than the Run, or, as a
    Retry or an Accept holds Notes added since the Run began, still have the author and text held.
    A Note held by a Run begun before Notes were held with their number is none of them.
    """
    note = notes.get(held.get("id"))
    if note is None:
        return False
    older = as_utc(note.created_at) <= as_utc(run.created_at)
    return older or (note.author, note.text) == (held["author"], held["text"])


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
