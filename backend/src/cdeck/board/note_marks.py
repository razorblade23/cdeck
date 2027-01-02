"""The rules of a Note's Category and of its Superseded mark (ADR-0084): who may set them, what is
refused, and what is current again once what superseded it is gone.

Nothing here commits: the caller owns the transaction. Neither a Category nor a mark changes a
Note's text, author, time or "edited" time.
"""

from collections.abc import Iterable
from typing import Literal

from sqlmodel import Session, col, or_, select, update

from cdeck.board.errors import Forbidden, InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Note, Task, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.note_category import CDECK_CATEGORIES, PLAIN

# The author of a Note, or of a mark, that is neither yours nor an Agent's.
CDECK = "cdeck"
NoteAuthor = Literal["user", "agent", "cdeck"]
# The columns of a Note that holds no Superseded mark.
_NO_MARK = dict.fromkeys(
    ("superseded_by_note_id", "superseded_by_task_id", "superseded_marked_by", "superseded_at")
)


def current_notes(session: Session, task_id: int) -> list[Note]:
    """The Task's Notes that are not Superseded, oldest first."""
    return current_notes_of(session, [task_id])


def current_notes_of(session: Session, task_ids: Iterable[int | None]) -> list[Note]:
    """The Notes of these Tasks that are not Superseded, oldest first."""
    query = select(Note).where(
        col(Note.task_id).in_(list(task_ids)),
        col(Note.superseded_by_note_id).is_(None),
        col(Note.superseded_by_task_id).is_(None),
    )
    return list(session.exec(query.order_by(col(Note.created_at), col(Note.id))))


def is_superseded(note: Note) -> bool:
    return note.superseded_by_note_id is not None or note.superseded_by_task_id is not None


def set_category(note: Note, category: str, by: NoteAuthor) -> None:
    """Give the Note this Category, or `plain` to take its Category off. Only cdeck gives, or takes
    off, its own two; an Agent changes only those of Notes by Agents.
    """
    new = None if category == PLAIN else category
    if new == note.category:
        return
    if by != CDECK:
        ensure_not_cdecks(new)
        ensure_not_cdecks(note.category)
        if by == "agent" and note.author != "agent":
            whose = "the user's" if note.author == "user" else "cdeck's"
            raise Forbidden(
                "agent_forbidden",
                f"An Agent may not change the Category of {whose} Note {note.id}; only you can.",
            )
    note.category = new


def ensure_not_cdecks(category: str | None) -> None:
    """Refuse one of the Categories that only cdeck gives."""
    if category in CDECK_CATEGORIES:
        raise RuleViolation(
            "note_category_cdeck_only",
            f"Only cdeck gives or takes off the Category `{category}`. Choose another, or leave "
            "the Note's Category as it is.",
        )


def supersede(
    session: Session,
    note: Note,
    *,
    by: NoteAuthor,
    note_id: int | None = None,
    task_id: int | None = None,
) -> None:
    """Mark the Note as Superseded by the Note `note_id` or the Task `task_id`, one of the two, of
    the same Project. A mark already there is replaced, but keeps its time, which says since when
    the Note has been Superseded. An Agent may neither mark your Notes nor change a mark of yours.
    """
    if (note_id is None) == (task_id is None):
        raise InvalidInput("note_mark_target", "Name one Note or one Task that supersedes it.")
    _ensure_may_mark(note, by)
    project_id = get_task(session, note.task_id).project_id
    if note_id is not None:
        _ensure_may_supersede_by_note(session, note, project_id, note_id)
    else:
        _ensure_may_supersede_by_task(session, note, project_id, task_id)
    if not is_superseded(note):
        note.superseded_at = utcnow()
    note.superseded_by_note_id = note_id
    note.superseded_by_task_id = task_id
    note.superseded_marked_by = by
    session.add(note)
    session.flush()


