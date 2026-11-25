"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub."""

from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import utcnow
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.tasks import add_linked_tasks, linked_issue_numbers, update_linked_tasks
from cdeck.github import GitHub, GitHubError, Snapshot


@dataclass(frozen=True)
class SyncStatus:
    last_synced_at: datetime | None = None
    last_error: str | None = None


def sync_project(session: Session, github: GitHub, project_id: int) -> SyncStatus:
    """Sync one Project. A GitHub failure is reported in the status and changes nothing."""
    project = get_project(session, project_id)
    ensure_not_archived(project)
    if project.github_repo is None:
        raise RuleViolation(
            "project_without_repo",
            f"Project {project.name!r} has no GitHub repo.",
            project_id=project_id,
        )
    repo = project.github_repo
    session.commit()  # no transaction stays open while GitHub is read
    try:
        snapshot = github.snapshot(repo)
    except GitHubError as error:
        return SyncStatus(last_error=str(error))
    return _apply(session, project_id, repo, snapshot)


def _apply(session: Session, project_id: int, repo: str, snapshot: Snapshot) -> SyncStatus:
    """Apply a snapshot of `repo` in one transaction: all of it or nothing.

    The snapshot is discarded if the Project was archived or its repo changed since the fetch
    began (capitalisation alone is not a change).
    """
    project = get_project(session, project_id)
    if project.archived or (project.github_repo or "").casefold() != repo.casefold():
        return SyncStatus()
    try:
        update_linked_tasks(session, project_id, snapshot.open_issues)
        known = linked_issue_numbers(session, project_id)
        new = [issue for issue in snapshot.open_issues if issue.number not in known]
        add_linked_tasks(session, project_id, sorted(new, key=lambda issue: issue.number))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return SyncStatus(last_synced_at=utcnow())
