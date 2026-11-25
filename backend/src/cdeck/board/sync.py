"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub."""

from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task, utcnow
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.tasks import (
    add_linked_tasks,
    linked_issue_numbers,
    linked_tasks,
    make_local,
    place_task,
    remove_task,
)
from cdeck.github import ClosedIssue, GitHub, GitHubError, Snapshot

# Close reasons meaning the work was abandoned. Any other reason, or none, counts as completed.
REMOVING_REASONS = ("not_planned", "duplicate")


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
    tracked = linked_issue_numbers(session, project_id)
    session.commit()  # no transaction stays open while GitHub is read
    try:
        snapshot = github.snapshot(repo, tracked)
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
        open_numbers = {issue.number for issue in snapshot.open_issues}
        closed = {issue.number: issue for issue in snapshot.closed}
        # A Task in none of these was linked after the fetch began: nothing is known about it.
        for task in linked_tasks(session, project_id):
            if task.issue_number in open_numbers:
                _see_open(session, task)
            elif task.issue_number in closed:
                _close(session, task, closed[task.issue_number])
            elif task.issue_number in snapshot.gone:
                make_local(session, task)
        known = linked_issue_numbers(session, project_id)
        new = [issue for issue in snapshot.open_issues if issue.number not in known]
        add_linked_tasks(session, project_id, sorted(new, key=lambda issue: issue.number))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return SyncStatus(last_synced_at=utcnow())


def _see_open(session: Session, task: Task) -> None:
    """React to an Issue seen open. Only the change from closed to open moves anything."""
    if task.issue_state != "closed":
        return
    task.issue_state = "open"
    session.add(task)
    if task.column == "done":
        place_task(session, task, "later")


def _close(session: Session, task: Task, issue: ClosedIssue) -> None:
    """React to an Issue seen closed. Only the change from open to closed moves anything."""
    if task.issue_state == "closed":
        return
    if issue.reason in REMOVING_REASONS:
        remove_task(session, task)  # not a dismissal: a reopened Issue comes back
        return
    task.issue_state = "closed"
    session.add(task)
    if task.column != "done":
        place_task(session, task, "done", finished_at=issue.closed_at)
