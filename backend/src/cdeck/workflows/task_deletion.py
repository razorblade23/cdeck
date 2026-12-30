"""What goes of the Workflows when a Task is deleted: the one operation every deletion calls.

A new table of the Workflows' own with a Task or Run id is cleaned up here, or where Runs are
forgotten (`cancelling.delete_runs`). `tests/test_task_deletion.py` fails for one that is not.
What the board keeps of a Task, such as its Labels and Notes, is its own deletion's to drop.
"""

from sqlmodel import Session, col, delete

from cdeck.workflows import cancelling, created_tasks, drafts, finding_task_table
from cdeck.workflows.models import TriggerFiring, TriggerNote


def forget_task(db: Session, task_id: int) -> None:
    """Cancel and forget the Task's Runs, and drop its waiting Triggers, its Trigger notes, the
    records of Tasks that made it or cover a finding, and the Workflow Drafts it wrote. The Task's
    row must still be there, as cancelling needs it. The caller owns the transaction: nothing is
    committed.
    """
    cancelling.delete_runs(db, task_id)
    created_tasks.forget(db, task_id)
    finding_task_table.forget(db, task_id)
    drafts.forget_task(db, task_id)
    db.exec(delete(TriggerFiring).where(col(TriggerFiring.task_id) == task_id))  # type: ignore[call-overload]
    db.exec(delete(TriggerNote).where(col(TriggerNote.task_id) == task_id))  # type: ignore[call-overload]
