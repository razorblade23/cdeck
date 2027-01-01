"""Take on (ADR-0082): you move a Task out of Intake, and by the same press approve the Run that
follows, as a Dispatch does, for the text you had in view.

What follows is read by `plan`, both to say it before the press and to do it:

- no Assessment: the Project's Triage Workflow;
- an Assessment: the Workflow of the Task's Track, where the Track starts when taken on;
- a Parent Task: nothing, and every Task below it in Intake is taken on with it.

A Workflow that can't run never keeps a Task in Intake: the Task is taken on, and the plan says why
no Run begins.

`take_ons` calls `take_on` in a thread of its own, once the press has been answered.

Free functions that take `Runs`.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from sqlmodel import Session

from cdeck import stopwatch
from cdeck.board import intake, kept_issues, tasks
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.routing import HUMAN
from cdeck.board.task_lookup import TaskIdentity, get_same_task, get_task, identity_of
from cdeck.board.task_tree import TaskTree
from cdeck.board.track_workflow import resolve, routed, run_fields
from cdeck.db import lock_out_other_changes
from cdeck.github import GitHub
from cdeck.workflows import approval, files, task_text
from cdeck.workflows.models import Run
from cdeck.workflows.runs import Runs

# A Task as it is while it stays in Intake: which Task it is, and when it last left Done. One that
# is finished and comes back has another, and what was pressed or said before is not about it.
Stay = tuple[TaskIdentity, datetime | None]


def stay_of(task: Task) -> Stay:
    return (identity_of(task), task.left_done_at)


def _get_pressed(db: Session, task_id: int, stay: Stay) -> Task:
    """The Task you pressed, refusing one that has left Intake since, also if it came back."""
    task = get_same_task(db, task_id, stay[0])
    if stay_of(task) != stay:
        raise intake.not_in_intake(task)
    return task


@dataclass(frozen=True)
class Plan:
    """What taking a Task on with triage does beyond moving it: the Workflow it begins, or why it
    begins none.
    """

    workflow: files.WorkflowFile | None
    no_run_reason: str | None
    takes_along: tuple[int, ...]  # the ids of the Tasks below it that are taken on with it


def check_in_intake(db: Session, task: Task) -> None:
    """Refuse a Task that is not in Intake, or is there only with its Parent Task, through which
    it is taken on.
    """
    assert task.id is not None
    holder = intake.holder(db, task)
    if holder is None:
        raise intake.not_in_intake(task)
    if holder.id != task.id:
        refused = intake.refusal(db, task)
        assert refused is not None
        raise refused


def plan(runs: Runs, db: Session, task: Task) -> Plan:
    assert task.id is not None
    tree = TaskTree.load(db, [task.project_id])
    below = tree.descendants(task.id)
    along = tuple(
        sorted(i for i in below if (node := tree.node(i)) is not None and node.column == "intake")
    )
    if below:
        return Plan(
            None,
            "It is a Parent Task, so it is already broken down and no Run begins.",
            along,
        )
    project: Project = get_project(db, task.project_id)
    found = routed(task, project)
    # A `human` Track has no switch: `resolve` says why it runs nothing.
    if found is not None and found.track.workflow != HUMAN and not found.track.start_when_taken_on:
        return Plan(
            None,
            f"Start when taken on is off for the {found.track.name} Track, so no Run "
            "begins. Dispatch it when you want it to run.",
            along,
        )
    cache: dict[str, files.WorkflowFile | None] = {}
    pick = resolve(task, project, runs.validation_context(db), cache)
    if pick.workflow_id is None:
        return Plan(None, pick.refusal_reason, along)
    return Plan(cache[pick.workflow_id], None, along)


def take_on(
    runs: Runs,
    db: Session,
    github: GitHub,
    task_id: int,
    stay: Stay,
    approved: approval.Approved | None,
    *,
    triage: bool,
    save: Callable[[Session], None],
) -> None:
    """Take the Task on: move it, and every Task below it that is in Intake, to Later or Open,
    and, unless `triage` is false, begin what `plan` gives. The move and the Run are one commit,
    which `save` makes, or refuses by raising. The Run's first step is started after it.
    `stay` is that of the Task you pressed, so that one that left Intake and came back, or a later
    one given its id, is left alone.

    Raises NotFound, RuleViolation, InvalidInput or UpstreamFailure for what stops it, and then
    nothing has moved.
    """
    since = kept_issues.of(db).mark()
    task = _get_pressed(db, task_id, stay)
    check_in_intake(db, task)  # said before whatever is wrong with the text
    text = None
    if task.issue_number is not None:
        # Read anew, not waiting for a read begun before the press.
        text, _ = task_text.read_in_intake(db, github, task, since, shared=False)
        _check_text(text, approved)
    if triage:
        with stopwatch.spending(stopwatch.GIT):
            runs.check_merges(db, task_id)  # git is asked before the write lock, not under it

    lock_out_other_changes(db)
    db.expire_all()  # what was read before the lock may have changed since
    task = _get_pressed(db, task_id, stay)
    ensure_not_archived(get_project(db, task.project_id))
    check_in_intake(db, task)
    if task.issue_number != (text.number if text else None):
        raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
    # What of the text is cdeck's own is compared now that changes are locked out: all of a Local
    # Task's, and the Notes of a Linked one, whose Issue was read above.
    if text is None:
        text = task_text.read(db, github, task)
    else:
        text = replace(text, notes=task_text.notes_of(db, task_id))
    _check_text(text, approved)
    found = plan(runs, db, task)
    for one in (task_id, *found.takes_along):
        tasks.place_task(db, get_task(db, one), "later")
    if not triage or found.workflow is None:
        save(db)
        runs.changed()
        return
    task = get_task(db, task_id)
    workflow = found.workflow
    assert workflow.document is not None
    run = Run(
        task_id=task_id,
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        workflow=workflow.document,
        approved_by_take_on=True,
        **task_text.held_text(text),
        **run_fields(task, get_project(db, task.project_id)),
    )
    runs.begin_approved(db, run, task, save=save)


def _check_text(text: approval.TaskText, approved: approval.Approved | None) -> None:
    try:
        approval.check_approved(text, approved)
    except RuleViolation as refused:
        raise RuleViolation(
            refused.reason,
            "The Task's text changed since you were shown it, so it was not taken on. "
            "Look at it again and take it on again.",
        ) from refused
