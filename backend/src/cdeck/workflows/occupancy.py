"""Where Agent steps are running, which the rules for Sessions, Worktrees, Projects and the engine
ask about (ADR-0011, ADR-0012). Imports only the models and the record of an Attempt, so that any
of them can.

A cancelled step counts as running until it has stopped, which is when its supervisor has gone.
That is looked into at each asking, so what it held up is free as soon as it has stopped, whether
or not the observer has looked since.
"""

from pathlib import Path

from sqlmodel import Session, col, func, select

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.workflows import records
from cdeck.workflows.models import Attempt, Run, Step, StoppingAgent


def is_stopping(agent: StoppingAgent) -> bool:
    """Whether the supervisor of the cancelled step is still there."""
    return records.supervisor_alive(agent.supervisor_pid, Path(agent.directory))


def _any_stopping(db: Session, *where) -> bool:
    return any(is_stopping(agent) for agent in db.exec(select(StoppingAgent).where(*where)))


def running_step_count(db: Session, *, local: bool = False, project_id: int | None = None) -> int:
    """How many steps are running, those still stopping among them: Agent steps and Model steps
    on Claude, which share the Agent step limit and ceiling, or with `local`, Attempts on local
    Backends, which have a cap of their own (ADR-0028). With `project_id`, only those of Tasks in
    that Project; without, across all Projects.
    """
    on_backend = col(Attempt.backend).is_not(None) if local else col(Attempt.backend).is_(None)
    query = select(func.count()).select_from(Attempt).where(Attempt.state == "running", on_backend)
    if project_id is not None:
        query = (
            query.join(Step, col(Step.id) == Attempt.step_id)
            .join(Run, col(Run.id) == Step.run_id)
            .join(Task, col(Task.id) == Run.task_id)
            .where(Task.project_id == project_id)
        )
    stopping = sum(
        is_stopping(agent)
        for agent in db.exec(select(StoppingAgent))
        if (agent.backend is not None) == local
        and (project_id is None or agent.project_id == project_id)
    )
    return db.exec(query).one() + stopping


def has_stopping_step(db: Session, task_id: int) -> bool:
    """Whether a cancelled Agent step of the Task is still stopping."""
    return _any_stopping(db, StoppingAgent.task_id == task_id)


def project_has_stopping_step(db: Session, project_id: int) -> bool:
    """Whether a cancelled Agent step of the Project is still stopping, its Task there or not."""
    return _any_stopping(db, StoppingAgent.project_id == project_id)


def stopping_task_ids(db: Session, project_id: int) -> set[int]:
    """The ids of the Project's Tasks with a cancelled Agent step still stopping."""
    return {
        agent.task_id
        for agent in db.exec(select(StoppingAgent).where(StoppingAgent.project_id == project_id))
        if agent.task_id is not None and is_stopping(agent)
    }


def _has_attempt_running(db: Session, task_id: int) -> bool:
    query = (
        select(Attempt.id)
        .join(Step, col(Step.id) == Attempt.step_id)
        .join(Run, col(Run.id) == Step.run_id)
        .where(Run.task_id == task_id, Attempt.state == "running")
    )
    return db.exec(query).first() is not None


def refuse_while_step_runs(db: Session, task_id: int, what: str) -> None:
    """Refuse `what` (in words, as in "open a Session") on a Task an Agent step is running on, or
    a cancelled one is still stopping on.
    """
    if _has_attempt_running(db, task_id):
        message = f"An Agent step is running on this Task, so no one can {what} until it ends."
    elif has_stopping_step(db, task_id):
        message = (
            f"A cancelled Agent step on this Task is still stopping, so no one can {what} until "
            "it has."
        )
    else:
        return
    raise RuleViolation("task_has_step_running", message, task_id=task_id)
