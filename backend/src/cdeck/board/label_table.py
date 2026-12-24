"""The table of cdeck's own Labels, its names, and whether a Task is dropped.

Apart from `labels`, and importing neither Run cancelling nor `blockers`, so that all three can
import it without a cycle.
"""

from datetime import datetime

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, select

from cdeck.board.models import Task, utcnow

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


def is_dropped(session: Session, task: Task) -> bool:
    """Whether the Task is in Done as `wontfix`: its work will never exist (ADR-0039)."""
    if task.column != "done":
        return False
    query = select(TaskLabel.id).where(TaskLabel.task_id == task.id, col(TaskLabel.key) == WONTFIX)
    return session.exec(query).first() is not None
