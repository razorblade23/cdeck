"""The links of an Issue that wait for the other Issue to have a Task (ADR-0036).

A link read from GitHub is copied only when both of its Issues have a Task in the Project. One
whose other Issue has none yet is kept here, by the Issue number, until `link_copy` can copy it.
Depends only on the models, so that unlinking and deleting a Task can drop what they hold.
"""

from typing import Literal

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete

LinkKind = Literal["parent", "blocker"]


class PendingLink(SQLModel, table=True):
    """The Task `task_id` has this link to the Issue `other_issue_number`: `parent` means that
    Issue is its parent, `blocker` that it blocks the Task.
    """

    __table_args__ = (
        Index("ix_pendinglink_link", "task_id", "kind", "other_issue_number", unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id", index=True)
    kind: str
    other_issue_number: int


def delete_for(session: Session, task_id: int) -> None:
    """Drop every link the Task waits to copy, without committing."""
    session.exec(delete(PendingLink).where(col(PendingLink.task_id) == task_id))
