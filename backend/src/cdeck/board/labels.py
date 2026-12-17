"""cdeck's own Labels on a Task (ADR-0036): free-form names, each with who set it and when.

Not the labels of the Task's Issue: those are copied here once (`label_copy`) and then left alone.
Names are told apart without regard to case, as on GitHub, and the five Triage labels exclude each
other.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, select

from cdeck.board.authors import Author
from cdeck.board.errors import InvalidInput
from cdeck.board.models import Task, utcnow
from cdeck.board.task_lookup import get_task

# Who set a Label: you, an Agent, the Issue it was copied from, or cdeck for a Run's Task step.
LabelOrigin = Literal["user", "agent", "copied", "cdeck"]

WONTFIX = "wontfix"
READY_FOR_HUMAN = "ready-for-human"
TRIAGE_LABELS = ("needs-triage", "needs-info", "ready-for-agent", READY_FOR_HUMAN, WONTFIX)


def fold(name: str) -> str:
    """The name as Labels are told apart by."""
    return name.casefold()


class TaskLabel(SQLModel, table=True):
    __table_args__ = (Index("ix_tasklabel_task_key", "task_id", "key", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id", index=True)
    name: str  # as first written
    key: str  # the name folded, which tells Labels apart
    origin: str  # a LabelOrigin
    created_at: datetime = Field(default_factory=utcnow)
    run_id: int | None = None  # the Run whose Task step set it, for origin `cdeck`


def read_labels(session: Session, task_ids: Iterable[int]) -> dict[int, list[TaskLabel]]:
    """The Labels of each of the Tasks, oldest first."""
    ids = list(task_ids)
    found: dict[int, list[TaskLabel]] = {task_id: [] for task_id in ids}
    if ids:
        query = (
            select(TaskLabel)
            .where(col(TaskLabel.task_id).in_(ids))
            .order_by(col(TaskLabel.created_at), col(TaskLabel.id))
        )
        for label in session.exec(query):
            found[label.task_id].append(label)
    return found


def add_label(session: Session, task_id: int, name: str, author: Author) -> bool:
    """Put the Label on the Task. The caller commits, so that more can be saved with it.
    A Triage label takes any other Triage label off.

    One the Task has already is left as it is, with its author and time, except that your adding
    it makes it yours where an Agent, cdeck or the Issue's copy had set it: its origin becomes
    `user` and its time is now. Returns whether you gained it that way, the only adding a Trigger
    may fire on: a new Label of yours, or one made yours.
    """
    name = name.strip()
    if not name:
        raise InvalidInput("label_empty", "A Label needs a name.")
    task = get_task(session, task_id)
    existing = _find(session, task.id, name)
    if existing is not None and author is Author.USER and existing.origin != "user":
        session.delete(existing)
        session.flush()
        _put(session, task.id, name, author.value, had_it=True)
        return True
    _put(session, task.id, name, author.value)
    return existing is None and author is Author.USER


def put_label(
    session: Session, task_id: int, name: str, origin: LabelOrigin, run_id: int | None = None
) -> None:
    """Put a Label on the Task for an origin that is no Author, without ever firing a Trigger."""
    _put(session, task_id, name.strip(), origin, run_id)


def remove_label(session: Session, task_id: int, name: str) -> None:
    """Take the Label off the Task, and commit; one it doesn't have is left alone."""
    task = get_task(session, task_id)
    take_off(session, task.id, name)
    session.commit()


def take_off(session: Session, task_id: int, name: str) -> None:
    """As `remove_label`, without committing, for a change that has more to save with it."""
    session.exec(
        delete(TaskLabel).where(col(TaskLabel.task_id) == task_id, col(TaskLabel.key) == fold(name))
    )


def delete_for(session: Session, task_id: int) -> None:
    """Drop all the Labels of a Task that is being deleted."""
    session.exec(delete(TaskLabel).where(col(TaskLabel.task_id) == task_id))


def set_by_you_at(session: Session, task_id: int, name: str) -> datetime | None:
    """When you set the Label that is on the Task now; None if it isn't there or isn't yours."""
    label = _find(session, task_id, name)
    return label.created_at if label is not None and label.origin == "user" else None


def _find(session: Session, task_id: int, name: str) -> TaskLabel | None:
    return session.exec(
        select(TaskLabel).where(TaskLabel.task_id == task_id, TaskLabel.key == fold(name))
    ).first()


def _put(
    session: Session,
    task_id: int,
    name: str,
    origin: str,
    run_id: int | None = None,
    had_it: bool = False,
) -> None:
    """`had_it`: the Task had the Label until the caller took it off to put it back anew."""
    key = fold(name)
    existing = _find(session, task_id, name)
    if key in TRIAGE_LABELS:
        others = [x for x in TRIAGE_LABELS if x != key]
        session.exec(
            delete(TaskLabel).where(
                col(TaskLabel.task_id) == task_id, col(TaskLabel.key).in_(others)
            )
        )
    if existing is None:
        session.add(TaskLabel(task_id=task_id, name=name, key=key, origin=origin, run_id=run_id))
        session.flush()
        if key == WONTFIX and not had_it:
            _cancel_runs_waiting_for_dropped(session, task_id)


def _cancel_runs_waiting_for_dropped(session: Session, task_id: int) -> None:
    """A blocker that gained `wontfix` while in Done is dropped: Cancel the Runs waiting for it."""
    # cancelling imports this module, so a module-level import would be a cycle
    from cdeck.workflows import cancelling

    task = session.get(Task, task_id)
    if task is not None:
        cancelling.cancel_runs_waiting_for_dropped(session, task)
