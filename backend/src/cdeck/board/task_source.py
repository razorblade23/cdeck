"""Where a Task came from, as its Card in Intake says it (ADR-0082): "#42 by octocat",
"Finding from T-1100" or "Made by an Agent". A Task none of these is known of has no source,
rather than a guess.
"""

from collections.abc import Sequence

from sqlmodel import Session, col, select

from cdeck.board import task_numbers
from cdeck.board.models import Task
from cdeck.workflows.finding_task_table import FindingTask
from cdeck.workflows.models import Run


def of(db: Session, tasks: Sequence[Task]) -> dict[int, str]:
    """The source of each of these Tasks that has one, by id, in one read for the whole lot."""
    local = [task.id for task in tasks if task.issue_number is None]
    findings = _finding_origins(db, local)
    found: dict[int, str] = {}
    for task in tasks:
        assert task.id is not None
        if task.issue_number is not None:
            by = f" by {task.issue_author}" if task.issue_author else ""
            found[task.id] = f"#{task.issue_number}{by}"
        elif task.id in findings:
            found[task.id] = f"Finding from {task_numbers.name(findings[task.id])}"
        elif task.made_by_agent:
            found[task.id] = "Made by an Agent"
    return found


def _finding_origins(db: Session, task_ids: Sequence[int | None]) -> dict[int, int]:
    """For each of these Tasks that was made of a deferred finding, the number of the Task whose
    Run deferred it. One that only covers a finding was not made of it.
    """
    query = (
        select(FindingTask.task_id, Run.task_id)
        .join(Run, col(Run.id) == col(FindingTask.run_id))
        .where(col(FindingTask.task_id).in_(task_ids), col(FindingTask.covered).is_(False))
    )
    origins = {task_id: origin for task_id, origin in db.exec(query)}
    numbers = task_numbers.numbers_of(db, list(origins.values()))
    return {task_id: numbers[origin] for task_id, origin in origins.items() if origin in numbers}
