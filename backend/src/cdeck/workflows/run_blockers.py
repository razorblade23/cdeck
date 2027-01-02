"""The Child Runs a Child Run builds on (ADR-0024, ADR-0037): all of them, in the order the Task's
blockers were listed.

`Run.blocked_by_run_id` keeps the first of them, which is all that a Run had before there could be
several, and is what a Queued Run's `blocker` wait reads. The rows here hold every one, the first
included. They are written together, by `set_blockers`.
"""

from collections.abc import Iterable

from sqlmodel import Field, Session, SQLModel, col, delete, select, update

from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run

# In place of the id of a blocker whose Task was deleted: no Run ever has it.
GONE = 0


class RunBlocker(SQLModel, table=True):
    """The Child Run `run_id` builds on `blocked_by_run_id`, which comes `position`th (from 0)
    among its blockers. No foreign key: a Run's id is given out again.
    """

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    blocked_by_run_id: int = Field(index=True)
    position: int


def set_blockers(db: Session, run: Run, blocker_ids: Iterable[int]) -> None:
    """Record the Child Runs the Run builds on, in order, none twice. The caller owns the
    transaction.
    """
    assert run.id is not None
    ids = list(dict.fromkeys(blocker_ids))
    run.blocked_by_run_id = ids[0] if ids else None
    db.add(run)
    for position, blocker_id in enumerate(ids):
        db.add(RunBlocker(run_id=run.id, blocked_by_run_id=blocker_id, position=position))


def blockers_of(db: Session, run: Run) -> list[int]:
    """The ids of the Child Runs the Run builds on, in order, but for those that are gone; none for
    any other Run.
    """
    query = select(RunBlocker.blocked_by_run_id).where(
        RunBlocker.run_id == run.id, RunBlocker.blocked_by_run_id != GONE
    )
    return list(db.exec(query.order_by(col(RunBlocker.position))))


def is_held_back(db: Session, run: Run) -> bool:
    """Whether a Child Run it builds on is gone or has not Completed: it waits for them all."""
    for blocker_id in blockers_of(db, run):
        blocker = db.get(Run, blocker_id)
        if blocker is None or blocker.state != "completed":
            return True
    return False


def dependants_of(db: Session, run: Run) -> list[Run]:
    """The unfinished Child Runs that build on the Run, among others perhaps."""
    query = (
        select(Run)
        .join(RunBlocker, col(RunBlocker.run_id) == col(Run.id))
        .where(RunBlocker.blocked_by_run_id == run.id, col(Run.state).in_(UNFINISHED_RUN_STATES))
    )
    return list(db.exec(query).all())


def forget_runs(db: Session, run_ids: Iterable[int | None]) -> None:
    """Forget what the Runs build on, and of what builds on them keep only that it did (`GONE`), as
    its branch may hold their work (`merge_permission`): their ids are given out again.
    """
    ids = [i for i in run_ids if i is not None]
    if ids:
        db.exec(delete(RunBlocker).where(col(RunBlocker.run_id).in_(ids)))  # type: ignore[call-overload]
        db.exec(  # type: ignore[call-overload]
            update(RunBlocker)
            .where(col(RunBlocker.blocked_by_run_id).in_(ids))
            .values(blocked_by_run_id=GONE)
        )
