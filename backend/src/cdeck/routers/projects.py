from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel

from cdeck.board import projects, sync
from cdeck.routers.deps import (
    ChangedDep,
    GitDep,
    GitHubDep,
    ReadPathsDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
)

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectRead(BaseModel):
    id: int
    name: str
    working_dir: str
    github_repo: str | None
    archived: bool
    parallel_sessions: bool
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    name: str
    working_dir: str
    github_repo: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    working_dir: str | None = None
    github_repo: str | None = None
    parallel_sessions: bool | None = None


class ParallelSessionsRead(BaseModel):
    """Whether a Project's Parallel Sessions switch can be turned on."""

    available: bool
    unavailable_reason: str | None


class SyncStatusRead(BaseModel):
    last_synced_at: datetime | None
    last_error: str | None


def get_first_sync(
    request: Request,
    background: BackgroundTasks,
    github: GitHubDep,
    host: SessionHostDep,
    git: GitDep,
    read_paths: ReadPathsDep,
) -> Callable[[int], None]:
    """Schedules a Project's first Sync to run once the response is sent."""
    state = request.app.state
    syncing = sync.BackgroundSync(
        state.engine,
        github,
        host,
        git,
        state.changes.publish,
        read_paths,
        state.runs.begin_triggered,
    )
    return partial(background.add_task, sync.sync_in_background, syncing)


FirstSyncDep = Annotated[Callable[[int], None], Depends(get_first_sync)]


@router.get("", response_model=list[ProjectRead])
def list_projects(session: SessionDep, archived: bool = False):
    return projects.list_projects(session, archived=archived)


@router.post("", response_model=ProjectRead, status_code=201)
def create_project(body: ProjectCreate, session: SessionDep, first_sync: FirstSyncDep):
    return projects.create_project(
        session, body.name, body.working_dir, body.github_repo, on_new_repo=first_sync
    )


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: int,
    body: ProjectUpdate,
    session: SessionDep,
    git: GitDep,
    first_sync: FirstSyncDep,
):
    changes = body.model_dump(exclude_unset=True)
    # An explicit null only means something for github_repo; the other fields can't be empty.
    changes = {k: v for k, v in changes.items() if v is not None or k == "github_repo"}
    return projects.update_project(session, git, project_id, changes, on_new_repo=first_sync)


@router.get("/{project_id}/parallel-sessions", response_model=ParallelSessionsRead)
def read_parallel_sessions(project_id: int, session: SessionDep, git: GitDep):
    reason = projects.parallel_sessions_unavailable(session, git, project_id)
    return ParallelSessionsRead(available=reason is None, unavailable_reason=reason)


@router.post("/{project_id}/archive", response_model=ProjectRead)
def archive_project(project_id: int, session: SessionDep, host: SessionHostDep):
    return projects.archive_project(session, host, project_id)


@router.post("/{project_id}/unarchive", response_model=ProjectRead)
def unarchive_project(project_id: int, session: SessionDep):
    return projects.unarchive_project(session, project_id)


@router.post("/{project_id}/sync", response_model=SyncStatusRead)
def sync_project(
    project_id: int,
    session: SessionDep,
    github: GitHubDep,
    host: SessionHostDep,
    git: GitDep,
    changed: ChangedDep,
    runs: RunsDep,
    read_paths: ReadPathsDep,
):
    """Sync now. A failed Sync is reported in the returned status, not as an HTTP error."""
    return sync.sync_project(
        session, github, host, git, changed, read_paths, project_id, runs.begin_triggered
    )
