"""Notes: messages on a Task, by you or an Agent, kept in cdeck and never sent to GitHub.

An Agent may add Notes; only you may edit or delete one, which the routes enforce. A Note keeps
its author and its place in the timeline when edited, and records when. The rules of its Category
and of its Superseded mark are in `note_marks`.
"""

from collections.abc import Iterable

from sqlmodel import Session, col, delete, select

from cdeck.board import note_marks
from cdeck.board.attached_paths import with_files_added_since
from cdeck.board.authors import Author
from cdeck.board.errors import DomainError, InvalidInput, NotFound
from cdeck.board.models import Note, utcnow
from cdeck.board.note_marks import CDECK, NoteAuthor
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes

# Room for a spec a Workflow notes on its Task, while still stopping runaway output.
NOTE_MAX_LENGTH = 200_000
__all__ = ["CDECK", "NOTE_MAX_LENGTH", "NoteAuthor"]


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


def add_note(
    session: Session,
    task_id: int,
    text: str,
    author: Author,
    *,
    category: str | None = None,
    supersedes: Iterable[int] = (),
) -> Note:
    """Add a Note, which supersedes the Notes `supersedes`. If one of those can't be marked,
    nothing is saved.
    """
    text = _clean(text)
    lock_out_other_changes(session)
    get_task(session, task_id)
    note = Note(task_id=task_id, author=author.value, text=text)
    try:
        if category is not None:
            note_marks.set_category(note, category, author.value)
        session.add(note)
        session.flush()  # the marks need its id
        for old in supersedes:
            note_marks.supersede(session, _get_note(session, old), by=author.value, note_id=note.id)
    except DomainError:
        session.rollback()
        raise
    session.commit()
    session.refresh(note)
    return note


def add_continuation_note(session: Session, task_id: int, text: str) -> Note:
    """Save an Agent's handoff as the Task's Continuation Note, which supersedes the earlier ones
    that were current.
    """
    text = _clean(text)
    lock_out_other_changes(session)
    get_task(session, task_id)
    earlier = [
        note
        for note in note_marks.current_notes(session, task_id)
        if note.category == "continuation"
    ]
    note = Note(task_id=task_id, author=Author.AGENT.value, text=text, category="continuation")
    session.add(note)
    session.flush()
    for old in earlier:
        note_marks.supersede(session, old, by=CDECK, note_id=note.id)
    session.commit()
    session.refresh(note)
    return note


def edit_note(
    session: Session,
    note_id: int,
    text: str,
    text_from: str | None = None,
    category: str | None = None,
) -> Note:
    """Your edit: replace the text, keeping the author and the place in the timeline, and with
    `category` set that too, or take it off with `plain`. With `text_from`, the text the edit began
    with, the paths of files added to the Note since are kept, at its end. A change of Category
    alone does not make the Note edited.
    """
    text = _clean(text)
    lock_out_other_changes(session)
    note = _get_note(session, note_id)
    if text_from is not None:
        text = with_files_added_since(note.text, text_from, text)
        ensure_length(
            text, message_suffix=", and the paths of files added to it meanwhile count too"
        )
    if category is not None:
        note_marks.set_category(note, category, "user")
    if category is None or text != note.text:
        note.text = text
        note.edited_at = utcnow()
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


def mark_note(
    session: Session,
    note_id: int,
    author: Author,
    *,
    category: str | None = None,
    superseded_by_note_id: int | None = None,
    superseded_by_task_id: int | None = None,
    current: bool = False,
) -> Note:
    """Change a Note's Category, its Superseded mark, or both, and nothing else of it. `current`
    takes the mark off. A refusal changes nothing.
    """
    superseding = superseded_by_note_id is not None or superseded_by_task_id is not None
    if current and superseding:
        raise InvalidInput(
            "note_mark_target", "Either mark the Note as Superseded or take the mark off."
        )
    if category is None and not superseding and not current:
        raise InvalidInput("note_mark_nothing", "Say what to mark: a Category or a mark.")
    lock_out_other_changes(session)
    note = _get_note(session, note_id)
    try:
        if category is not None:
            note_marks.set_category(note, category, author.value)
            session.add(note)
        if current:
            note_marks.unsupersede(session, note, by=author.value)
        elif superseding:
            note_marks.supersede(
                session,
                note,
                by=author.value,
                note_id=superseded_by_note_id,
                task_id=superseded_by_task_id,
            )
    except DomainError:
        session.rollback()
        raise
    session.commit()
    session.refresh(note)
    return note


def read_note(session: Session, note_id: int) -> Note:
    return _get_note(session, note_id)


def delete_note(session: Session, note_id: int) -> None:
    lock_out_other_changes(session)
    note = _get_note(session, note_id)
    note_marks.forget_superseding(session, note_ids=[note_id])
    session.delete(note)
    session.commit()


def delete_notes_of(session: Session, task_id: int) -> None:
    """Remove a Task's Notes with it, and the marks that name it or one of them. The caller owns
    the transaction.
    """
    ids = session.exec(select(Note.id).where(col(Note.task_id) == task_id)).all()
    note_marks.forget_superseding(session, note_ids=ids, task_ids=[task_id])
    session.exec(delete(Note).where(col(Note.task_id) == task_id))
