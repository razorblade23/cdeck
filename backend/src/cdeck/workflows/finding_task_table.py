"""The table of what became of each deferred finding, and how its rows go with a Task or a Run.

Apart from `finding_tasks`, which makes the Tasks and so imports Labels and `blockers`, so that Run
cancelling can import it without a cycle.
"""

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, select


class FindingTask(SQLModel, table=True):
    """What became of deferred finding `number` of step `step_key` of Run `run_id`: the Task made
    for it, or with `covered` the unfinished Task that covered it, so that none was made.
    """

    __table_args__ = (Index("ix_findingtask_finding", "run_id", "step_key", "number", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    step_key: str
    number: int
    # None once the Task made is deleted.
    task_id: int | None = Field(default=None, foreign_key="task.id", index=True)
    covered: bool = False


def forget(db: Session, task_id: int) -> None:
    """Let go of a Task that is being deleted, without committing. A finding it was made of stays
    dealt with; one it covered does not.
    """
    for row in db.exec(select(FindingTask).where(FindingTask.task_id == task_id)).all():
        if row.covered:
            db.delete(row)
        else:
            row.task_id = None
            db.add(row)


def forget_runs(db: Session, run_ids: list[int | None]) -> None:
    """Drop the rows of Runs that are being deleted, without committing."""
    ids = [i for i in run_ids if i is not None]
    if ids:
        db.exec(delete(FindingTask).where(col(FindingTask.run_id).in_(ids)))  # type: ignore[call-overload]
