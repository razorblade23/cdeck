import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Project, Task, utcnow

GITHUB_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def _clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise InvalidInput("name_empty", "A Project needs a name.")
    return name


def _check_working_dir(working_dir: str) -> str:
    path = Path(working_dir)
    if not path.is_absolute() or not path.is_dir():
        raise InvalidInput(
            "working_dir_invalid",
            "The working directory must be an absolute path to an existing directory.",
        )
    return working_dir


def _check_github_repo(github_repo: str | None) -> str | None:
    if github_repo is not None and not GITHUB_REPO.fullmatch(github_repo):
        raise InvalidInput("github_repo_invalid", "The GitHub repo must look like owner/name.")
    return github_repo


def _ensure_name_free(session: Session, name: str, own_id: int | None = None) -> None:
    existing = session.exec(select(Project).where(Project.name == name)).first()
    if existing is not None and existing.id != own_id:
        raise InvalidInput("name_taken", f"A Project named {name!r} already exists.")


def list_projects(session: Session, archived: bool = False) -> list[Project]:
    query = select(Project).where(Project.archived == archived).order_by(col(Project.name))
    return list(session.exec(query))


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFound("project_not_found", f"Project {project_id} does not exist.")
    return project


def _commit(session: Session, project: Project) -> Project:
    try:
        session.commit()
    except IntegrityError:  # lost a race on the unique name
        session.rollback()
        raise InvalidInput("name_taken", "A Project with that name already exists.") from None
    session.refresh(project)
    return project


def create_project(
    session: Session,
    name: str,
    working_dir: str,
    github_repo: str | None = None,
    on_repo_set: Callable[[int], object] | None = None,
) -> Project:
    """Create a Project. `on_repo_set` is called with its id once saved, if it has a repo."""
    name = _clean_name(name)
    _ensure_name_free(session, name)
    project = Project(
        name=name,
        working_dir=_check_working_dir(working_dir),
        github_repo=_check_github_repo(github_repo),
    )
    session.add(project)
    project = _commit(session, project)
    if on_repo_set is not None and project.github_repo is not None:
        on_repo_set(project.id)
    return project


def same_repo(one: str | None, other: str | None) -> bool:
    """Whether two repo values name the same repo; capitalisation alone is not a change."""
    return (one or "").casefold() == (other or "").casefold()


def update_project(
    session: Session,
    project_id: int,
    changes: dict[str, Any],
    on_repo_set: Callable[[int], object] | None = None,
) -> Project:
    """Apply only the fields present in `changes` (name, working_dir, github_repo).

    `on_repo_set` is called with the Project's id once saved, if its repo was set or changed.
    """
    project = get_project(session, project_id)
    old_repo = project.github_repo
    if "name" in changes:
        name = _clean_name(changes["name"])
        _ensure_name_free(session, name, own_id=project.id)
        project.name = name
    if "working_dir" in changes:
        project.working_dir = _check_working_dir(changes["working_dir"])
    if "github_repo" in changes:
        project.github_repo = _check_github_repo(changes["github_repo"])
    project.updated_at = utcnow()
    session.add(project)
    project = _commit(session, project)
    repo = project.github_repo
    if on_repo_set is not None and repo is not None and not same_repo(old_repo, repo):
        on_repo_set(project.id)
    return project


def ensure_not_archived(project: Project) -> None:
    """Archived Projects are frozen: Tasks can't be created or moved in them."""
    if project.archived:
        raise RuleViolation(
            "project_archived", f"Project {project.name!r} is archived.", project_id=project.id
        )


def archive_project(session: Session, project_id: int) -> Project:
    project = get_project(session, project_id)
    if project.archived:
        return project
    in_now = session.exec(
        select(Task.id).where(Task.project_id == project_id, Task.column == "now")
    ).first()
    if in_now is not None:
        raise RuleViolation(
            "project_has_task_in_now",
            "Move the Project's Tasks out of Now before archiving it.",
            project_id=project_id,
        )
    project.archived = True
    project.updated_at = utcnow()
    session.add(project)
    return _commit(session, project)


def unarchive_project(session: Session, project_id: int) -> Project:
    project = get_project(session, project_id)
    if project.archived:
        project.archived = False
        project.updated_at = utcnow()
        session.add(project)
        session.commit()
        session.refresh(project)
    return project
