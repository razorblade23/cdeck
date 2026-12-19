"""Cancelling Runs, and what goes with them when their Task does (ADR-0015, ADR-0019).

Cancel is the only early end of an Agent step: cdeck writes the `cancel` file of the Attempt, which
the supervisor looks for, and marks the Run Cancelled at once. The Agent may go on for a while yet,
so the supervisor is noted (StoppingAgent), and the step counts as running until it has gone (see
`occupancy`). What the Agent reported it used is recorded on the Attempt then, as the observer
looks only at unfinished Runs for outcomes.

git is not asked here. A Combine step that has the branch to put back (ADR-0038) keeps its
`combining`, by which `Runs` finds it and does that once the Agent has stopped, and until then it
counts as stopping (see `occupancy`).
"""

import contextlib
import shutil
from pathlib import Path

from sqlmodel import Session, col, delete, select

from cdeck.board.blockers import TaskBlocker
from cdeck.board.labels import WONTFIX, TaskLabel
from cdeck.board.models import Task, utcnow
from cdeck.workflows import created_tasks, occupancy, queue_wait, records, run_blockers
from cdeck.workflows.branch_merging import combining_of, set_combining
from cdeck.workflows.models import (
    UNFINISHED_RUN_STATES,
    Attempt,
    Run,
    Step,
    StoppingAgent,
)

