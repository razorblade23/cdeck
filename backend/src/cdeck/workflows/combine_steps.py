"""Combine steps (ADR-0029): merging the branches of the Completed Child Runs onto the Parent
Task's branch.

Free functions that take the `Runs` instance, as in `run_children`.
"""

from typing import TYPE_CHECKING, Any, NamedTuple

from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken
from cdeck.board.worktrees import needs_new_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import BranchNotRestored, GitError, MergeConflict
from cdeck.workflows import delegating, occupancy
from cdeck.workflows.models import Run, Step, WaitingFor

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


def carry_out_combine_step(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Merge the branches of the Completed Child Runs onto the Parent Task's branch, in its
    Worktree, made now if it has none, and carry the Run on, or fail the step. Whether
    anything changed.

    The step waits like an Agent step that changes files: for a cancelled step of the Task to
    stop, for the Task's Session to end and for the Project's turn to make the Worktree. It
    runs no Agent, so it takes no place under the cap. The merge is made while the write lock
    is held, so that a Cancel waits for it and never meets half of it.
    """
    from cdeck.workflows.runs import _definition, _Look  # here: `runs` imports this module

    definition = _definition(run, step.key)
    look = _Look(step.id, step.started_at)  # a Retry since makes this look stale
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    waiting: WaitingFor | None = None
    failure: tuple[str, str | None] | None = None
    if not project.parallel_sessions:
        failure = ("parallel_sessions_off", None)
    elif occupancy.has_stopping_step(db, task.id):
        waiting = "stopping"
    elif runs._session_holds(task):
        waiting = "session"
    elif needs_new_worktree(project, task):
        try:
            runs._make_worktree(db, task, run)
        except TurnTaken:
            db.rollback()
            waiting = "worktree"
        except RuleViolation as error:
            failure = ("worktree_failed", error.message)
    lock_out_other_changes(db)
    runs._forget_what_is_due()
    db.refresh(run)
    db.refresh(step)
    if run.state not in ("queued", "running") or step.state != "running" or look.is_stale(step):
        db.rollback()
        return False
    output: dict[str, Any] | None = None
    if failure is None and waiting is None:
        try:  # as the database is now, which a request may have changed meanwhile
            output = _combine(runs, db, run, definition, get_task(db, run.task_id), project)
        except _BadCombine as error:
            failure = (error.reason, str(error))
    if waiting is not None:
        if (run.state, step.waiting_for) == ("queued", waiting):
            db.rollback()
            return False
        run.state, step.waiting_for, step.waiting_reset = "queued", waiting, None
    elif failure is not None:
        step.clear_waiting()
        runs._fail_step(run, step, *failure)
    else:
        step.clear_waiting()
        step.output = output
        step.state, step.finished_at = "succeeded", utcnow()
        run.state = "running"
        runs._begin_next(db, run, get_task(db, run.task_id))
    db.commit()
    runs._do_what_is_due()
    return True


def _combine(
    runs: "Runs", db: Session, run: Run, definition: dict[str, Any], task: Task, project: Project
) -> dict[str, Any]:
    """Merge, in list order, the tips of the Completed Child Runs of the Delegate step the
    Join names that no other Completed child's tip holds, onto the Task's branch, and what
    the step gives: `combined`, `left_out`, `branch` and `tip`. Raises `_BadCombine`, having
    changed nothing, naming why it can't.
    """
    directory = project.working_dir
    from cdeck.workflows.runs import _definition, _named  # here: `runs` imports this module

    join = _definition(run, definition["join"])
    listed = delegating.listed_children(runs, db, run, join["delegate"])
    children = [
        (index, child)
        for index, child in listed
        if child is not None and child.state == "completed"
    ]
    # Cancelled children, and those whose Run is gone, are left out.
    left_out = [
        (index, child) for index, child in listed if child is None or child.state == "cancelled"
    ]
    found: list[_ChildTip] = []
    for index, child in children:
        branch = (get_task(db, child.task_id).worktree_branch) if child.task_id else None
        tip = child.end_commit
        try:
            held = bool(branch and tip and runs._git.branch_contains(directory, branch, tip))
        except GitError as error:
            raise _BadCombine(
                "base_unavailable", f"The branch {branch} could not be read: {error}"
            ) from error
        if not held or branch is None or tip is None:
            raise _BadCombine(
                "base_unavailable",
                f"The branch {branch or '(none)'} of {_named(child)} no longer holds the "
                "commit its Run Completed with.",
            )
        found.append(_ChildTip(index, child, branch, tip))
    try:
        leaves = [
            mine.tip
            for mine in found
            if not any(
                runs._git.commit_contains(directory, other.tip, mine.tip)
                and (other.tip != mine.tip or other.index < mine.index)
                for other in found
                if other.index != mine.index
            )
        ]
        assert task.worktree_path is not None and task.worktree_branch is not None
        unfinished = runs._git.unfinished_work(task.worktree_path)
        if unfinished is not None:
            raise _BadCombine(
                "worktree_dirty",
                f"The Worktree of {task.worktree_branch}: {unfinished}",
            )
        runs._git.merge_commits(task.worktree_path, leaves)
        tip = runs._git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
    except MergeConflict as error:
        child_branch = next((c.branch for c in found if c.tip == error.commit), error.commit)
        raise _BadCombine(
            "combine_conflict",
            f"Merging {child_branch} onto {task.worktree_branch} conflicts in: "
            f"{', '.join(error.paths)}.",
        ) from error
    except BranchNotRestored as error:
        raise _BadCombine("branch_not_restored", str(error)) from error
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return {
        "combined": [_combined_entry(c.index, c.run, c.tip) for c in found],
        "left_out": [_combined_entry(index, child) for index, child in left_out],
        "branch": task.worktree_branch,
        "tip": tip,
    }


class _ChildTip(NamedTuple):
    """A Completed Child Run a Combine step merges: its place in the list, the Run, its Task's
    branch and the commit the Run Completed with.
    """

    index: int
    run: Run
    branch: str
    tip: str


def _combined_entry(index: int, child: Run | None, commit: str | None = None) -> dict[str, Any]:
    """How a Combine step lists a Child Run it combined or left out; one whose Run is gone has
    only its place. A combined one holds the `commit` its Run ended with.
    """
    if child is None:
        return {
            "index": index,
            "task_id": None,
            "run_id": None,
            "issue_number": None,
            "title": None,
        }
    return {
        "index": index,
        "task_id": child.task_id,
        "run_id": child.id,
        "issue_number": child.issue_number,
        "title": child.issue_title or child.task_title,
        **({} if commit is None else {"commit": commit}),
    }


class _BadCombine(Exception):
    """A Combine step can't merge: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
