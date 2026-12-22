"""Project Drafts (ADR-0065): the Kinds, Areas and Tracks of a Project that an Agent proposes for
you to look over. A Draft is a row of its own, so routing, Triage and the Cards go on using the
Project's lists until you save.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, Index
from sqlmodel import Field, Session, SQLModel, col, delete, select

from cdeck.board.models import utcnow


class ProjectDraft(SQLModel, table=True):
    """The Draft of one Project's lists, the latest: a new one replaces it."""

    __table_args__ = (Index("ix_projectdraft_project_id", "project_id", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    project_id: int
    # All three whole lists, in the forms a Project keeps them in (`board.kinds`, `board.areas`,
    # `board.routing`): one that was not submitted is the Project's as it was then.
    kinds: list[dict[str, Any]] = Field(sa_column=Column(JSON, nullable=False))
    areas: list[dict[str, str]] = Field(sa_column=Column(JSON, nullable=False))
    tracks: list[dict[str, Any]] = Field(sa_column=Column(JSON, nullable=False))
    version: str  # the `lists_version` it was written against
    task_id: int | None = Field(default=None, index=True)  # the Task whose Session wrote it
    reason: str
    created_at: datetime = Field(default_factory=utcnow)


def store(db: Session, draft: ProjectDraft) -> ProjectDraft:
    """Keep this as the Draft of its Project, replacing the one it had, and commit."""
    db.exec(delete(ProjectDraft).where(col(ProjectDraft.project_id) == draft.project_id))  # type: ignore[call-overload]
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def get(db: Session, project_id: int) -> ProjectDraft | None:
    return db.exec(select(ProjectDraft).where(col(ProjectDraft.project_id) == project_id)).first()


def all_newest_first(db: Session) -> list[ProjectDraft]:
    return list(
        db.exec(
            select(ProjectDraft).order_by(
                col(ProjectDraft.created_at).desc(), col(ProjectDraft.id).desc()
            )
        )
    )


def forget_task(db: Session, task_id: int) -> None:
    """Drop the Draft this Task wrote, which is being deleted, without committing."""
    db.exec(delete(ProjectDraft).where(col(ProjectDraft.task_id) == task_id))  # type: ignore[call-overload]
