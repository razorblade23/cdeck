"""Finding a Task by its id. Imports nothing of the board's rules but the models and errors, so that
any of them can.
"""

from datetime import datetime

from sqlmodel import Session

from cdeck.board.errors import NotFound
from cdeck.board.models import Task

# A Task's Project and time of creation, which tell it apart from a later Task given its id once
# it was deleted. A Task's number is never given out again, so this only guards a database that was
# restored from before a deletion; it is kept for that, as the guard is cheap.
TaskIdentity = tuple[int, datetime]


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFound("task_not_found", f"Task {task_id} does not exist.")
    return task


def identity_of(task: Task) -> TaskIdentity:
    return (task.project_id, task.created_at)


def is_same_task(task: Task, identity: TaskIdentity) -> bool:
    """Whether the Task is the one with this identity, and not one that got its id later."""
    return identity_of(task) == identity


def get_same_task(session: Session, task_id: int, identity: TaskIdentity) -> Task:
    """The Task with the id, refusing one that has it only because the Task with this identity
    was deleted.
    """
    task = get_task(session, task_id)
    if not is_same_task(task, identity):
        raise NotFound("task_not_found", f"Task {task_id} was deleted.")
    return task
