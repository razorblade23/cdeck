from datetime import datetime

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from cdeck.board import ideas, linking, sync, tasks
from cdeck.board.models import ColumnName
from cdeck.routers.deps import GitHubDep, SessionDep
from cdeck.routers.projects import SyncStatusRead

router = APIRouter(tags=["tasks"])


class TaskRead(BaseModel):
    id: int
    project_id: int
    title: str
    body: str | None
    column: ColumnName
    position: int
    finished_at: datetime | None
    source_idea_id: int | None
    issue_number: int | None  # None for a Local Task
    issue_url: str | None
    issue_labels: list[str] | None  # names only
    created_at: datetime
    updated_at: datetime


class NowTaskRead(TaskRead):
    project_name: str


class WipStatus(BaseModel):
    count: int
    target: int
    cap: int
    over_target: bool


class BoardRead(BaseModel):
    now: list[NowTaskRead]
    wip: WipStatus
    next: list[TaskRead]
    later: list[TaskRead]
    done: list[TaskRead]
    open_idea_count: int
    sync_status: SyncStatusRead


class TaskCreate(BaseModel):
    title: str
    body: str | None = None
    column: ColumnName = "later"
    swap_out_task_id: int | None = None
    swap_destination: ColumnName | None = None


class TaskMove(BaseModel):
    column: ColumnName
    position: int = Field(ge=0)
    swap_out_task_id: int | None = None
    swap_destination: ColumnName | None = None


class TaskLink(BaseModel):
    issue_number: int


class TaskUpdate(BaseModel):
    # The Project is deliberately absent: a Task stays in its Project for life.
    title: str | None = None
    body: str | None = None


@router.get("/projects/{project_id}/board", response_model=BoardRead)
def read_board(project_id: int, session: SessionDep, all_done: bool = False):
    columns = tasks.read_board(session, project_id, all_done)
    return {
        **columns,
        "open_idea_count": ideas.count_open(session, project_id),
        "sync_status": sync.read_status(session, project_id),
    }


@router.post("/projects/{project_id}/tasks", response_model=TaskRead, status_code=201)
def create_task(project_id: int, body: TaskCreate, session: SessionDep):
    return tasks.create_task(
        session,
        project_id,
        body.title,
        body.body,
        body.column,
        body.swap_out_task_id,
        body.swap_destination,
    )


@router.get("/tasks/{task_id}", response_model=TaskRead)
def get_task(task_id: int, session: SessionDep):
    return tasks.read_task(session, task_id)


@router.patch("/tasks/{task_id}", response_model=TaskRead)
def update_task(task_id: int, body: TaskUpdate, session: SessionDep):
    changes = body.model_dump(exclude_unset=True)
    # title is required; an explicit null only means something for body.
    changes = {k: v for k, v in changes.items() if v is not None or k == "body"}
    return tasks.update_task(session, task_id, changes)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int, session: SessionDep):
    tasks.delete_task(session, task_id)
    return Response(status_code=204)


@router.post("/tasks/{task_id}/link", response_model=TaskRead)
def link_task(task_id: int, body: TaskLink, session: SessionDep, github: GitHubDep):
    return linking.link_task(session, github, task_id, body.issue_number)


@router.post("/tasks/{task_id}/move", response_model=TaskRead)
def move_task(task_id: int, body: TaskMove, session: SessionDep):
    return tasks.move_task(
        session,
        task_id,
        body.column,
        body.position,
        body.swap_out_task_id,
        body.swap_destination,
    )
