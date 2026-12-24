"""Finding a Task by its id, or by its number in a Project. Imports nothing of the board's rules
but the models and errors, so that any of them can.
"""

from datetime import datetime

from sqlmodel import Session, col, select

from cdeck.board.errors import NotFound
from cdeck.board.models import Task, TaskAlias

# A Task's Project and time of creation, which tell it apart from a later Task given its id once
# it was deleted. A Task's id is never given out again, so this only guards a database that was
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


def get_task_by_number(session: Session, project_id: int, number: int) -> Task:
    """The Project's Task with this number, or that had it before the Project was renumbered. There
    is no falling back to the Task with that id, or to another Project's.
    """
    query = select(Task).where(Task.project_id == project_id, Task.number == number)
    by_alias = (
        select(Task)
        .join(TaskAlias, col(TaskAlias.task_id) == Task.id)
        .where(TaskAlias.project_id == project_id, TaskAlias.number == number)
        .where(Task.project_id == project_id)
    )
    task = session.exec(query).first() or session.exec(by_alias).first()
    if task is None:
        raise NotFound("task_not_found", f"This Project has no Task {number}.")
    return task
