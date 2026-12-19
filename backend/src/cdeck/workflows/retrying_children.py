"""The Child Runs a Retry of a Parent Run, cancelled At a Join, brings back, and the text the user
approved for each (ADR-0024).

The Retry reads each Linked child Task's Issue before the write lock is taken, as it does the
Parent's, and checks the whole set once the lock is held: either every returning child's text is as
approved, or nothing is restored.
"""

from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.github import GitHub
from cdeck.workflows import approval, retry_plan, task_text
from cdeck.workflows.models import Run


def _is_linked(run: Run, task: Task) -> bool:
    return task.issue_number is not None or run.issue_number is not None


def read_linked(
    db: Session,
    github: GitHub,
    parent: Run,
    approved: dict[int, approval.Approved] | None,
) -> dict[int, approval.TaskText]:
    """The text of each Linked Task of a Child Run that comes back, read from GitHub and checked
    against what was approved for it, by the Run as it is before the lock. A Task with no approved
    text yet is left for `check_under_lock`, which refuses the set if it is still returning.
    """
    read: dict[int, approval.TaskText] = {}
    if parent.state != "cancelled" or not approved:
        return read
    for child in retry_plan.parent_plan(db, parent).returning:
        task = db.get(Task, child.task_id)
        if task is None or child.task_id not in approved or not _is_linked(child, task):
            continue
        if task_text.issue_moved(child, task):
            raise RuleViolation("task_changed", "The Task is no longer linked to the Issue.")
        text = task_text.read(db, github, task)
        approval.check_approved(text, approved[child.task_id])
        read[child.task_id] = text
    return read


def check_under_lock(
    db: Session,
    plan: retry_plan.ParentRetryPlan,
    approved: dict[int, approval.Approved] | None,
    read: dict[int, approval.TaskText],
) -> dict[int, approval.TaskText]:
    """The text each returning child holds once it is back, with the write lock taken.

    Raises RuleViolation `issue_changed` if the approved Tasks are not those that return, or any
    text is not as approved.
    """
    wanted = {child.task_id for child in plan.returning}
    given = approved or {}
    if set(given) != wanted:
        raise RuleViolation(
            "issue_changed",
            "The Child Runs that come back changed since you were shown them, so nothing was "
            "restored. Look at them again and Retry again.",
        )
    texts: dict[int, approval.TaskText] = {}
    for child in plan.returning:
        task = db.get(Task, child.task_id)
        assert task is not None
        if child.task_id in read:
            texts[child.task_id] = read[child.task_id]
            continue
        if _is_linked(child, task):
            # Its Issue was not read before the lock, as the set changed since: not read here.
            raise RuleViolation(
                "issue_changed", "The Child Runs that come back changed, so nothing was restored."
            )
        if task_text.issue_moved(child, task):
            raise RuleViolation("task_changed", "The Task is no longer linked to the Issue.")
        text = task_text.local_text(db, task)
        approval.check_approved(text, given[child.task_id])
        texts[child.task_id] = text
    return texts