def supersede_earlier(session: Session, new: Note) -> None:
    """Have cdeck mark the Task's other current Notes of the new one's Category as Superseded by
    it, but never the user's. `new` must be flushed, as the marks name it.
    """
    for old in current_notes(session, new.task_id):
        if old.id != new.id and old.category == new.category and old.author != "user":
            supersede(session, old, by=CDECK, note_id=new.id)


def unsupersede(session: Session, note: Note, *, by: NoteAuthor) -> None:
    """Take the mark off, so that the Note is current. An Agent may not take off one of yours."""
    if not is_superseded(note):
        return
    _ensure_may_mark(note, by)
    for column, none in _NO_MARK.items():
        setattr(note, column, none)
    session.add(note)
    session.flush()


def _ensure_may_mark(note: Note, by: NoteAuthor) -> None:
    if by != "agent":
        return
    if note.author == "user":
        what = f"mark the user's Note {note.id}"
    elif note.superseded_marked_by == "user":
        what = f"change or undo the mark the user set on Note {note.id}"
    else:
        return
    raise Forbidden("agent_forbidden", f"An Agent may not {what}; only you can.")


def _ensure_may_supersede_by_note(
    session: Session, note: Note, project_id: int, note_id: int
) -> None:
    if note_id == note.id:
        raise RuleViolation("note_superseded_by_itself", "A Note can't supersede itself.")
    other = session.get(Note, note_id)
    if other is None:
        raise NotFound("note_not_found", f"Note {note_id} does not exist.")
    if get_task(session, other.task_id).project_id != project_id:
        raise RuleViolation(
            "note_superseded_other_project",
            f"Note {note_id} is of another Project. Name one of the same Project.",
        )
    seen: set[int] = set()
    while other is not None and other.superseded_by_note_id is not None:
        if other.superseded_by_note_id == note.id:
            raise RuleViolation(
                "note_mark_circle",
                f"Note {note_id} is itself superseded by Note {note.id}, directly or through "
                "others, so the marks would form a circle. Take that mark off first.",
            )
        if other.id in seen:  # never made here, but no reason to hang
            break
        seen.add(other.id)
        other = session.get(Note, other.superseded_by_note_id)


def _ensure_may_supersede_by_task(
    session: Session, note: Note, project_id: int, task_id: int | None
) -> None:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFound("task_not_found", "The Task that is to supersede the Note does not exist.")
    if task.id == note.task_id:
        raise RuleViolation(
            "note_superseded_by_own_task",
            "A Note can't be superseded by its own Task. Name another Task, or a Note.",
        )
    if task.project_id != project_id:
        raise RuleViolation(
            "note_superseded_other_project",
            "That Task is of another Project. Name one of the same Project.",
        )


def coming_back(
    session: Session, *, note_ids: Iterable[int] = (), task_ids: Iterable[int] = ()
) -> list[Note]:
    """The Superseded Notes that would be current again were these Notes and Tasks deleted, the
    Tasks' Notes with them. Those that would be deleted themselves are left out.
    """
    notes, tasks = list(note_ids), list(task_ids)
    if tasks:
        notes += session.exec(select(Note.id).where(col(Note.task_id).in_(tasks))).all()
    query = select(Note).where(_superseded_by(notes, tasks))
    query = query.where(col(Note.id).not_in(notes), col(Note.task_id).not_in(tasks))
    return list(session.exec(query.order_by(col(Note.id))))


def forget_superseding(
    session: Session, *, note_ids: Iterable[int] = (), task_ids: Iterable[int] = ()
) -> None:
    """Take off every mark that names one of these Notes or Tasks, which are being deleted."""
    session.exec(
        update(Note)  # type: ignore[call-overload]
        .where(_superseded_by(list(note_ids), list(task_ids)))
        .values(**_NO_MARK)
    )


def _superseded_by(note_ids: list[int], task_ids: list[int]):
    return or_(
        col(Note.superseded_by_note_id).in_(note_ids),
        col(Note.superseded_by_task_id).in_(task_ids),
    )
