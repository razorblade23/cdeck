"""Notes: messages on a Task, by you or an Agent, kept in cdeck and never sent to GitHub.

An Agent may add Notes; only you may edit or delete one, which the routes enforce. A Note keeps
its author and its place in the timeline when edited, and records when.
"""

from typing import Literal

from sqlmodel import Session, col, delete, select

from cdeck.board.attached_paths import with_files_added_since
from cdeck.board.authors import Author
from cdeck.board.errors import InvalidInput, NotFound
from cdeck.board.models import Note, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes

# Room for a spec a Workflow notes on its Task, while still stopping runaway output.
NOTE_MAX_LENGTH = 200_000
# The author of a Note a Run's Task step wrote, besides you and an Agent.
CDECK = "cdeck"
NoteAuthor = Literal["user", "agent", "cdeck"]


def _clean(text: str) -> str:
    text = text.strip()
    if not text:
        raise InvalidInput("note_empty", "A Note needs some text.")
    ensure_length(text)
    return text


def ensure_length(text: str, message_suffix: str = "") -> None:
    """Refuse a Note's text if it is too long. `message_suffix` ends the sentence that says so."""
    if len(text) > NOTE_MAX_LENGTH:
        limit = f"A Note takes at most {NOTE_MAX_LENGTH:,} characters"
        raise InvalidInput("note_too_long", f"{limit}{message_suffix}.")


def _get_note(session: Session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise NotFound("note_not_found", f"Note {note_id} does not exist.")
    return note


def get_note_of(session: Session, task_id: int, note_id: int) -> Note:
    """The Note, which must be one of this Task's."""
    note = _get_note(session, note_id)
    if note.task_id != task_id:
        raise NotFound("note_not_found", f"Note {note_id} does not exist on this Task.")
    return note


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


def edit_note(session: Session, note_id: int, text: str, text_from: str | None = None) -> Note:
    """Replace the text, keeping the author and the place in the timeline. With `text_from`, the
    text the edit began with, the paths of files added to the Note since are kept, at its end.
    """
    text = _clean(text)
    lock_out_other_changes(session)
    note = _get_note(session, note_id)
    if text_from is not None:
        text = with_files_added_since(note.text, text_from, text)
        ensure_length(
            text, message_suffix=", and the paths of files added to it meanwhile count too"
        )
    note.text = text
    note.edited_at = utcnow()
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


def delete_note(session: Session, note_id: int) -> None:
    lock_out_other_changes(session)
    session.delete(_get_note(session, note_id))
    session.commit()


def delete_notes_of(session: Session, task_id: int) -> None:
    """Remove a Task's Notes with it. The caller owns the transaction."""
    session.exec(delete(Note).where(col(Note.task_id) == task_id))
