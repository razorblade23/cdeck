"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub.

It never ends a Session, nor removes the Task of a live one, and it never discards work: a Task it
would remove stays while its Worktree has unfinished work. As a removal by git can't be rolled
back, a Task with a Worktree is removed only once the rest of the Sync is committed, and a removal
that fails stops none of the others. Once the rest of the Sync is committed, the Worktree of a Task
it moved to Done is removed too, if it can be (see `remove_done_worktree`).
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache, partial
from threading import Event, Lock

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import merged_pull_requests, parent_rules
from cdeck.board.errors import DomainError
from cdeck.board.label_copy import copy_issue_labels
from cdeck.board.link_copy import copy_links, wanted_numbers
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import (
    ensure_not_archived,
    get_project,
    list_projects,
    require_repo,
    same_repo,
)
from cdeck.board.publish_marker import numbers_of_unlinked_publications
from cdeck.board.sessions import SessionStates, read_states
from cdeck.board.task_lookup import identity_of
from cdeck.board.tasks import (
    add_linked_tasks,
    delete_without_dismissing,
    dismissed_issue_numbers,
    linked_issue_numbers,
    place_task,
    update_linked_task,
)
from cdeck.board.turns import project_turn
from cdeck.board.unlinking import linked_tasks, make_local
from cdeck.board.workflow_listing import validation_context
from cdeck.board.worktrees import remove_done_worktree, remove_worktree_in_turn
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.github import ClosedIssue, GitHub, GitHubError, IssueLinks, Snapshot
from cdeck.session_host import SessionHost
from cdeck.workflows import triggers
from cdeck.workflows.read_paths import ReadPathPolicy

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


hold_sync_turn = _turn_to_sync  # for what must not overlap a Sync, such as Publishing


def sync_project(
    session: Session,
    github: GitHub,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    read_paths: ReadPathPolicy,
    project_id: int,
    begin_triggered: Callable[[int], object] | None = None,
) -> SyncStatus:
    """Sync one Project. A failure is saved in the status, whether GitHub's or an unexpected one,
    which is also logged. What was not yet committed is rolled back. An unexpected error while
    removing a Task with its Worktree is saved once the other removals have been tried.

    A refusal to Sync the Project at all is raised, as is a failure to save a failure; the
    Worktrees of the Tasks moved to Done are attempted even then. `changed` is for
    `remove_done_worktree`, whose attempt may outlast the Sync. It is also called before anything
    but such a refusal is raised, as the board may have changed. Once a Sync is over, even a failed
    one, `begin_triggered(project_id)` carries the label gains it saw into Runs (ADR-0018); what it
    raises is logged. `read_paths` is what Workflow files are held to when their Triggers are looked
    up.
    """
    project = get_project(session, project_id)
    ensure_not_archived(project)
    repo = require_repo(project)
    finished: list[int] = []
    try:
        try:
            with _turn_to_sync(project_id, repo):
                try:
                    status, finished, with_worktree = _read_and_apply(
                        session, github, host, read_paths, project_id, repo
                    )
                except Exception as error:
                    logger.exception("Sync of Project %s failed", project_id)
                    session.rollback()
                    return _record_failure(session, project_id, repo, _unexpected_message(error))
                failed = _remove_with_worktrees(session, host, git, project_id, repo, with_worktree)
                if failed is not None:
                    status = _record_failure(session, project_id, repo, _unexpected_message(failed))
        finally:  # what was applied stands, even if a failure could not be saved
            for task_id in finished:  # after the turn, as git can be slow
                remove_done_worktree(session, host, git, changed, task_id)
            _begin_triggered(begin_triggered, project_id)
    except Exception:
        changed()  # a request that fails publishes nothing
        raise
    return status


def _begin_triggered(begin_triggered: Callable[[int], object] | None, project_id: int) -> None:
    if begin_triggered is None:
        return
    try:
        begin_triggered(project_id)
    except Exception:
        logger.exception("Beginning the Runs of Project %s's Triggers failed", project_id)


