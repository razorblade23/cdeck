"""Sync: bringing a Project's board up to date with its Issues. It only reads from GitHub.

It never ends a Session and never deletes a Task: an Issue closed as not planned or as a duplicate
moves its Task to Done with `wontfix` (see `not_planned`). Once the rest of the Sync is committed,
the Worktree of a Task it moved to Done is removed, if it can be (see `remove_done_worktree`).
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from threading import Event, Lock

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import merge_check, merged_pull_requests, parent_rules
from cdeck.board.label_copy import copy_issue_labels
from cdeck.board.link_copy import copy_links, wanted_numbers
from cdeck.board.models import Project, Task, as_utc, utcnow
from cdeck.board.not_planned import ABANDONING_REASONS, mark_wontfix, take_back_wontfix
from cdeck.board.projects import (
    ensure_not_archived,
    get_project,
    list_projects,
    require_repo,
    same_repo,
)
from cdeck.board.publish_marker import numbers_of_unlinked_publications
from cdeck.board.task_tree import TaskTree
from cdeck.board.tasks import (
    add_linked_tasks,
    dismissed_issue_numbers,
    linked_issue_numbers,
    place_task,
    update_linked_task,
)
from cdeck.board.unlinking import linked_tasks, make_local
from cdeck.board.worktrees import remove_done_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.github import ClosedIssue, GitHub, GitHubError, IssueLinks, Snapshot
from cdeck.session_host import SessionHost
from cdeck.workflows import occupancy

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncStatus:
    last_synced_at: datetime | None = None
    last_error: str | None = None


def _status_of(project: Project) -> SyncStatus:
    synced = project.last_synced_at
    return SyncStatus(synced and as_utc(synced), project.last_sync_error)


def read_status(session: Session, project_id: int) -> SyncStatus:
    """The Project's saved Sync status; neither part is set if it was never synced."""
    return _status_of(get_project(session, project_id))


_turns: dict[tuple[int, str], Lock] = {}


def hold_sync_turn(project_id: int, repo: str) -> Lock:
    """The lock that makes Syncs of one Project take turns, from reading GitHub to applying.

    It is per repo, so a repo's first Sync never waits for a read of the old one, whose result
    will be discarded. Public for what must not overlap a Sync, such as Publishing.
    """
    return _turns.setdefault((project_id, repo.casefold()), Lock())


def sync_project(
    session: Session,
    github: GitHub,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    project_id: int,
    begin_triggered: Callable[[int], object] | None = None,
) -> SyncStatus:
    """Sync one Project. A failure is saved in the status, whether GitHub's or an unexpected one,
    which is also logged. What was not yet committed is rolled back.

    A refusal to Sync the Project at all is raised, as is a failure to save a failure; the
    Worktrees of the Tasks moved to Done are attempted even then. `changed` is for
    `remove_done_worktree`, whose attempt may outlast the Sync. It is also called before anything
    but such a refusal is raised, as the board may have changed. Once a Sync is over, even a failed
    one, `begin_triggered(project_id)` carries the Label firings still waiting into Runs, those
    whose Issue could not be read before (ADR-0036); what it raises is logged. Sync itself reads no
    labels and fires nothing.
    """
    project = get_project(session, project_id)
    ensure_not_archived(project)
    repo = require_repo(project)
    finished: list[int] = []
    merges = merged_pull_requests.MergeRead()
    try:
        try:
            with hold_sync_turn(project_id, repo):
                try:
                    status, finished, merges = _read_and_apply(
                        session, github, git, project_id, repo
                    )
                except Exception as error:
                    logger.exception("Sync of Project %s failed", project_id)
                    session.rollback()
                    return _record_failure(session, project_id, repo, _unexpected_message(error))
        finally:  # what was applied stands, even if a failure could not be saved
            settle_after_turn(session, host, git, changed, project_id, repo, finished, merges)
            _begin_triggered(begin_triggered, project_id)
    except Exception:
        changed()  # a request that fails publishes nothing
        raise
    return status


def settle_after_turn(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    project_id: int,
    repo: str,
    finished: Sequence[int],
    merges: merged_pull_requests.MergeRead,
) -> None:
    """What follows a turn in which Tasks were moved to Done by merges (`finished` are their ids,
    `merges` what was read), once the turn is over, as git can be slow: remove the Worktrees of
    the Tasks moved to Done, record the merges on the Child Tasks in Done below them, and ask git
    which Unmerged blockers that hold a waiting Run are merged now. The Sync and a Merge from cdeck
    both end so, which is why a Sync after a Merge finds nothing left to do.
    """
    for task_id in finished:
        remove_done_worktree(session, host, git, changed, task_id)
    _record_merges_below(session, git, project_id, repo, merges)
    _check_merges(session, git, project_id)