# Who Cancelled a Run, as stored in `Run.cancelled_by`.
USER = "user"
TASK_DONE = "task_done"
TASK_DELETED = "task_deleted"
OTHER = "other"  # a Run whose step was ended by a `cancel` file not saying the user wrote it
# A Failed Child Run whose Task was finished without it: the Parent Run goes on without it.
GIVEN_UP = "given_up"
# A stacked Child Run whose blocker was Cancelled, and so can never build on it (ADR-0024).
BLOCKER_CANCELLED = "blocker_cancelled"
# A Child Run ended because its Parent Run was Cancelled; a Retry of the Parent may bring it back.
PARENT_CANCELLED = "parent_cancelled"
# A Run waiting for its Task's blockers, one of which was dropped as `wontfix` (ADR-0039).
BLOCKER_DROPPED = "blocker_dropped"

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
        at_gate = run.state == "at_gate" and step.state == "waiting"
        step.state, step.finished_at = "cancelled", now
        step_changes_files = occupancy.step_changes_files(step, run)
        step.waiting_limits = None  # a step waiting to start has no Attempt, and now none will
        step.clear_waiting()
        db.add(step)
        running = db.exec(
            select(Attempt).where(Attempt.step_id == step.id, Attempt.state == "running")
        ).all()
        if (at := combining_of(step)) is not None and (
            by == TASK_DELETED or (at_gate and by == TASK_DONE)
        ):
            # All was merged, and the user finished the Task with that on its branch; or the Task
            # is gone, and its branch with it. git is not asked, so the branch stays as it is.
            if by == TASK_DONE:
                step.failure_message = (
                    f"cdeck left {at.branch} as it is. It was at {at.start} before the step."
                )
            set_combining(step, None)
        for attempt in running:
            _tell_to_stop(attempt, by)
            _note_stopping(db, run.task_id, attempt, step_changes_files)
            attempt.state, attempt.finished_at = "cancelled", now
            db.add(attempt)
    run.state, run.finished_at, run.cancelled_by = "cancelled", now, by
    db.add(run)
    # A deleted Task has nothing a Notification could open, and a Run left to wait on a Cancelled
    # blocker is no news beside that blocker.
    if by not in (USER, TASK_DELETED, BLOCKER_CANCELLED, PARENT_CANCELLED):
        db.info.setdefault(NOTIFY_KEY, []).append((run.id, run.task_id))
    # A Parent Run takes its unfinished Child Runs with it (ADR-0024); a Child Run, cancelled,
    # leaves its Parent Run as it is.
    children = db.exec(
        select(Run).where(Run.parent_run_id == run.id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    ).all()
    for child in children:
        cancel_run(db, child, PARENT_CANCELLED)
    cancel_dependants(db, run)


def cancel_dependants(db: Session, run: Run) -> None:
    """Cancel the unfinished Child Runs that build on a Cancelled Run, whether it is their only
    blocker or one of several, and so, as each is Cancelled in turn, those stacked on them: a
    Child Run can't wait for a blocker that will never Complete. (One whose blocker Failed waits
    for its Retry.) The caller owns the transaction.
    """
    for dependant in run_blockers.dependants_of(db, run):
        cancel_run(db, dependant, BLOCKER_CANCELLED)


def cancel_runs_waiting_for_dropped(db: Session, blocker: Task) -> None:
    """Cancel every Run waiting for the Task as a blocker, if the Task is in Done as `wontfix`:
    its work will never exist. Called wherever either half of that pair can come true, in the same
    transaction. A waiting Run is Queued, has reached no Step and is no Child Run; one that has
    begun, or is a Child Run, is left alone. The caller owns the transaction.
    """
    if blocker.column != "done":
        return
    dropped = db.exec(
        select(TaskLabel.id).where(TaskLabel.task_id == blocker.id, col(TaskLabel.key) == WONTFIX)
    ).first()
    if dropped is None:
        return
    for run in runs_waiting_for(db, blocker.id):
        run.dropped_blocker_id, run.dropped_blocker_title = blocker.id, blocker.title
        cancel_run(db, run, BLOCKER_DROPPED)


def runs_waiting_for(db: Session, blocker_id: int) -> list[Run]:
    """The waiting Runs of the Tasks the Task blocks: those Cancelled once it is dropped."""
    waiting_tasks = select(TaskBlocker.task_id).where(TaskBlocker.blocker_id == blocker_id)
    return list(db.exec(queue_wait.waiting_runs().where(col(Run.task_id).in_(waiting_tasks))))


def _unfinished_runs_of(db: Session, task_id: int):
    query = select(Run).where(Run.task_id == task_id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    return db.exec(query)


def unfinished_run_of(db: Session, task_id: int) -> Run | None:
    """The Task's unfinished Run, if it has one."""
    return _unfinished_runs_of(db, task_id).first()


def give_up_failed_runs(db: Session, task_id: int) -> None:
    """Cancel the Task's Failed Child Runs whose Parent Run is unfinished, and so, as for any
    Cancelled one, what builds on them: the Task is finished without them, so the Parent Run's
    Join is not to wait for a Retry that is refused. The caller owns the transaction.
    """
    failed = db.exec(
        select(Run).where(
            Run.task_id == task_id, Run.state == "failed", col(Run.parent_run_id).is_not(None)
        )
    ).all()
    for run in failed:
        parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
        if parent is None or parent.state not in UNFINISHED_RUN_STATES:
            continue
        run.state, run.cancelled_by, run.finished_at = "cancelled", GIVEN_UP, utcnow()
        db.add(run)
        cancel_dependants(db, run)


def cancel_unfinished_runs(db: Session, task_id: int, by: str) -> None:
    """Cancel the Task's unfinished Run, if it has one."""
    for run in _unfinished_runs_of(db, task_id).all():
        cancel_run(db, run, by)


def delete_runs(db: Session, task_id: int) -> None:
    """Cancel the Task's unfinished Run, and every unfinished Child Run that builds on one of its
    Runs, whatever state that had, and forget all its Runs, with the records of their Attempts
    that no supervisor is still writing: one that was told to stop is left its directory. The
    caller owns the transaction.

    A step of the Task that is still stopping goes on counting as running, though no longer of
    this Task, whose id a later one may be given.
    """
    runs = db.exec(select(Run).where(Run.task_id == task_id)).all()
    for run in runs:
        if run.state in UNFINISHED_RUN_STATES:
            cancel_run(db, run, TASK_DELETED)
        else:
            # Whatever state it ended in, what builds on its work can't go on without it.
            cancel_dependants(db, run)
    # A Run's id is given out again, so a Child Run must not keep the id of a Parent Run gone.
    for child in db.exec(
        select(Run).where(col(Run.parent_run_id).in_([run.id for run in runs]))
    ).all():
        child.parent_run_id = None
        db.add(child)
    created_tasks.forget_runs(db, [run.id for run in runs])
    run_blockers.forget_runs(db, [run.id for run in runs])
    for run in runs:
        steps = db.exec(select(Step.id).where(Step.run_id == run.id)).all()
        attempts = db.exec(select(Attempt).where(col(Attempt.step_id).in_(steps))).all()
        for attempt in attempts:
            directory = Path(attempt.directory)
            if not records.supervisor_alive(attempt.supervisor_pid, directory):
                # Before the record goes, as the path to it is in the record.
                records.remove_left_temporary_directory(directory)
                shutil.rmtree(directory, ignore_errors=True)
        # Only if empty: it may hold the record of a deleted Run that had this id, whose
        # supervisor may still be writing it.
        with contextlib.suppress(OSError):
            (records.runs_directory() / str(run.id)).rmdir()
        db.exec(delete(Attempt).where(col(Attempt.step_id).in_(steps)))  # type: ignore[call-overload]
        db.exec(delete(Step).where(col(Step.run_id) == run.id))  # type: ignore[call-overload]
        db.delete(run)
    for stopping in db.exec(select(StoppingAgent).where(StoppingAgent.task_id == task_id)).all():
        stopping.task_id = None
        db.add(stopping)
    db.flush()


def project_has_unfinished_run(db: Session, project_id: int) -> bool:
    query = (
        select(Run.id)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Task.project_id == project_id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    )
    return db.exec(query).first() is not None


def forget_stopped(db: Session) -> list[int | None]:
    """Forget the cancelled steps that have stopped, recording on each one's Attempt what its
    outcome reports it used, and return the Task id of each, None for one whose Task is gone. The
    caller owns the transaction.
    """
    stopped = [a for a in db.exec(select(StoppingAgent)) if not occupancy.is_stopping(a)]
    for agent in stopped:
        _record_from_outcome(db, agent)
        db.delete(agent)
    return [agent.task_id for agent in stopped]


def _record_from_outcome(db: Session, agent: StoppingAgent) -> None:
    """Copy onto the cancelled Attempt the facts of its outcome, which is written by now if it
    ever will be. Only the facts, and the conversation id where the Agent gives it late: the
    Attempt stays Cancelled, however the outcome says it ended.
    """
    if agent.task_id is None:
        # The Attempt went with its Task, and a later one may have been given the same directory.
        return
    outcome = records.read_json(Path(agent.directory), "outcome.json")
    if outcome is None:
        return
    attempt = db.exec(select(Attempt).where(Attempt.directory == agent.directory)).one()
    facts = outcome.get("facts") or {}
    attempt.record_facts(facts)
    if attempt.conversation_id is None and attempt.backend is None:
        attempt.conversation_id = facts.get("conversation_id")  # which Codex gives late
    db.add(attempt)


def _note_stopping(db: Session, task_id: int, attempt: Attempt, changes_files: bool) -> None:
    if attempt.supervisor_pid is None:
        return  # no supervisor was started, so nothing goes on
    task = db.get(Task, task_id)
    assert task is not None  # a Task's Runs are cancelled before it is deleted
    db.add(
        StoppingAgent(
            project_id=task.project_id,
            task_id=task_id,
            supervisor_pid=attempt.supervisor_pid,
            directory=attempt.directory,
            backend=attempt.backend,
            changes_files=changes_files,
        )
    )


def _tell_to_stop(attempt: Attempt, by: str) -> None:
    directory = Path(attempt.directory)
    if directory.is_dir():
        # The file says who asked for it, which the observer reads to know whether to notify.
        (directory / "cancel").write_text(
            records.USER_CANCEL if by == USER else by, encoding="utf-8"
        )