def _read_and_apply(
    session: Session,
    github: GitHub,
    host: SessionHost,
    read_paths: ReadPathPolicy,
    project_id: int,
    repo: str,
) -> tuple[SyncStatus, list[int], list[tuple[int, int]]]:
    """Read `repo` and apply what was read, in the Sync's turn. A GitHub failure is saved in the
    status, and the board stays unchanged.

    Returns what `_apply` does; after a GitHub failure there are no Tasks to act on.
    """
    # Which Task holds each Issue now, before the fetch.
    tracked = {task.issue_number: task.id for task in linked_tasks(session, project_id)}
    asked = merged_pull_requests.branches_to_ask(session, project_id)
    session.commit()  # no transaction stays open while GitHub is read
    read_at = utcnow()
    try:
        snapshot = github.snapshot(repo, tracked.keys())
    except GitHubError as error:
        return _record_failure(session, project_id, repo, str(error)), [], []
    links = _read_links(session, github, project_id, repo, snapshot)
    merges = merged_pull_requests.read_merges(github, repo, asked)
    return _apply(
        session, host, read_paths, project_id, repo, snapshot, tracked, read_at, links, merges
    )


def _read_links(
    session: Session, github: GitHub, project_id: int, repo: str, snapshot: Snapshot
) -> dict[int, IssueLinks]:
    """Read the parent and blockers of the Issues whose links were not read yet, which are the
    Issues of Linked Tasks that never had them read and those about to come onto the board: none
    once every Task has been read. Failing to read them is no failure of the Sync: those Issues
    are asked again by the next one.
    """
    present = {issue.number for issue in (*snapshot.open_issues, *snapshot.closed)}
    skip = linked_issue_numbers(session, project_id) | dismissed_issue_numbers(session, project_id)
    coming = {issue.number for issue in snapshot.open_issues if issue.number not in skip}
    numbers = wanted_numbers(session, project_id, coming) & present
    session.commit()  # no transaction stays open while GitHub is read
    if not numbers:
        return {}
    try:
        return github.issue_links(repo, numbers)
    except GitHubError as error:
        logger.warning(
            "Sync of Project %s could not read the links of its Issues: %s", project_id, error
        )
        return {}


@dataclass(frozen=True)
class BackgroundSync:
    """What a Sync that no request waits for works with."""

    engine: Engine
    github: GitHub
    host: SessionHost
    git: Git
    # Called once a Sync is over, and after a Worktree's removal that outlasted it.
    changed: Callable[[], object]
    # What Workflow files are held to, as a file that is not valid has no live Trigger.
    read_paths: ReadPathPolicy
    # Carries the label gains a Sync saw into Runs, given the Project (ADR-0018).
    begin_triggered: Callable[[int], object] | None = None


def sync_in_background(background: BackgroundSync, project_id: int) -> None:
    """Sync one Project with no request waiting for the result, as the timer and a first Sync do.

    Never raises: a failed Sync is shown in the Project's Sync status (see `sync_project`), and
    what it raises, as when that could not be saved, is logged. An archived Project, or one
    without a repo, is skipped. `background.changed` is called once a Sync is over, whether or
    not it succeeded.
    """
    try:
        with Session(background.engine) as session:
            project = get_project(session, project_id)
            if project.archived or project.github_repo is None:
                return
            sync_project(
                session,
                background.github,
                background.host,
                background.git,
                background.changed,
                background.read_paths,
                project_id,
                background.begin_triggered,
            )
    except Exception:
        logger.exception("Sync of Project %s failed", project_id)
    background.changed()


def run_timer(background: BackgroundSync, interval_seconds: float, stop: Event) -> None:
    """Sync every Project now and again `interval_seconds` after each round, until `stop` is set."""
    while not stop.is_set():
        _sync_all(background, stop)
        stop.wait(interval_seconds)


