"""Which Child Tasks a Task step made, for a step carried out again to recognise them.

A creating Task step is told from a repeat by the Run, the step and the item's place in the list,
the way a Note is told by its Run and step. The rows are kept with the Task, so that a Task
deleted, or a Run forgotten with its Task, leaves none behind: a Run's id is given out again.
"""

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, select


class CreatedTask(SQLModel, table=True):
    """The Task made for item `position` of the list that step `step_key` of Run `run_id` created
    from.
    """

    __table_args__ = (Index("ix_createdtask_item", "run_id", "step_key", "position", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    step_key: str
    position: int
    task_id: int = Field(foreign_key="task.id", index=True)


def found(db: Session, run_id: int, step_key: str) -> dict[int, int]:
    """The Task of each item the step made already, by the item's place in the list."""
    query = select(CreatedTask).where(
        CreatedTask.run_id == run_id, CreatedTask.step_key == step_key
    )
    return {row.position: row.task_id for row in db.exec(query)}


def record(db: Session, run_id: int, step_key: str, position: int, task_id: int) -> None:
    db.add(CreatedTask(run_id=run_id, step_key=step_key, position=position, task_id=task_id))


def forget(db: Session, task_id: int) -> None:
    """Drop the rows that name this Task, which is being deleted, without committing."""
    db.exec(delete(CreatedTask).where(col(CreatedTask.task_id) == task_id))  # type: ignore[call-overload]


def forget_runs(db: Session, run_ids: list[int | None]) -> None:
    """Drop the rows of Runs that are being deleted, without committing."""
    ids = [i for i in run_ids if i is not None]
    if ids:
        db.exec(delete(CreatedTask).where(col(CreatedTask.run_id).in_(ids)))  # type: ignore[call-overload]


def forget_item(db: Session, run_id: int, step_key: str, position: int) -> None:
    """Drop the row of an item whose Task is gone, without committing."""
    db.exec(  # type: ignore[call-overload]
        delete(CreatedTask).where(
            col(CreatedTask.run_id) == run_id,
            col(CreatedTask.step_key) == step_key,
            col(CreatedTask.position) == position,
        )
    )
