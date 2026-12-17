"""The git check of an Unmerged blocker (ADR-0040): is the tip of the branch of a Task in Done in
the history of the commit a new Worktree would start at? If so the Task stops holding Runs back.

git is slow and may reach for the network, so it is asked with no transaction open and never at
the observer's looks: the observer reads the stored answer. The check runs at each Sync, on the
same interval for a Project with no repo (`sync_in_background`), when a Run is begun on a Task with
such a blocker, and when a Task is finished. Only a positive answer is stored. Should git not
tell, as when it can't be reached, the answer stays as it was, and a branch that is gone is never
found merged: only a Pull request merged says so then.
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
    of those found merged.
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
    """Check those of the Tasks that are Unmerged, in Done, and ask git whether their branch is in
    the default branch. Returns the ids found so, saved. Nothing is raised for git failing.
    """
    unmerged = set(blockers.unmerged_in_done(session, [project_id])) & set(task_ids)
    if not unmerged:
        session.rollback()
        return []
    branches = {
        task.id: task.worktree_branch
        for task in session.exec(select(Task).where(col(Task.id).in_(unmerged)))
    }
    directory = get_project(session, project_id).working_dir
    session.rollback()  # git is asked with no transaction open
    try:
        base = git.default_base(directory)
        refs = git.refs(directory)
    except GitError as error:
        logger.warning("Could not check whether branches are merged in %s: %s", directory, error)
        return []
    merged = [
        task_id
        for task_id, branch in branches.items()
        if (tip := refs.get(f"refs/heads/{branch}")) and git.commit_contains(directory, base, tip)
    ]
    if not merged:
        return []
    lock_out_other_changes(session)
    found = []
    for task_id in merged:
        task = session.get(Task, task_id)
        if task is None or task.column != "done" or task.worktree_branch != branches[task_id]:
            continue  # it changed since it was asked
        task.branch_in_default = True
        session.add(task)
        found.append(task_id)
    session.commit()
    return found
