from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlmodel import Session

from cdeck.board import ideas, sessions
from cdeck.board.models import BoardColumnName, Idea, Project
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    LauncherDep,
    SessionDep,
    SessionHostDep,
    WipLimitDep,
)
from cdeck.routers.tasks import TaskRead, read_tasks

router = APIRouter(prefix="/ideas", tags=["ideas"])


class IdeaRead(BaseModel):
    id: int
    text: str
    project_id: int | None
    project_name: str | None
    project_archived: bool | None
    state: Literal["open", "promoted", "dropped"]
    created_at: datetime
    updated_at: datetime


class IdeaCreate(BaseModel):
    text: str
    project_id: int | None = None


class IdeaUpdate(BaseModel):
    text: str | None = None
    project_id: int | None = None  # an explicit null clears the Project


def _read(idea: Idea, project: Project | None) -> IdeaRead:
    return IdeaRead.model_validate(
        {
            **idea.model_dump(),
            "project_name": project.name if project else None,
            "project_archived": project.archived if project else None,
        }
    )


def _read_by_id(session: Session, idea: Idea) -> IdeaRead:
    return _read(idea, ideas.get_idea_project(session, idea))


@router.get("", response_model=list[IdeaRead])
def list_inbox(session: SessionDep, project_id: int | None = None, no_project: bool = False):
    return [_read(i, p) for i, p in ideas.list_inbox(session, project_id, no_project)]


@router.post("", response_model=IdeaRead, status_code=201, dependencies=[user_only("change Ideas")])
def capture_idea(body: IdeaCreate, session: SessionDep):
    return _read_by_id(session, ideas.capture_idea(session, body.text, body.project_id))


@router.patch("/{idea_id}", response_model=IdeaRead, dependencies=[user_only("change Ideas")])
def update_idea(idea_id: int, body: IdeaUpdate, session: SessionDep):
    changes = body.model_dump(exclude_unset=True)
    # text is required; an explicit null only means something for project_id.
    changes = {k: v for k, v in changes.items() if v is not None or k == "project_id"}
    return _read_by_id(session, ideas.update_idea(session, idea_id, changes))


@router.post("/{idea_id}/drop", response_model=IdeaRead, dependencies=[user_only("change Ideas")])
def drop_idea(idea_id: int, session: SessionDep):
    return _read_by_id(session, ideas.drop_idea(session, idea_id))


class PromoteTask(BaseModel):
    title: str
    body: str | None = None
    column: BoardColumnName = "later"
    position: int | None = Field(default=None, ge=0)  # bottom when omitted


class IdeaPromote(BaseModel):
    project_id: int | None = None  # defaults to the Idea's Project
    tasks: list[PromoteTask] = Field(min_length=1)


class PromoteResult(BaseModel):
    idea: IdeaRead
    tasks: list[TaskRead]


@router.post(
    "/{idea_id}/promote", response_model=PromoteResult, dependencies=[user_only("change Ideas")]
)
def promote_idea(
    idea_id: int,
    body: IdeaPromote,
    session: SessionDep,
    host: SessionHostDep,
    launcher: LauncherDep,
    wip_limit: WipLimitDep,
):
    idea, created = ideas.promote_idea(
        session,
        idea_id,
        body.project_id,
        [t.model_dump() for t in body.tasks],
        agent_name=launcher.display_name,
        wip_limit=wip_limit,
    )
    read = _read_by_id(session, idea)
    return {"idea": read, "tasks": read_tasks(created, sessions.read_states(host))}
