"""The owed finish of a Merge step (ADR-0042): the Task of a Run that recorded a merge is finished
once the Run has ended, however it ended, as moving a Task to Done would Cancel a Run still
going. A front verb of the package (ADR-0056), not a hook of the context: it asks the context only
for `engine`, `git`, `github`, `session_host` and `changed`.
"""

import logging
from typing import TYPE_CHECKING

from sqlmodel import Session, col, select

from cdeck.board import merging
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.db import lock_out_other_changes
from cdeck.workflows.merge_step import deciding
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run, Step

if TYPE_CHECKING:
    from cdeck.workflows.run_context import AgentSteps

logger = logging.getLogger(__name__)


def finish_owed(ctx: "AgentSteps") -> bool:
    """Finish each Task whose Run recorded a merge once that Run has ended, however it ended
    (Completed, Failed or Cancelled), as a Sync would on finding the merge: the combined Child
    Tasks, the Worktrees and the Queue are looked at too. Idempotent, and left to the next
    Sync where GitHub can't be read back. Whether any Task was finished.
    """
    if ctx.session_host is None or ctx.github is None:
        return False
    with Session(ctx.engine) as db:
        query = (
            select(Step.id)
            .join(Run, col(Run.id) == Step.run_id)
            .where(Step.finish_owed, col(Run.state).not_in(UNFINISHED_RUN_STATES))
        )
        owed = [step_id for step_id in db.exec(query) if step_id is not None]
    finished = False
    for step_id in owed:
        try:
            with Session(ctx.engine) as db:
                finished |= _finish_task(ctx, db, step_id)
        except Exception:
            logger.exception("Finishing the Task of the Merge step %s", step_id)
    if finished:
        ctx.changed()
    return finished


def _finish_task(ctx: "AgentSteps", db: Session, step_id: int) -> bool:
    """Finish the Task of one Merge step that recorded a merge, then clear what says it is
    owed. Whether the Task was finished.
    """
    github, host = ctx.github, ctx.session_host
    assert github is not None and host is not None
    step = db.get(Step, step_id)
    run = db.get(Run, step.run_id) if step else None
    task = db.get(Task, run.task_id) if run else None
    if step is None or run is None or task is None:
        return _settled(db, step_id, False)
    stored = deciding.stored_output(step.output)
    project = get_project(db, task.project_id)
    repo, branch, task_id = project.github_repo, task.worktree_branch, task.id
    db.commit()  # no transaction stays open while GitHub is asked
    if not (stored and repo and branch and task_id):
        return _settled(db, step_id, False)
    pull = merging.read_back(github, repo, branch, stored.url)
    merged = merging.Merged(stored.url, stored.head, stored.method, stored.merge_commit, pull)
    done = merging.finish_after_merge(db, ctx.git, host, ctx.changed, task_id, merged)
    _settled(db, step_id, done.finished)
    return done.finished


def _settled(db: Session, step_id: int, finished: bool) -> bool:
    """The Task is owed nothing more by the Step: what a later Sync finds, it finishes."""
    lock_out_other_changes(db)
    step = db.get(Step, step_id)
    if step is not None and step.finish_owed:
        step.finish_owed = False
        db.add(step)
    db.commit()
    return finished
