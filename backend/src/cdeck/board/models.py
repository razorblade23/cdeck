from datetime import UTC, datetime
from typing import Literal, get_args

from sqlalchemy import JSON, Column, Index
from sqlmodel import AutoString, Field, SQLModel

ColumnName = Literal["now", "next", "later", "done"]
COLUMNS: tuple[ColumnName, ...] = get_args(ColumnName)
IssueState = Literal["open", "closed"]


def utcnow() -> datetime:
    return datetime.now(UTC)


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    working_dir: str
    github_repo: str | None = None
    archived: bool = False
    # Sync status: the last Sync that succeeded, and the latest one's error if it failed.
    last_synced_at: datetime | None = None
    last_sync_error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Dismissal(SQLModel, table=True):
    """An Issue the user dismissed: Sync never brings it back to this Project's board."""

    project_id: int = Field(foreign_key="project.id", primary_key=True)
    issue_number: int = Field(primary_key=True)


class Idea(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    text: str
    project_id: int | None = Field(default=None, foreign_key="project.id")
    state: str = "open"  # open | promoted | dropped
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Task(SQLModel, table=True):
    __table_args__ = (Index("ix_task_project_issue", "project_id", "issue_number", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    title: str
    body: str | None = None
    column: str = "later"  # now | next | later | done
    position: int = 0
    finished_at: datetime | None = None
    source_idea_id: int | None = Field(default=None, foreign_key="idea.id")
    # The Issue of a Linked Task; all empty for a Local Task.
    issue_number: int | None = None
    issue_state: IssueState | None = Field(default=None, sa_type=AutoString)  # as last seen by Sync
    issue_labels: list[str] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    issue_url: str | None = None
    # The Claude Code conversation of the last Session that launched, which Resume continues.
    conversation_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
