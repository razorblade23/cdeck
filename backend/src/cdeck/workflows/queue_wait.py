"""A Run that waits in the Queue for its Task's blockers (ADR-0039).

A waiting Run is not stored: it is a Queued Run with no Step at all, that is no Child Run and not
the Parent Run of Run children (which never waits for a blocker), whose Task is held by a blocker.
`waiting_runs` is the one definition of the Runs that may be so; every path to a Run's first Step
asks `waits_for_task` with the write lock held, and the pages ask `held_by` to say what it waits
for.
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy import Select
from sqlmodel import Session, col, select

from cdeck.board import blockers
from cdeck.board.blockers import TaskBlocker
from cdeck.workflows.models import (
    RESOLVE_CONFLICT_WORKFLOW_ID,
    RUN_CHILDREN_WORKFLOW_ID,
    Run,
    Step,
)

# The Runs cdeck supplies in code that are about a branch or Child Tasks as they stand, and not the
# Task's work, which its blockers would hold.
NEVER_WAITS = (RUN_CHILDREN_WORKFLOW_ID, RESOLVE_CONFLICT_WORKFLOW_ID)
TASK_BLOCKED = "task_blocked"  # `queued_for` of a Run waiting for its Task's blockers


class HeldBy(BaseModel):
    """A Task that holds a waiting Run back, as the API shows it."""

    id: int
    number: int
    title: str
    state: Literal["open", "unmerged"]


def as_held_by(holds: list[blockers.Hold]) -> list[HeldBy]:
    return [HeldBy(id=h.id, number=h.number, title=h.title, state=h.state) for h in holds]


def queued_for(held: list[HeldBy], waiting_for: str | None) -> str | None:
    """What a Queued Run is shown to wait for: its Task's blockers if any hold it, else what its
    last Step waits for (`waiting_for`), if anything.
    """
    return TASK_BLOCKED if held else waiting_for


def waiting_runs(*columns: object) -> Select:
    """A query of the Runs that may be waiting for their Task's blockers: Queued, no Step at all,
    no Child Run, and not of cdeck's own. Whether a blocker holds each is for
    `waits_for_task`. Give the columns wanted, the Run itself if none.
    """
    return select(*(columns or (Run,))).where(
        Run.state == "queued",
        col(Run.parent_run_id).is_(None),
        col(Run.workflow_id).not_in(NEVER_WAITS),
        ~select(Step.id).where(Step.run_id == Run.id).exists(),
    )


def blockers_of_waiting_runs() -> Select:
    """A query of the ids of the Tasks that block the Task of some waiting Run."""
    return select(TaskBlocker.blocker_id).where(
        col(TaskBlocker.task_id).in_(waiting_runs(Run.task_id))
    )


def may_wait(run: Run) -> bool:
    """Whether the Run is of a kind that waits for its Task's blockers: a Queued Run that is no
    Child Run and none of cdeck's own, which never waits.
    """
    return (
        run.state == "queued" and run.parent_run_id is None and run.workflow_id not in NEVER_WAITS
    )


def reached_no_step(db: Session, run: Run) -> bool:
    return db.exec(select(Step.id).where(col(Step.run_id) == run.id)).first() is None


def held_by(run: Run, has_steps: bool, loaded: blockers.Blockers) -> list[HeldBy]:
    """The Tasks a Queued Run waits for before its first Step; none for any other Run."""
    if not may_wait(run) or has_steps:
        return []
    return as_held_by(loaded.holding(run.task_id))


def waits_for_task(db: Session, run: Run) -> bool:
    """Whether the Run is held back by its Task's blockers and has reached no Step."""
    if not may_wait(run) or not reached_no_step(db, run):
        return False
    return bool(blockers.holding(db, run.task_id))
