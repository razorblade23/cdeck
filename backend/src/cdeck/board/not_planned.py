"""An Issue closed as not planned or as a duplicate: its Task goes to Done as `wontfix`.

The Notes and Labels of a Task exist nowhere else, so Sync only moves it to Done (ADR-0036), where
the rules of any Task in Done apply to its Worktree. The `wontfix` Label is cdeck's: reopening the
Issue takes it off again, though not one you or an Agent set.
"""

from sqlmodel import Session, select

from cdeck.board import labels
from cdeck.board.labels import TaskLabel
from cdeck.board.models import Task

# Close reasons meaning the work was abandoned. Any other reason, or none, counts as completed.
ABANDONING_REASONS = ("not_planned", "duplicate")


def mark_wontfix(session: Session, task: Task) -> None:
    """Give the Task `wontfix` as cdeck's, unless it has the Label already."""
    labels.put_label(session, task.id, labels.WONTFIX, "cdeck")


def take_back_wontfix(session: Session, task: Task) -> None:
    """Take off the `wontfix` that `mark_wontfix` put on, for an Issue that was reopened."""
    label = session.exec(
        select(TaskLabel).where(
            TaskLabel.task_id == task.id,
            TaskLabel.key == labels.WONTFIX,
            TaskLabel.origin == "cdeck",
            TaskLabel.run_id == None,  # noqa: E711
        )
    ).first()
    if label is not None:
        session.delete(label)
