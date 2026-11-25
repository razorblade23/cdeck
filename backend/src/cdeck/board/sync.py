"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event, Lock

from sqlalchemy import Engine
from sqlmodel import Session, col, update

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import ensure_not_archived, get_project, list_projects, same_repo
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

logger = logging.getLogger(__name__)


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


_turns: dict[tuple[int, str], Lock] = {}


def _turn_to_sync(project_id: int, repo: str) -> Lock:
    """The lock that makes Syncs of one Project take turns, from reading GitHub to applying.

    It is per repo, so a repo's first Sync never waits for a read of the old one, whose result
    will be discarded.
    """
    return _turns.setdefault((project_id, repo.casefold()), Lock())


def sync_project(session: Session, github: GitHub, project_id: int) -> SyncStatus:
    """Sync one Project. A GitHub failure is saved in the status; the board stays unchanged."""
    project = get_project(session, project_id)
    ensure_not_archived(project)
    if project.github_repo is None:
        raise RuleViolation(
            "project_without_repo",
            f"Project {project.name!r} has no GitHub repo.",
            project_id=project_id,
        )
    repo = project.github_repo
    with _turn_to_sync(project_id, repo):
        tracked = linked_issue_numbers(session, project_id)
        session.commit()  # no transaction stays open while GitHub is read
        try:
            snapshot = github.snapshot(repo, tracked)
        except GitHubError as error:
            return _record_failure(session, project_id, repo, str(error))
        return _apply(session, project_id, repo, snapshot)


def sync_in_background(engine: Engine, github: GitHub, project_id: int) -> None:
    """Sync one Project with no request waiting for the result, as the timer and a first Sync do.

    Never raises: a failure of any kind is logged and shown in the Project's Sync status. An
    archived Project, or one without a repo, is skipped.
    """
    try:
        with Session(engine) as session:
            project = get_project(session, project_id)
            repo = project.github_repo
            if project.archived or repo is None:
                return
            try:
                sync_project(session, github, project_id)
            except Exception as error:
                logger.exception("Sync of Project %s failed", project_id)
                session.rollback()
                _record_failure(
                    session,
                    project_id,
                    repo,
                    f"Sync failed unexpectedly ({type(error).__name__}). "
                    "The server log has the details.",
                )
    except Exception:  # even the failure could not be saved
        logger.exception("Sync of Project %s failed", project_id)


def run_timer(engine: Engine, github: GitHub, interval_seconds: float, stop: Event) -> None:
    """Sync every Project now and again `interval_seconds` after each round, until `stop` is set."""
    while not stop.is_set():
        _sync_all(engine, github, stop)
        stop.wait(interval_seconds)


def _sync_all(engine: Engine, github: GitHub, stop: Event) -> None:
    """Sync the unarchived Projects one by one; those without a repo are skipped."""
    try:
        with Session(engine) as session:
            project_ids = [project.id for project in list_projects(session)]
    except Exception:  # try again next round
        logger.exception("Could not list the Projects to sync")
        return
    for project_id in project_ids:
        if stop.is_set():
            return
        sync_in_background(engine, github, project_id)


def _outdated(project: Project, repo: str) -> bool:
    """Whether what was read from `repo` no longer applies: the Project was archived or its repo
    changed since the read began (capitalisation alone is not a change).
    """
    return project.archived or not same_repo(project.github_repo, repo)


def _lock_out_other_changes(session: Session, project_id: int) -> None:
    """Start a transaction that holds the database's write lock until it ends.

    What is read after this stays true until the commit: the user's changes wait their turn. A
    write that changes nothing is enough to take the lock.
    """
    session.exec(update(Project).where(col(Project.id) == project_id).values(id=Project.id))


def _record_failure(session: Session, project_id: int, repo: str, message: str) -> SyncStatus:
    """Save why reading `repo` failed. The last successful Sync is kept."""
    _lock_out_other_changes(session, project_id)
    project = get_project(session, project_id)
    if _outdated(project, repo):
        session.commit()  # nothing to save; gives up the write lock
        return _status_of(project)
    project.last_sync_error = message
    session.add(project)
    session.commit()
    return _status_of(project)


def _apply(session: Session, project_id: int, repo: str, snapshot: Snapshot) -> SyncStatus:
    """Apply a snapshot of `repo` in one transaction: all of it or nothing.

    An outdated snapshot is discarded. The board is read afresh here, so changes made while the
    snapshot was fetched are respected.
    """
    _lock_out_other_changes(session, project_id)
    project = get_project(session, project_id)
    if _outdated(project, repo):
        session.commit()  # nothing to save; gives up the write lock
        return _status_of(project)
    try:
        update_linked_tasks(session, project_id, snapshot.open_issues)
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
        # Both are read now, after the fetch, so deletions made during it count.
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
