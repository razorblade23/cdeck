"""Sync's reading of merged Pull requests: a Pull request merged from a Task's branch moves the
Task to Done, Linked or Local (ADR-0036). A Pull request closed without merging changes nothing.

The Tasks not in Done that have a branch are asked about, and so are the Unmerged blockers in Done
that hold a waiting Run (ADR-0040) and the ancestors of those with a branch, since a Child Task's
work may be in its Parent Task's Pull request. All go in as few `gh` calls as the branches need.
Only a Pull request merged into the repo's default branch is kept as the merge that frees a Run
(`merged_pull_request_at`, `merge_commit`); any base finishes a Task not in Done.
Failing to read them fails nothing else: the next Sync asks again. Sync only reads.

A Pull request is the Task's own only if it came from the Project's repo, from the Task's branch,
and was opened after the Task was made, so that a branch name used by an earlier Task does not
finish this one. It must also be merged after the Task last left Done, by any path, so a Task you
reopen stays where you put it. The merge acted on is kept too, for the Card's note and so that a
Parent Task held back is not looked at again.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, col, or_, select

from cdeck.board import blockers, merge_finishes_children, parent_rules
from cdeck.board.local_merge import LocalMerge, Merge
from cdeck.board.models import Task, as_utc
from cdeck.board.projects import same_repo
from cdeck.board.task_tree import TaskTree
from cdeck.board.tasks import place_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.github import GitHub, GitHubError
from cdeck.workflows import occupancy, queue_wait

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MergeRead:
    """What Sync read of merged Pull requests: the branch each Task was asked about by its id, and
    what GitHub holds for those branches. Empty if nothing was asked or the read failed.
    """

    asked: dict[int, str] = field(default_factory=dict)
    found: dict[str, tuple[Merge, ...]] = field(default_factory=dict)


def branches_to_ask(session: Session, project_id: int) -> dict[int, str]:
    """The branch, by Task id, of each Task of the Project that has one and is not in Done, or is an
    Unmerged blocker in Done of a waiting Run, or an ancestor of such a blocker.
    """
    wanted = set(_waiting_blockers(session, project_id))
    if wanted:
        tree = TaskTree.load(session, [project_id])
        for task_id in list(wanted):
            wanted.update(tree.ancestors(task_id))
    in_done = col(Task.id).in_(wanted) if wanted else col(Task.id).is_(None)
    query = select(Task.id, Task.worktree_branch).where(
        Task.project_id == project_id,
        col(Task.worktree_branch).is_not(None),
        or_(col(Task.column) != "done", in_done),
    )
    return {task_id: branch for task_id, branch in session.exec(query) if branch}


def _waiting_blockers(session: Session, project_id: int) -> Iterable[int]:
    """The Unmerged blockers in Done of the Runs waiting in the Queue."""
    held = set(session.exec(queue_wait.blockers_of_waiting_runs()))
    return set(blockers.unmerged_in_done(session, [project_id])) & held


def read_merges(github: GitHub, repo: str, asked: dict[int, str]) -> MergeRead:
    """Ask GitHub about the branches. A failure is logged and leaves nothing read."""
    if not asked:
        return MergeRead()
    try:
        return MergeRead(asked, github.merged_pull_requests(repo, set(asked.values())))
    except GitHubError as error:
        logger.warning("Sync could not read the merged Pull requests of %s: %s", repo, error)
        return MergeRead()


def finish_merged(
    session: Session, git: Git, directory: str, project_id: int, repo: str, read: MergeRead
) -> list[int]:
    """Act on the merges read, on the Project's Tasks asked about, read afresh. Returns the ids of
    the Tasks moved to Done, whose Worktrees Sync is then to remove. The Child Tasks a Parent
    Task's merge finishes come first (see `merge_finishes_children`); `directory` is where `git`
    is asked about the commits.
    """
    if not read.asked:
        return []
    query = select(Task).where(Task.project_id == project_id, col(Task.id).in_(read.asked))
    finished: list[int] = []
    for task in _deepest_first(session, project_id, list(session.exec(query))):
        branch = read.asked[task.id]
        if task.worktree_branch != branch:  # changed since it was asked
            continue
        if occupancy.merge_step_holds(session, task.id):
            continue  # its Run finishes it once it has ended; nothing is recorded, so a Sync can
        own = _its_own(task, repo, read.found.get(branch, ()))
        newest = max(own, key=lambda pull: pull.merged_at, default=None)
        into_default = max(
            (pull for pull in own if pull.into_default),
            key=lambda pull: pull.merged_at,
            default=None,
        )
        finishing = newest is not None and (
            newest.url is None or newest.url != task.merged_pull_request_url
        )
        recording = into_default is not None and not _recorded(task, into_default)
        if not finishing and not recording:
            continue
        was_done = task.column == "done"
        children: list[Task] = []
        if finishing and not was_done and newest is not None:
            children = merge_finishes_children.children_in_pull_request(
                session, git, directory, task, newest
            )
            if any(occupancy.merge_step_holds(session, child.id) for child in children):
                continue  # a Run finishes that child; the whole merge is left to a later Sync
        if finishing and newest is not None and was_done:
            # Only recorded: what is open below a Task in Done was left so, or reopened, by you.
            finish_for_merge(session, task, newest)
        elif finishing and newest is not None:
            for child in children:
                finish_for_merge(session, child, newest)
                if child.column == "done":
                    finished.append(child.id)
            finish_for_merge(session, task, newest)
        if into_default is not None:
            record_merge(task, into_default)
            session.add(task)
        if not was_done and task.column == "done":
            finished.append(task.id)
    return finished


def record_for_children_in_done(
    session: Session, git: Git, directory: str, project_id: int, repo: str, read: MergeRead
) -> list[int]:
    """Record a merge into the default branch on the Child Tasks already in Done whose work was in
    the merged Pull request of a Task asked about, at any depth: those its Combine steps put on
    its branch, and what each of those held when combined. Nothing else is done to them. Returns
    the ids recorded.

    Git is asked with no transaction open, so this comes after Sync's own: what is needed is read,
    git asked, and then the write lock taken and each Task read afresh.
    """
    if not read.asked:
        return []
    query = select(Task).where(Task.project_id == project_id, col(Task.id).in_(read.asked))
    merges: list[tuple[int, Merge]] = []
    for task in session.exec(query):
        if task.worktree_branch != read.asked[task.id]:
            continue
        own = _its_own(task, repo, read.found.get(read.asked[task.id], ()))
        newest = max((pull for pull in own if pull.into_default), key=_merged_at, default=None)
        if newest is not None:
            merges.append((task.id, newest))
    if not merges:
        session.rollback()
        return []
    family = merge_finishes_children.FamilyRead.load(session, project_id)
    session.rollback()  # git is asked with no transaction open
    found: list[tuple[int, Merge]] = []
    claimed: set[int] = set()
    for task_id, pull in merges:
        boundary = merge_finishes_children.Boundary(pull.head_commit, pull.merged_at)
        for child_id in family.done_in(git, directory, task_id, boundary):
            if child_id not in claimed:
                claimed.add(child_id)
                found.append((child_id, pull))
    if not found:
        return []
    lock_out_other_changes(session)
    recorded: list[int] = []
    for child_id, pull in found:
        child = session.get(Task, child_id)
        if (
            child is None
            or child.column != "done"
            or child.merged_pull_request_at is not None
            or merge_finishes_children.left_done_after_merge(child, pull)
        ):
            continue  # it changed since it was read
        record_merge(child, pull)
        session.add(child)
        recorded.append(child_id)
    session.commit()
    return recorded


def _merged_at(pull: Merge) -> datetime:
    return pull.merged_at


def _recorded(task: Task, merged: Merge) -> bool:
    at = task.merged_pull_request_at
    return at is not None and as_utc(at) == merged.merged_at


def record_merge(task: Task, merged: Merge) -> None:
    """Keep the merge that frees a Run waiting on the Task: only one into the default branch."""
    task.merged_pull_request_at = merged.merged_at
    task.merge_commit = merged.merge_commit


def _deepest_first(session: Session, project_id: int, tasks: list[Task]) -> list[Task]:
    """The Tasks with those below another first, so that a Parent Task whose Child Tasks were
    merged in the same Sync finds them in Done.
    """
    tree = TaskTree.load(session, [project_id])
    return sorted(tasks, key=lambda task: (-len(tree.ancestors(task.id)), task.id))


def finish_for_merge(session: Session, task: Task, merged: Merge) -> None:
    """Record the merge on the Task, and finish it as any finish does: its Claim ends and the
    Tasks it blocked are freed. A Task already in Done is only recorded, as is a Parent Task with
    a Child Task still open, which is neither finished nor lost with its Pull request: its Card
    says the Pull request was merged, and only you may move it.
    """
    if merged.url is not None:  # a merge made with git has no Pull request
        task.merged_pull_request_url = merged.url
    if merged.into_default:
        record_merge(task, merged)
    session.add(task)
    if task.column == "done" or parent_rules.has_open_below(session, task):
        return
    place_task(session, task, "done", finished_at=merged.merged_at)


def _its_own(task: Task, repo: str, candidates: tuple[Merge, ...]) -> list[Merge]:
    return own_merges(task.created_at, task.left_done_at, repo, candidates)


def own_merges(
    created_at: datetime,
    left_done_at: datetime | None,
    repo: str,
    candidates: tuple[Merge, ...],
) -> list[Merge]:
    """Of the merged Pull requests found for a Task's branch, those that are the Task's own, given
    when the Task was made and when it last left Done, as Sync reads them. A merge cdeck made
    itself is the Task's own, as it was made just now.
    """
    made = as_utc(created_at)
    left = None if left_done_at is None else as_utc(left_done_at)
    return [
        pull
        for pull in candidates
        if isinstance(pull, LocalMerge)
        or (
            same_repo(pull.head_repo, repo)
            and pull.created_at >= made
            and (left is None or pull.merged_at > left)
        )
    ]