def _sync_all(background: BackgroundSync, stop: Event) -> None:
    """Sync the unarchived Projects one by one; those without a repo are skipped."""
    try:
        with Session(background.engine) as session:
            project_ids = [project.id for project in list_projects(session)]
    except Exception:  # try again next round
        logger.exception("Could not list the Projects to sync")
        return
    for project_id in project_ids:
        if stop.is_set():
            return
        sync_in_background(background, project_id)


def _outdated(project: Project, repo: str) -> bool:
    """Whether what was read from `repo` no longer applies: the Project was archived or its repo
    changed since the read began (capitalisation alone is not a change).
    """
    return project.archived or not same_repo(project.github_repo, repo)


def _lock_to_save(session: Session, project_id: int, repo: str) -> tuple[Project, bool]:
    """Take the write lock to save what was read from `repo`, and read the Project afresh.

    The flag says the read is outdated: nothing is to be saved, and the lock is already given up.
    """
    lock_out_other_changes(session)
    project = get_project(session, project_id)
    outdated = _outdated(project, repo)
    if outdated:
        session.commit()  # gives up the write lock
    return project, outdated


def _unexpected_message(error: Exception) -> str:
    """The Sync error saved for an unexpected error."""
    return f"Sync failed unexpectedly ({type(error).__name__}). The server log has the details."


def _record_failure(session: Session, project_id: int, repo: str, message: str) -> SyncStatus:
    """Save why the Sync of `repo` failed. The last successful Sync is kept."""
    project, outdated = _lock_to_save(session, project_id, repo)
    if outdated:
        return _status_of(project)
    project.last_sync_error = message
    session.add(project)
    session.commit()
    return _status_of(project)


def _apply(
    session: Session,
    host: SessionHost,
    read_paths: ReadPathPolicy,
    project_id: int,
    repo: str,
    snapshot: Snapshot,
    tracked: dict[int, int],
    read_at: datetime,
    links: Mapping[int, IssueLinks],
    merges: merged_pull_requests.MergeRead,
) -> tuple[SyncStatus, list[int], list[tuple[int, int]]]:
    """Apply a snapshot of `repo` in one transaction: all of it or nothing.

    The database is not queried after that commit, as a failure then would lose what is returned.

    Returns the Project's new status, the ids of the Tasks it moved to Done and, as (Task id,
    Issue number), the Tasks still to be removed with their Worktrees.

    An outdated snapshot is discarded. The board is read afresh here, so changes made while the
    snapshot was fetched are respected. `tracked` maps each Issue number asked about to the id
    of the Task that held it then, and `read_at` is when that fetch began. `links` are the parent
    and blockers read of some of its Issues, to be copied (see `copy_links`). `merges` are the
    merged Pull requests read, whose Tasks are moved to Done (see `merged_pull_requests`).
    """
    project, outdated = _lock_to_save(session, project_id, repo)
    if outdated:
        return _status_of(project), [], []
    finished: list[int] = []
    with_worktree: list[tuple[int, int]] = []
    # Asked at most once, only if a Task is to be removed, and under the write lock: a Start
    # can't then open a Session between the answer and the removal.
    sessions = cache(partial(read_states, host))
    detector = triggers.Detector(
        session,
        project,
        triggers.live_triggers(project.name, validation_context(session, read_paths)),
        utcnow(),
        read_at,
    )
    try:
        still_open = {issue.number: issue for issue in snapshot.open_issues}
        closed = {issue.number: issue for issue in snapshot.closed}
        detector.forget_removed((*snapshot.open_issues, *snapshot.closed))
        for task in _children_first(linked_tasks(session, project_id), closed):
            # A Task linked after the fetch began is newer than the snapshot: leave it be.
            if tracked.get(task.issue_number) != task.id:
                continue
            if task.issue_number in still_open:
                issue = still_open[task.issue_number]
                stored = None if task.issue_labels is None else list(task.issue_labels)
                update_linked_task(session, task, issue)
                _copy_once(session, task, issue.labels)
                detector.see(
                    task.id, issue.number, issue.title, issue.body or "", issue.labels, stored
                )
                _see_open(session, task)
            elif task.issue_number in closed:
                issue = closed[task.issue_number]
                stored = None if task.issue_labels is None else list(task.issue_labels)
                update_linked_task(session, task, issue)
                _copy_once(session, task, issue.labels)
                column = task.column
                if _close(session, task, issue, sessions):
                    with_worktree.append((task.id, task.issue_number))
                elif column != "done" and task.column == "done":
                    finished.append(task.id)
                # Only once its close is recorded, as that drops the gain with a note on the Card.
                # A Task kept back from removal, its close unrecorded, would begin a Run instead.
                if task.issue_state == "closed":
                    detector.see(
                        task.id,
                        issue.number,
                        issue.title,
                        issue.body or "",
                        issue.labels,
                        stored,
                        closed=True,
                    )
            elif task.issue_number in snapshot.gone:
                make_local(session, task)
        finished += merged_pull_requests.finish_merged(session, project_id, repo, merges)
        # Both are read now, after the fetch, so deletions made during it count.
        skip = linked_issue_numbers(session, project_id)
        skip |= dismissed_issue_numbers(session, project_id)
        skip |= numbers_of_unlinked_publications(session, project_id, snapshot.open_issues)
        new = [issue for issue in snapshot.open_issues if issue.number not in skip]
        add_linked_tasks(session, project_id, sorted(new, key=lambda issue: issue.number))
        session.flush()  # the new Tasks have ids now
        added = {t.issue_number: t.id for t in linked_tasks(session, project_id)}
        for issue in sorted(new, key=lambda issue: issue.number):
            detector.see(
                added[issue.number], issue.number, issue.title, issue.body or "", issue.labels, []
            )
        copy_links(session, project_id, links)
        project.last_synced_at = utcnow()
        project.last_sync_error = None
        session.add(project)
        status = _status_of(project)  # now: the commit expires the Project
        session.commit()
    except Exception:
        session.rollback()
        raise
    return status, finished, with_worktree