def _record_merges_below(
    session: Session,
    git: Git,
    project_id: int,
    repo: str,
    merges: merged_pull_requests.MergeRead,
) -> None:
    """Record the merges read on the Child Tasks in Done that were in them, before the waiting Runs
    are looked at. It asks git, so it comes after the Sync's transaction; failing fails nothing.
    """
    try:
        directory = get_project(session, project_id).working_dir
        merged_pull_requests.record_for_children_in_done(
            session, git, directory, project_id, repo, merges
        )
    except Exception:
        logger.exception("Recording the merges below Project %s's Tasks failed", project_id)
        session.rollback()


def _check_merges(session: Session, git: Git, project_id: int) -> None:
    """Ask git which Unmerged blockers that hold a waiting Run are merged now (ADR-0040)."""
    try:
        merge_check.check_waiting(session, git, project_id)
    except Exception:
        logger.exception("Checking the merges of Project %s's blockers failed", project_id)
        session.rollback()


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
    git: Git,
    project_id: int,
    repo: str,
) -> tuple[SyncStatus, list[int], merged_pull_requests.MergeRead]:
    """Read `repo` and apply what was read, in the Sync's turn. A GitHub failure is saved in the
    status, and the board stays unchanged.

    Returns what `_apply` does and the merges read; after a GitHub failure there are no Tasks to
    act on and no merges.
    """
    # Which Task holds each Issue now, before the fetch.
    tracked = {task.issue_number: task.id for task in linked_tasks(session, project_id)}
    asked = merged_pull_requests.branches_to_ask(session, project_id)
    session.commit()  # no transaction stays open while GitHub is read
    read_at = utcnow()
    try:
        snapshot = github.snapshot(repo, tracked.keys())
    except GitHubError as error:
        status = _record_failure(session, project_id, repo, str(error))
        return status, [], merged_pull_requests.MergeRead()
    links = _read_links(session, github, project_id, repo, snapshot)
    merges = merged_pull_requests.read_merges(github, repo, asked)
    status, finished = _apply(
        session, git, project_id, repo, snapshot, tracked, read_at, links, merges
    )
    return status, finished, merges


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
            if project.archived:
                return
            if project.github_repo is None:  # no Sync: only git can tell what was merged
                if merge_check.check_waiting(session, background.git, project_id):
                    background.changed()
                return
            sync_project(
                session,
                background.github,
                background.host,
                background.git,
                background.changed,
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
    git: Git,
    project_id: int,
    repo: str,
    snapshot: Snapshot,
    tracked: dict[int, int],
    read_at: datetime,
    links: Mapping[int, IssueLinks],
    merges: merged_pull_requests.MergeRead,
) -> tuple[SyncStatus, list[int]]:
    """Apply a snapshot of `repo` in one transaction: all of it or nothing.

    The database is not queried after that commit, as a failure then would lose what is returned.

    Returns the Project's new status and the ids of the Tasks it moved to Done.

    An outdated snapshot is discarded. The board is read afresh here, so changes made while the
    snapshot was fetched are respected. `tracked` maps each Issue number asked about to the id
    of the Task that held it then, and `read_at` is when that fetch began. `links` are the parent
    and blockers read of some of its Issues, to be copied (see `copy_links`). `merges` are the
    merged Pull requests read, whose Tasks are moved to Done (see `merged_pull_requests`).
    """
    project, outdated = _lock_to_save(session, project_id, repo)
    if outdated:
        return _status_of(project), []
    finished: list[int] = []
    try:
        still_open = {issue.number: issue for issue in snapshot.open_issues}
        closed = {issue.number: issue for issue in snapshot.closed}
        for task in _children_first(session, project_id, linked_tasks(session, project_id)):
            # A Task linked after the fetch began is newer than the snapshot: leave it be.
            if tracked.get(task.issue_number) != task.id:
                continue
            if task.issue_number in still_open:
                issue = still_open[task.issue_number]
                update_linked_task(session, task, issue)
                _copy_once(session, task, issue.labels)
                _see_open(session, task)
            elif task.issue_number in closed:
                issue = closed[task.issue_number]
                update_linked_task(session, task, issue)
                _copy_once(session, task, issue.labels)
                column = task.column
                _close(session, task, issue)
                if column != "done" and task.column == "done":
                    finished.append(task.id)
            elif task.issue_number in snapshot.gone:
                make_local(session, task)
        finished += merged_pull_requests.finish_merged(
            session, git, project.working_dir, project_id, repo, merges
        )
        # Both are read now, after the fetch, so deletions made during it count.
        skip = linked_issue_numbers(session, project_id)
        skip |= dismissed_issue_numbers(session, project_id)
        skip |= numbers_of_unlinked_publications(session, project_id, snapshot.open_issues)
        new = [issue for issue in snapshot.open_issues if issue.number not in skip]
        add_linked_tasks(session, project_id, sorted(new, key=lambda issue: issue.number))
        copy_links(session, project_id, links)
        project.last_synced_at = utcnow()
        project.last_sync_error = None
        session.add(project)
        status = _status_of(project)  # now: the commit expires the Project
        session.commit()
    except Exception:
        session.rollback()
        raise
    return status, finished


