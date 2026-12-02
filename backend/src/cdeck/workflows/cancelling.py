"""Cancelling Runs, and what goes with them when their Task does (ADR-0015, ADR-0019).

Cancel is the only early end of an Agent step: cdeck writes the `cancel` file of the Attempt, which
the supervisor looks for, and marks the Run Cancelled at once, so that nothing waits on the step.
"""

import shutil
from pathlib import Path

from sqlmodel import Session, col, delete, select

from cdeck.board.models import Task, utcnow
from cdeck.workflows import records
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Attempt, Run, Step

# Who Cancelled a Run, as stored in `Run.cancelled_by`.
USER = "user"
TASK_DONE = "task_done"
TASK_DELETED = "task_deleted"
OTHER = "other"  # a Run whose step was ended by a `cancel` file not saying the user wrote it

# What `Session.info` holds, as (run id, task id), for each Run cancelled by something other than
# the user in a transaction: a Notification is due once that commits (see Runs).
NOTIFY_KEY = "cancelled_runs_to_notify"


def cancel_run(db: Session, run: Run, by: str) -> None:
    """End an unfinished Run: its step is told to stop, and the Run, that Step and its Attempt are
    Cancelled, by `by`. The caller owns the transaction.
    """
    assert run.id is not None
    now = utcnow()
    steps = db.exec(
        select(Step).where(Step.run_id == run.id, col(Step.state).in_(("running", "waiting")))
    ).all()
    for step in steps:
        step.state, step.finished_at = "cancelled", now
        step.waiting_limits = None  # a step waiting to start has no Attempt, and now none will
        step.waiting_for = step.waiting_reset = None
        db.add(step)
        for attempt in db.exec(
            select(Attempt).where(Attempt.step_id == step.id, Attempt.state == "running")
        ):
            _tell_to_stop(attempt, by)
            attempt.state, attempt.finished_at = "cancelled", now
            db.add(attempt)
    run.state, run.finished_at, run.cancelled_by = "cancelled", now, by
    db.add(run)
    if by not in (USER, TASK_DELETED):  # a deleted Task has nothing a Notification could open
        db.info.setdefault(NOTIFY_KEY, []).append((run.id, run.task_id))


def cancel_unfinished_runs(db: Session, task_id: int, by: str) -> None:
    """Cancel the Task's unfinished Run, if it has one."""
    query = select(Run).where(Run.task_id == task_id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    for run in db.exec(query).all():
        cancel_run(db, run, by)


def delete_runs(db: Session, task_id: int) -> None:
    """Cancel the Task's unfinished Run and forget all its Runs, with the records of their Attempts
    that no supervisor is still writing: one that was told to stop is left its directory. The
    caller owns the transaction.
    """
    runs = db.exec(select(Run).where(Run.task_id == task_id)).all()
    for run in runs:
        if run.state in UNFINISHED_RUN_STATES:
            cancel_run(db, run, TASK_DELETED)
    for run in runs:
        steps = db.exec(select(Step.id).where(Step.run_id == run.id)).all()
        attempts = db.exec(select(Attempt).where(col(Attempt.step_id).in_(steps))).all()
        live = False
        for attempt in attempts:
            directory = Path(attempt.directory)
            if records.supervisor_alive(attempt.supervisor_pid, directory):
                live = True
            else:
                shutil.rmtree(directory, ignore_errors=True)
        if not live:
            shutil.rmtree(records.runs_directory() / str(run.id), ignore_errors=True)
        db.exec(delete(Attempt).where(col(Attempt.step_id).in_(steps)))  # type: ignore[call-overload]
        db.exec(delete(Step).where(col(Step.run_id) == run.id))  # type: ignore[call-overload]
        db.delete(run)
    db.flush()


def project_has_unfinished_run(db: Session, project_id: int) -> bool:
    query = (
        select(Run.id)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Task.project_id == project_id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    )
    return db.exec(query).first() is not None


def _tell_to_stop(attempt: Attempt, by: str) -> None:
    directory = Path(attempt.directory)
    if directory.is_dir():
        # The file says who asked for it, which the observer reads to know whether to notify.
        (directory / "cancel").write_text(
            records.USER_CANCEL if by == USER else by, encoding="utf-8"
        )
