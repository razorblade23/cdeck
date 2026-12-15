"""Notes: messages on a Task, by you or an Agent, kept in cdeck and never sent to GitHub.

An Agent may add Notes; only you may edit or delete one. A Note keeps its author and its place
in the timeline when edited, and records when.
"""

from typing import Literal

from sqlmodel import Session, col, delete, select

from cdeck.board.authors import Author
from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Note, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes

NOTE_MAX_LENGTH = 20_000
# The author of a Note a Run's Task step wrote, besides you and an Agent.
CDECK = "cdeck"
NoteAuthor = Literal["user", "agent", "cdeck"]


def _clean(text: str) -> str:
    text = text.strip()
    if not text:
        raise InvalidInput("note_empty", "A Note needs some text.")
    if len(text) > NOTE_MAX_LENGTH:
        raise InvalidInput("note_too_long", f"A Note takes at most {NOTE_MAX_LENGTH} characters.")
    return text


def _get_note(session: Session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise NotFound("note_not_found", f"Note {note_id} does not exist.")
    return note


def _require_user(author: Author, doing: str) -> None:
    if author is not Author.USER:
        raise RuleViolation(
            "note_agent_forbidden",
            f"An Agent may add Notes but not {doing} them; only you can.",
        )


def list_notes(session: Session, task_id: int) -> list[Note]:
    """The Task's Notes, oldest first."""
    get_task(session, task_id)
    query = select(Note).where(Note.task_id == task_id)
    return list(session.exec(query.order_by(col(Note.created_at), col(Note.id))))


def add_note(session: Session, task_id: int, text: str, author: Author) -> Note:
    text = _clean(text)
    lock_out_other_changes(session)
    get_task(session, task_id)
    note = Note(task_id=task_id, author=author.value, text=text)
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


def edit_note(session: Session, note_id: int, text: str, author: Author) -> Note:
    """Replace the text, keeping the author and the place in the timeline."""
    _require_user(author, "edit")
    text = _clean(text)
    lock_out_other_changes(session)
    note = _get_note(session, note_id)
    note.text = text
    note.edited_at = utcnow()
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


def delete_note(session: Session, note_id: int, author: Author) -> None:
    _require_user(author, "delete")
    lock_out_other_changes(session)
    session.delete(_get_note(session, note_id))
    session.commit()


def delete_notes_of(session: Session, task_id: int) -> None:
    """Remove a Task's Notes with it. The caller owns the transaction."""
    session.exec(delete(Note).where(col(Note.task_id) == task_id))
