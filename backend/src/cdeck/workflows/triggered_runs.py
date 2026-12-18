"""Triggered Runs (ADR-0018): beginning a Run for each Label you added that has not been carried
out.

Free functions that take the `Runs` instance, as in `run_children`.
"""

from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from cdeck.board import labels, track_workflow
from cdeck.board.errors import DomainError, RuleViolation, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import get_project, require_repo
from cdeck.db import lock_out_other_changes
from cdeck.workflows import admission, files, label_triggers, occupancy, triggered_text
from cdeck.workflows.models import Run, TriggerFiring, TriggerNote

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


def begin_triggered(runs: "Runs", project_id: int) -> None:
    """Begin a Run for each Label you added that has not been carried out, in the order the
    Labels were added, so they Queue in that order behind the cap on Agent steps. A gain that
    can't begin one is dropped, not queued, with a note on the Task's Card.

    A gain on a Linked Task whose Issue can't be read now stays, and is tried at the next Sync
    or start.
    """
    with Session(runs._engine) as db:
        query = (
            select(TriggerFiring.id)
            .where(TriggerFiring.project_id == project_id)
            .order_by(col(TriggerFiring.id))
        )
        ids = list(db.exec(query))
    for firing_id in ids:
        _begin_one_triggered(runs, firing_id)


def _triggered_problem(
    runs: "Runs", db: Session, firing: TriggerFiring
) -> tuple[Task | None, files.WorkflowFile | None, tuple[str, str] | None]:
    """The Task and Workflow a gain would begin a Run of, or why it can't: a code and the
    words for it. The Task is None where it is gone.
    """
    task = db.get(Task, firing.task_id)
    if task is None:
        return None, None, ("task_gone", "The Task is gone.")
    if task.issue_number != firing.issue_number:
        return task, None, ("task_not_linked", "The Task is no longer Linked to the Issue.")
    if labels.set_by_you_at(db, firing.task_id, firing.label) is None:
        return task, None, ("label_gone", "The Label was taken off again.")
    if task.column == "done" or task.issue_state == "closed":
        return task, None, ("task_done", "The Task is in Done.")
    if task.id in occupancy.unfinished_task_ids(db):
        return task, None, ("already_has_a_run", "The Task has an unfinished Run.")
    try:
        workflow = runs._read_workflow(db, task, firing.workflow_id)
    except DomainError as error:
        return task, None, (error.reason, error.message)
    if workflow.trigger_label is None or not workflow.trigger_enabled:
        return task, None, ("trigger_off", "The Workflow no longer has a live Trigger.")
    return task, workflow, None


def _drop_gain(
    runs: "Runs", db: Session, firing: TriggerFiring, task: Task | None, problem
) -> None:
    """Forget a gain that can't begin a Run, leaving a note on the Task's Card if it has one."""
    code, message = problem
    if task is not None:
        workflow = files.read(firing.workflow_id, runs._validation_context(db))
        db.add(
            TriggerNote(
                task_id=task.id,
                workflow_name=workflow.name if workflow else firing.workflow_id,
                label=firing.label,
                reason=code,
                message=f"Label {firing.label!r} was added, but no Run began: {message}",
            )
        )
    db.delete(firing)
    db.commit()
    runs._changed()


def _begin_one_triggered(runs: "Runs", firing_id: int) -> None:
    with Session(runs._engine) as db:
        firing = db.get(TriggerFiring, firing_id)
        if firing is None:
            return
        if label_triggers.is_superseded(db, firing):
            db.delete(firing)  # you took the Label off and added it again: that one counts
            db.commit()
            return
        task, _, problem = _triggered_problem(runs, db, firing)
        if problem is not None:
            lock_out_other_changes(db)
            _drop_gain(runs, db, firing, task, problem)
            return
        assert task is not None
        task_id = task.id  # read now: the Task may be deleted while GitHub and git are asked
        issue = None
        if task.issue_number is not None:  # the Issue is read as the Run begins
            if runs._github is None:
                return
            repo, number = require_repo(get_project(db, task.project_id)), task.issue_number
            db.commit()  # no transaction stays open while GitHub is read
            try:
                issue = triggered_text.read_issue(runs._github, repo, number)
            except UpstreamFailure:
                return  # tried again at the next Sync or start
            except RuleViolation as error:
                lock_out_other_changes(db)
                firing = db.get(TriggerFiring, firing_id)
                if firing is not None:
                    task = db.get(Task, firing.task_id)
                    _drop_gain(runs, db, firing, task, (error.reason, error.message))
                return
        runs._check_merges(db, task_id)  # git is asked before the write lock, not under it
        lock_out_other_changes(db)
        firing = db.get(TriggerFiring, firing_id)
        if firing is None:
            return
        task, workflow, problem = _triggered_problem(runs, db, firing)
        if problem is None:
            try:
                held = triggered_text.held_fields(db, firing, issue)
            except RuleViolation as error:
                problem = (error.reason, error.message)
        if problem is not None or task is None or workflow is None:
            _drop_gain(runs, db, firing, task, problem or ("task_gone", "The Task is gone."))
            return
        assert workflow.document is not None
        run = Run(
            task_id=task.id,
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            workflow=workflow.document,
            **held,
            trigger_label=firing.label,
            trigger_detected_at=firing.detected_at,
            **track_workflow.run_fields(task),
        )
        db.add(run)
        if task.track_awaits_dispatch:  # a Trigger you began is your Approval
            task.track_awaits_dispatch = False
            db.add(task)
        db.delete(firing)
        try:
            db.flush()
        except IntegrityError:  # an unfinished Run begun meanwhile
            db.rollback()
            firing = db.get(TriggerFiring, firing_id)
            if firing is not None:
                _drop_gain(
                    runs, db, firing, task, ("already_has_a_run", "The Task has an unfinished Run.")
                )
            return
        assert run.id is not None
        runs._forget_what_is_due()
        runs._begin_next(db, run, task)
        run_id = run.id
        db.commit()
        runs._do_what_is_due()
        if run.state == "queued":
            admission.try_to_start(runs, db, run_id)
    runs._changed()


def begin_all_triggered(runs: "Runs") -> None:
    """Begin the Runs of every firing still waiting, as after a restart between a Label being
    added and its Run beginning.
    """
    with Session(runs._engine) as db:
        projects = list(db.exec(select(TriggerFiring.project_id).distinct()))
    for project_id in projects:
        runs.begin_triggered(project_id)