def _children_first(tasks: Sequence[Task], closed: Mapping[int, object]) -> list[Task]:
    """The Tasks in the order given, except that a Task whose Issue closed comes after the Child
    Tasks below it whose Issues closed too, at any depth: its own close then finds them in Done,
    whatever the Issue numbers.
    """
    below: dict[int, list[Task]] = {}
    for task in tasks:
        if task.parent_id is not None and task.issue_number in closed:
            below.setdefault(task.parent_id, []).append(task)
    ordered: list[Task] = []
    seen: set[int] = set()

    def visit(task: Task) -> None:
        if task.id in seen:
            return
        seen.add(task.id)
        if task.issue_number in closed:
            for child in below.get(task.id, []):
                visit(child)
        ordered.append(task)

    for task in tasks:
        visit(task)
    return ordered


def _copy_once(session: Session, task: Task, labels: Sequence[str]) -> None:
    """Copy the Issue's labels onto a Linked Task that never had them copied: one linked before
    the copy existed. Every later Sync leaves its Labels alone.
    """
    if not task.labels_copied:
        copy_issue_labels(session, task, labels)


def _see_open(session: Session, task: Task) -> None:
    """React to an Issue seen open. Only the change from closed to open moves anything."""
    if task.issue_state != "closed":
        return
    task.issue_state = "open"
    session.add(task)
    if task.column == "done":
        place_task(session, task, "later")


def _close(
    session: Session, task: Task, issue: ClosedIssue, sessions: Callable[[], SessionStates]
) -> bool:
    """React to an Issue seen closed. Only a new close moves anything: the change from open to
    closed, or a close time other than the one last acted on, as the Issue was then reopened and
    closed again between two Syncs.

    A Parent Task with a Child Task still open is neither moved nor removed, however its Issue
    closed: its Child Tasks are not finished or lost with it, and its Card says its Issue is closed.

    A Task to be removed stays while it has a live Session, or while that can't be found out.
    One with a Worktree stays too, and True says it is still to be removed with that. The close of
    a Task that stays is not recorded, so a later Sync removes it.
    """
    recorded_closed = task.issue_state == "closed"
    if recorded_closed:
        if task.issue_closed_at is None:  # recorded before close times were kept: only note it
            task.issue_closed_at = issue.closed_at
            session.add(task)
            return False
        # SQLite hands times back without a zone; they were saved as UTC.
        if task.issue_closed_at.replace(tzinfo=UTC) == issue.closed_at:
            return False
    if parent_rules.has_open_below(session, task):
        # Finishing or removing it would finish or lose its open Child Tasks: only you may say.
        # The close is recorded, which the Card shows, and the Task stays where it is.
        task.issue_state = "closed"
        task.issue_closed_at = issue.closed_at
        session.add(task)
        return False
    if issue.reason in REMOVING_REASONS:
        if sessions().has_session(task.id) is not False:
            return False
        if task.worktree_path is not None:
            return True
        delete_without_dismissing(session, task)  # a reopened Issue comes back
        return False
    task.issue_state = "closed"
    task.issue_closed_at = issue.closed_at
    session.add(task)
    if task.column != "done":
        place_task(session, task, "done", finished_at=issue.closed_at)
    elif recorded_closed:  # closed again: it stays in Done, but was finished anew
        task.sqlmodel_update({"finished_at": issue.closed_at, "updated_at": utcnow()})
    return False


def _remove_with_worktrees(
    session: Session,
    host: SessionHost,
    git: Git,
    project_id: int,
    repo: str,
    with_worktree: list[tuple[int, int]],
) -> Exception | None:
    """Try to remove each of these Tasks, given as (Task id, Issue number), with its Worktree. An
    unexpected error on one is logged, and the others are still tried.

    Returns the first such error, if there was one.
    """
    first: Exception | None = None
    for task_id, issue_number in with_worktree:
        try:
            _remove_with_worktree(session, host, git, project_id, repo, task_id, issue_number)
        except Exception as error:
            logger.exception("Sync could not remove Task %s of Project %s", task_id, project_id)
            if first is None:
                first = error
    return first


def _remove_with_worktree(
    session: Session,
    host: SessionHost,
    git: Git,
    project_id: int,
    repo: str,
    task_id: int,
    issue_number: int,
) -> None:
    """Remove the Worktree of a Task that Sync removes, then the Task, in a transaction of its own.

    The Task stays, for a later Sync to try again, if its Worktree has unfinished work, if git
    refuses to remove it, or if a Session is live, can't be ruled out or is being opened. The
    Project's turn is held throughout, so none is opened between the two removals.
    """
    try:
        # Not waited for: an opening can take minutes, and a later Sync can do this.
        with project_turn(project_id, wait=False):
            task = _lock_to_remove(session, project_id, repo, task_id, issue_number)
            if task is None:
                return
            if task.worktree_path is not None:
                identity = identity_of(task)
                session.rollback()  # the removal takes the write lock for itself
                remove_worktree_in_turn(
                    session, host, git, task_id, identity, discard_unfinished=False
                )
            task = _lock_to_remove(session, project_id, repo, task_id, issue_number)
            if task is not None and read_states(host).has_session(task_id) is False:
                delete_without_dismissing(session, task)  # a reopened Issue comes back
                session.commit()
    except DomainError as refusal:
        logger.info("Sync kept Task %s: %s", task_id, refusal.message)
    finally:
        session.rollback()


def _lock_to_remove(
    session: Session, project_id: int, repo: str, task_id: int, issue_number: int
) -> Task | None:
    """Take the write lock to remove a Task, and read it afresh; None if what was read from
    `repo` no longer applies to it, as it may have been changed since the Sync was applied.
    """
    _, outdated = _lock_to_save(session, project_id, repo)
    task = None if outdated else session.get(Task, task_id)
    if task is None or task.project_id != project_id or task.issue_number != issue_number:
        return None
    return task
