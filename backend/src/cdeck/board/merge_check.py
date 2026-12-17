"""The git check of an Unmerged blocker (ADR-0040): is the tip of the branch of a Task in Done in
the history of the commit a new Worktree would start at? If so the Task stops holding Runs back.

git is slow and may reach for the network, so it is asked with no transaction open and never at
the observer's looks: the observer reads the stored answer. The check runs at each Sync, on the
same interval for a Project with no repo (`sync_in_background`), before a Dispatch or a Trigger
begins a Run, after a Follow-on Run's transaction is committed, and when a Task is finished. Both
answers are stored, so that a branch that got commits after it was found merged holds Runs again.
Should git not tell, as when it can't be reached or the branch is gone, the answer stays as it was.
"""

import logging
from collections.abc import Collection

from sqlmodel import Session, col, select

from cdeck.board import blockers
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError
from cdeck.workflows.models import Run, Step

logger = logging.getLogger(__name__)


def check_waiting(session: Session, git: Git, project_id: int) -> list[int]:
    """Check the Unmerged blockers in Done that hold a Run waiting in the Queue. Returns the ids
    of those whose stored answer changed.
    """
    waiting = select(Run.task_id).where(
        Run.state == "queued",
        col(Run.parent_run_id).is_(None),
        col(Run.id).not_in(select(Step.run_id)),
    )
    held = select(blockers.TaskBlocker.blocker_id).where(
        col(blockers.TaskBlocker.task_id).in_(waiting)
    )
    return check(session, git, project_id, set(session.exec(held)))


def check_blockers_of(session: Session, git: Git, task_id: int) -> list[int]:
    """Check the Unmerged blockers in Done of one Task, as when a Run is begun on it."""
    task = get_task(session, task_id)
    wanted = session.exec(
        select(blockers.TaskBlocker.blocker_id).where(col(blockers.TaskBlocker.task_id) == task_id)
    )
    return check(session, git, task.project_id, set(wanted))


def check(session: Session, git: Git, project_id: int, task_ids: Collection[int]) -> list[int]:
    """Check those of the Tasks that sit in Done with a branch of their own, that you did not put
    there and whose Pull request was not seen merged, whatever was stored of them before: a branch
    that got commits after it was found merged is Unmerged again. Returns the ids of those found
    merged now. Where git can't be read, or the branch is gone, the stored answer stays as it was,
    and nothing is raised for git failing.
    """
    branches = _to_check(session, project_id, set(task_ids))
    if not branches:
        session.rollback()
        return []
    directory = get_project(session, project_id).working_dir
    session.rollback()  # git is asked with no transaction open
    try:
        base = git.default_base(directory)
        refs = git.refs(directory)
    except GitError as error:
        logger.warning("Could not check whether branches are merged in %s: %s", directory, error)
        return []
    answers: dict[int, bool] = {}
    for task_id, branch in branches.items():
        tip = refs.get(f"refs/heads/{branch}")
        # `commit_contains` is False for a failure to read too, so both commits must be there.
        if tip and git.has_commit(directory, base) and git.has_commit(directory, tip):
            answers[task_id] = git.commit_contains(directory, base, tip)
    if not answers:
        return []
    lock_out_other_changes(session)
    found = []
    for task_id, merged in answers.items():
        task = session.get(Task, task_id)
        if task is None or task.column != "done" or task.worktree_branch != branches[task_id]:
            continue  # it changed since it was asked
        if task.done_by_user or task.merged_pull_request_at is not None:
            continue
        if task.branch_in_default != merged:
            task.branch_in_default = merged
            session.add(task)
            found.append(task_id)
    session.commit()
    return found


def _to_check(session: Session, project_id: int, wanted: set[int]) -> dict[int, str]:
    """The branch of each wanted Task whose merge git is to be asked about."""
    query = select(Task.id, Task.worktree_branch).where(
        col(Task.id).in_(wanted),
        Task.project_id == project_id,
        Task.column == "done",
        col(Task.worktree_branch).is_not(None),
        col(Task.done_by_user).is_(False),
        col(Task.merged_pull_request_at).is_(None),
    )
    return {task_id: branch for task_id, branch in session.exec(query) if branch}
