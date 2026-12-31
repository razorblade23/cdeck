"""Intake, the Column for Tasks you have not taken on, and what is refused there (ADR-0082).

A Task is in Intake if it, or any Parent Task above it, is in that Column, so the Column alone
never tells. Whatever begins work asks `refuse_in_intake`, so that all of them refuse alike.
"""

from sqlmodel import Session

from cdeck.board import task_numbers
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.task_tree import Node, TaskTree

REASON = "task_in_intake"
PARENT_REASON = "parent_in_intake"


def holder(db: Session, task: Task) -> Node | None:
    """The Task that puts `task` in Intake: the topmost of it and its Parent Tasks that is in
    that Column, which taking on brings `task` along. None for a Task that is not in Intake.
    """
    assert task.id is not None
    return TaskTree.load(db, [task.project_id]).intake_holder(task.id)


def refusal(db: Session, task: Task) -> RuleViolation | None:
    """Why no work begins on the Task, if it is in Intake."""
    found = holder(db, task)
    if found is None:
        return None
    name = task_numbers.name(task.number)
    if found.id == task.id:
        message = f"{name} is in Intake. Take it on first."
    else:
        above = task_numbers.name(found.number)
        message = f"{name} is in Intake with its Parent Task {above}. Take {above} on first."
    return RuleViolation(REASON, message, task_id=task.id)


def refuse_in_intake(db: Session, task: Task) -> None:
    if (refused := refusal(db, task)) is not None:
        raise refused


def not_in_intake(task: Task) -> RuleViolation:
    """Why a Task that is not in Intake is neither taken on nor turned down."""
    return RuleViolation(
        "not_in_intake", f"{task_numbers.name(task.number)} is not in Intake.", task_id=task.id
    )


def parent_refusal(parent_number: int | None) -> RuleViolation:
    """Why a Task that is taken on can't be put under this one, which is in Intake."""
    name = task_numbers.name(parent_number)
    return RuleViolation(
        PARENT_REASON,
        f"{name} is in Intake, so a Task that is taken on can't be put under it. "
        f"Take {name} on first.",
    )
