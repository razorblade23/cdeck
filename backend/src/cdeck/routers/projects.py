from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import projects, sync
from cdeck.routers.deps import GitHubDep, SessionDep

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectRead(BaseModel):
    id: int
    name: str
    working_dir: str
    github_repo: str | None
    archived: bool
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


class SyncStatusRead(BaseModel):
    last_synced_at: datetime | None
    last_error: str | None


@router.get("", response_model=list[ProjectRead])
def list_projects(session: SessionDep, archived: bool = False):
    return projects.list_projects(session, archived=archived)


@router.post("", response_model=ProjectRead, status_code=201)
def create_project(body: ProjectCreate, session: SessionDep):
    return projects.create_project(session, body.name, body.working_dir, body.github_repo)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: int, body: ProjectUpdate, session: SessionDep):
    changes = body.model_dump(exclude_unset=True)
    # name and working_dir are required; an explicit null only means something for github_repo.
    changes = {k: v for k, v in changes.items() if v is not None or k == "github_repo"}
    return projects.update_project(session, project_id, changes)


@router.post("/{project_id}/archive", response_model=ProjectRead)
def archive_project(project_id: int, session: SessionDep):
    return projects.archive_project(session, project_id)


@router.post("/{project_id}/unarchive", response_model=ProjectRead)
def unarchive_project(project_id: int, session: SessionDep):
    return projects.unarchive_project(session, project_id)


@router.post("/{project_id}/sync", response_model=SyncStatusRead)
def sync_project(project_id: int, session: SessionDep, github: GitHubDep):
    """Sync now. A GitHub failure is reported in the returned status, not as an HTTP error."""
    return sync.sync_project(session, github, project_id)
