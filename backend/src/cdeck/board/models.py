from datetime import UTC, datetime
from typing import Literal, get_args

from sqlmodel import Field, SQLModel

ColumnName = Literal["now", "next", "later", "done"]
COLUMNS: tuple[ColumnName, ...] = get_args(ColumnName)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    working_dir: str
    github_repo: str | None = None
    archived: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Idea(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    text: str
    project_id: int | None = Field(default=None, foreign_key="project.id")
    state: str = "open"  # open | promoted | dropped
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Task(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    title: str
    body: str | None = None
    column: str = "later"  # now | next | later | done
    position: int = 0
    finished_at: datetime | None = None
    source_idea_id: int | None = Field(default=None, foreign_key="idea.id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
