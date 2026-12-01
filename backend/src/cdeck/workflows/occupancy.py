"""Where Agent steps are running, which the rules for Sessions, Worktrees and the engine ask
about (ADR-0011, ADR-0012). Imports only the models, so that any of them can.
"""

from sqlmodel import Session, col, func, select

from cdeck.board.errors import RuleViolation
from cdeck.workflows.models import Attempt, Run, Step


def running_step_count(db: Session) -> int:
    """How many Agent steps are running across cdeck."""
    query = select(func.count()).select_from(Attempt).where(Attempt.state == "running")
    return db.exec(query).one()


def has_running_step(db: Session, task_id: int) -> bool:
    """Whether an Agent step of the Task's Run is running."""
    query = (
        select(Attempt.id)
        .join(Step, col(Step.id) == Attempt.step_id)
        .join(Run, col(Run.id) == Step.run_id)
        .where(Run.task_id == task_id, Attempt.state == "running")
    )
    return db.exec(query).first() is not None


def refuse_while_step_runs(db: Session, task_id: int, what: str) -> None:
    """Refuse `what` (in words, as in "open a Session") on a Task an Agent step is running on."""
    if has_running_step(db, task_id):
        raise RuleViolation(
            "task_has_step_running",
            f"An Agent step is running on this Task, so no one can {what} until it ends.",
            task_id=task_id,
        )
