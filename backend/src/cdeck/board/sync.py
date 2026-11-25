"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlmodel import Session

from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import ensure_not_archived, get_project, require_repo
from cdeck.board.tasks import (
    add_linked_tasks,
    dismissed_issue_numbers,
    linked_issue_numbers,
    linked_tasks,
    make_local,
    place_task,
    remove_task,
    update_linked_tasks,
)
from cdeck.github import ClosedIssue, GitHub, GitHubError, Snapshot

# Close reasons meaning the work was abandoned. Any other reason, or none, counts as completed.
REMOVING_REASONS = ("not_planned", "duplicate")


@dataclass(frozen=True)
class SyncStatus:
    last_synced_at: datetime | None = None
    last_error: str | None = None


def _status_of(project: Project) -> SyncStatus:
    synced = project.last_synced_at
    # SQLite hands times back without a zone; they were saved as UTC.
    return SyncStatus(synced and synced.replace(tzinfo=UTC), project.last_sync_error)


def read_status(session: Session, project_id: int) -> SyncStatus:
    """The Project's saved Sync status; neither part is set if it was never synced."""
    return _status_of(get_project(session, project_id))


def sync_project(session: Session, github: GitHub, project_id: int) -> SyncStatus:
    """Sync one Project. A GitHub failure is saved in the status; the board stays unchanged."""
    project = get_project(session, project_id)
    ensure_not_archived(project)
    repo = require_repo(project)
    # Which Task holds each Issue now, before the fetch.
    tracked = {task.issue_number: task.id for task in linked_tasks(session, project_id)}
    session.commit()  # no transaction stays open while GitHub is read
    try:
        snapshot = github.snapshot(repo, tracked.keys())
    except GitHubError as error:
        return _record_failure(session, project_id, repo, str(error))
    return _apply(session, project_id, repo, snapshot, tracked)


def _outdated(project: Project, repo: str) -> bool:
    """Whether what was read from `repo` no longer applies: the Project was archived or its repo
    changed since the read began (capitalisation alone is not a change).
    """
    return project.archived or (project.github_repo or "").casefold() != repo.casefold()


def _record_failure(session: Session, project_id: int, repo: str, message: str) -> SyncStatus:
    """Save why reading `repo` failed. The last successful Sync is kept."""
    project = get_project(session, project_id)
    if _outdated(project, repo):
        return _status_of(project)
    project.last_sync_error = message
    session.add(project)
    session.commit()
    return _status_of(project)


def _apply(
    session: Session, project_id: int, repo: str, snapshot: Snapshot, tracked: dict[int, int]
) -> SyncStatus:
    """Apply a snapshot of `repo` in one transaction: all of it or nothing.

    An outdated snapshot is discarded. `tracked` maps each Issue number asked about to the id of
    the Task that held it then.
    """
    project = get_project(session, project_id)
    if _outdated(project, repo):
        return _status_of(project)
    try:
        update_linked_tasks(session, project_id, snapshot.open_issues)
        open_numbers = {issue.number for issue in snapshot.open_issues}
        closed = {issue.number: issue for issue in snapshot.closed}
        for task in linked_tasks(session, project_id):
            # A Task linked after the fetch began is newer than the snapshot: leave it be.
            if tracked.get(task.issue_number) != task.id:
                continue
            if task.issue_number in open_numbers:
                _see_open(session, task)
            elif task.issue_number in closed:
                _close(session, task, closed[task.issue_number])
            elif task.issue_number in snapshot.gone:
                make_local(session, task)
        # Both are read now, after the fetch, so deletions made during it count. Linked numbers
        # come first: a Task deleted between the two reads is then still seen in one of them.
        skip = linked_issue_numbers(session, project_id)
        skip |= dismissed_issue_numbers(session, project_id)
        new = [issue for issue in snapshot.open_issues if issue.number not in skip]
        add_linked_tasks(session, project_id, sorted(new, key=lambda issue: issue.number))
        project.last_synced_at = utcnow()
        project.last_sync_error = None
        session.add(project)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _status_of(project)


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