def _children_first(session: Session, project_id: int, tasks: Sequence[Task]) -> list[Task]:
    """The Tasks in the order given, except that each comes after those of them below it, at any
    depth, whatever the Issue numbers: the close of a Task then finds the Child Tasks closed with
    it in Done, and a reopened one finds those reopened with it on the board.
    """
    tree = TaskTree.load(session, [project_id])
    below: dict[int, list[Task]] = {}
    for task in tasks:
        for above in tree.ancestors(task.id):
            below.setdefault(above, []).append(task)
    ordered: list[Task] = []
    seen: set[int] = set()

    def visit(task: Task) -> None:
        if task.id in seen:
            return
        seen.add(task.id)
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
    """React to an Issue seen open. Only the change from closed to open moves anything: a Task in
    Done goes back to Later, or to Intake if it was never taken on (ADR-0082). One never taken on
    goes to Later too, and is taken on, over a Task that is, in Done or not: in Intake it would
    take that Task off the board, now or once it is reopened.
    """
    if task.issue_state != "closed":
        return
    task.issue_state = "open"
    session.add(task)
    take_back_wontfix(session, task)
    if task.column == "done":
        tree = TaskTree.load(session, [task.project_id])
        stays = task.taken_on_at is not None or tree.holds_taken_on(task.id)
        # `place_task` takes on what arrives in Later, so the others are sent to Intake.
        place_task(session, task, "later" if stays else "intake")


def _close(session: Session, task: Task, issue: ClosedIssue) -> None:
    """React to an Issue seen closed. Only a new close moves anything: the change from open to
    closed, or a close time other than the one last acted on, as the Issue was then reopened and
    closed again between two Syncs.

    A Parent Task with a Child Task still open is not moved, however its Issue closed: its Child
    Tasks are not finished with it, and its Card says its Issue is closed.

    The Task is finished as by any close; closed as not planned or as a duplicate it also gets
    `wontfix`, as cdeck's, and it is never removed. One closed anew as completed loses a `wontfix`
    that cdeck set at an earlier close.
    """
    if occupancy.merge_step_holds(session, task.id):
        return  # its Run finishes it once it has ended; nothing is recorded, so a Sync can
    recorded_closed = task.issue_state == "closed"
    if recorded_closed:
        if task.issue_closed_at is None:  # recorded before close times were kept: only note it
            task.issue_closed_at = issue.closed_at
            session.add(task)
            return
        if as_utc(task.issue_closed_at) == issue.closed_at:
            return
    task.issue_state = "closed"
    task.issue_closed_at = issue.closed_at
    session.add(task)
    if parent_rules.has_open_below(session, task):
        # Finishing it would finish its open Child Tasks: only you may say. The close is recorded,
        # which the Card shows, and the Task stays where it is.
        return
    abandoned = issue.reason in ABANDONING_REASONS
    if not abandoned:
        # Closed anew as completed: the `wontfix` of an earlier close no longer holds. It goes
        # before the move, which would Cancel the Runs waiting for a dropped blocker (ADR-0039).
        take_back_wontfix(session, task)
    if task.column != "done":
        place_task(session, task, "done", finished_at=issue.closed_at)
    elif recorded_closed:  # closed again: it stays in Done, but was finished anew
        task.sqlmodel_update({"finished_at": issue.closed_at, "updated_at": utcnow()})
    if abandoned:
        mark_wontfix(session, task)
