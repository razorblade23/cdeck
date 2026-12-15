"""Sync's reading of merged Pull requests: a Pull request merged from a Task's branch moves the
Task to Done, Linked or Local (ADR-0036). A Pull request closed without merging changes nothing.

Only the Tasks not in Done that have a branch are asked about, all in as few `gh` calls as the
branches need. Failing to read them fails nothing else: the next Sync asks again. Sync only reads.

A Pull request is the Task's own only if it came from the Project's repo, from the Task's branch,
and was opened after the Task was made, so that a branch name used by an earlier Task does not
finish this one. It must also be merged after the Task last left Done, by any path, so a Task you
reopen stays where you put it. The merge acted on is kept too, for the Card's note and so that a
Parent Task held back is not looked at again.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlmodel import Session, col, select

from cdeck.board import parent_rules
from cdeck.board.models import Task
from cdeck.board.projects import same_repo
from cdeck.board.tasks import place_task
from cdeck.github import GitHub, GitHubError, MergedPullRequest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MergeRead:
    """What Sync read of merged Pull requests: the branch each Task was asked about by its id, and
    what GitHub holds for those branches. Empty if nothing was asked or the read failed.
    """

    asked: dict[int, str] = field(default_factory=dict)
    found: dict[str, tuple[MergedPullRequest, ...]] = field(default_factory=dict)


def branches_to_ask(session: Session, project_id: int) -> dict[int, str]:
    """The branch of each Task of the Project that is not in Done and has one, by Task id."""
    query = select(Task.id, Task.worktree_branch).where(
        Task.project_id == project_id,
        col(Task.column) != "done",
        col(Task.worktree_branch).is_not(None),
    )
    return {task_id: branch for task_id, branch in session.exec(query) if branch}


def read_merges(github: GitHub, repo: str, asked: dict[int, str]) -> MergeRead:
    """Ask GitHub about the branches. A failure is logged and leaves nothing read."""
    if not asked:
        return MergeRead()
    try:
        return MergeRead(asked, github.merged_pull_requests(repo, set(asked.values())))
    except GitHubError as error:
        logger.warning("Sync could not read the merged Pull requests of %s: %s", repo, error)
        return MergeRead()


def finish_merged(session: Session, project_id: int, repo: str, read: MergeRead) -> list[int]:
    """Act on the merges read, on the Project's Tasks asked about, read afresh. Returns the ids of
    the Tasks moved to Done, whose Worktrees Sync is then to remove.
    """
    if not read.asked:
        return []
    query = select(Task).where(Task.project_id == project_id, col(Task.id).in_(read.asked))
    finished: list[int] = []
    for task in _deepest_first(session, project_id, list(session.exec(query))):
        branch = read.asked[task.id]
        if task.worktree_branch != branch:  # changed since it was asked
            continue
        merged = _newest_of_its_own(task, repo, read.found.get(branch, ()))
        if merged is None or merged.url == task.merged_pull_request_url:
            continue
        was_done = task.column == "done"
        finish_for_merge(session, task, merged)
        if not was_done and task.column == "done":
            finished.append(task.id)
    return finished


def _deepest_first(session: Session, project_id: int, tasks: list[Task]) -> list[Task]:
    """The Tasks with those below another first, so that a Parent Task whose Child Tasks were
    merged in the same Sync finds them in Done.
    """
    rows = session.exec(select(Task.id, Task.parent_id).where(Task.project_id == project_id))
    parents = {task_id: parent_id for task_id, parent_id in rows}

    def depth(task_id: int) -> int:
        seen, level = {task_id}, 0
        while (task_id := parents.get(task_id)) is not None and task_id not in seen:
            seen.add(task_id)
            level += 1
        return level

    return sorted(tasks, key=lambda task: (-depth(task.id), task.id))


def finish_for_merge(session: Session, task: Task, merged: MergedPullRequest) -> None:
    """Record the merge on the Task, and finish it as any finish does: its Claim ends and the
    Tasks it blocked are freed. A Task already in Done is only recorded, as is a Parent Task with
    a Child Task still open, which is neither finished nor lost with its Pull request: its Card
    says the Pull request was merged, and only you may move it.
    """
    task.merged_pull_request_url = merged.url
    session.add(task)
    if task.column == "done" or parent_rules.has_open_below(session, task):
        return
    place_task(session, task, "done", finished_at=merged.merged_at)


def _newest_of_its_own(
    task: Task, repo: str, candidates: tuple[MergedPullRequest, ...]
) -> MergedPullRequest | None:
    made = _utc(task.created_at)
    left = None if task.left_done_at is None else _utc(task.left_done_at)
    own = [
        pull
        for pull in candidates
        if same_repo(pull.head_repo, repo)
        and pull.created_at >= made
        and (left is None or pull.merged_at > left)
    ]
    return max(own, key=lambda pull: pull.merged_at, default=None)


def _utc(moment: datetime) -> datetime:
    # SQLite hands times back without a zone; they were saved as UTC.
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment
