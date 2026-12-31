"""The one place a Trigger fires: you adding a Label in cdeck's pages (ADR-0036).

The route that adds a Label calls `add_and_fire`, for a request that is yours. Nothing else does,
so that a Label an Agent, cdeck, a Track, the copy of an Issue's labels or Sync set can never begin
a Run. The gain is saved as a `TriggerFiring` in the same transaction as the Label, with the title
and body cdeck held then, so that a restart neither loses it nor doubles it; `Runs.begin_triggered`
carries it into a Run.
"""

from sqlmodel import Session, col, select

from cdeck.board import intake, labels
from cdeck.board.authors import Author
from cdeck.board.models import Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.workflows import triggers
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.models import TriggerFiring, TriggerNote
from cdeck.workflows.validation_context import ValidationContext


def add_and_fire(
    db: Session, task_id: int, name: str, author: Author, context: ValidationContext
) -> int | None:
    """Add the Label, and commit it with the firing if it is a gain of yours that a live Trigger
    names. Returns the Project's id if there is a firing to carry out, else None. A Task in
    Intake fires nothing, then or later: its Card gets a note that says why.
    """
    gained = labels.add_label(db, task_id, name, author)
    task = get_task(db, task_id)
    live = live_for(db, task, context).get(labels.fold(name.strip())) if gained else None
    refused = None if live is None else intake.refusal(db, task)
    if live is not None and refused is not None:
        db.add(
            TriggerNote(
                task_id=task.id,
                workflow_name=live.name,
                label=name.strip(),
                reason=refused.reason,
                message=f"Label {name.strip()!r} was added, but no Run began: {refused.message}",
            )
        )
        live = None
    if live is not None:
        db.add(
            TriggerFiring(
                project_id=task.project_id,
                task_id=task.id,
                issue_number=task.issue_number,
                label=name.strip(),
                workflow_id=live.id,
                detected_at=utcnow(),
                title=task.title,
                body=task.body or "",
            )
        )
    project_id = task.project_id
    db.commit()
    return project_id if live is not None else None


def is_superseded(db: Session, firing: TriggerFiring) -> bool:
    """Whether you added the Label anew after this firing, which then has a firing of its own."""
    later = select(TriggerFiring.id).where(
        TriggerFiring.task_id == firing.task_id,
        TriggerFiring.workflow_id == firing.workflow_id,
        col(TriggerFiring.id) > firing.id,
    )
    return db.exec(later).first() is not None


def live_for(db: Session, task: Task, context: ValidationContext) -> dict[str, WorkflowFile]:
    """The Workflows with a live Trigger on the Task's Project, by case-folded label: what
    adding that Label begins.
    """
    return triggers.live_triggers(get_project(db, task.project_id).name, context)
