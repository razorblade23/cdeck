"""A Run that waits in the Queue for its Task's blockers (ADR-0039).

A waiting Run is not stored: it is a Queued Run with no Step at all, that is no Child Run, whose
Task is held by a blocker. Every path to a Run's first Step asks `waits_for_task` with the write
lock held, and the pages ask `held_by` to say what it waits for.
"""

from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session, col, select

from cdeck.board import blockers
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_children import WORKFLOW_ID as RUN_CHILDREN


class HeldBy(BaseModel):
    """A Task that holds a waiting Run back, as the API shows it."""

    id: int
    title: str
    state: Literal["open", "unmerged"]


def may_wait(run: Run) -> bool:
    """Whether the Run is of a kind that waits for its Task's blockers: a Queued Run that is no
    Child Run and no Parent Run of Run children, which never waits.
    """
    return run.state == "queued" and run.parent_run_id is None and run.workflow_id != RUN_CHILDREN


def is_candidate(run: Run, has_steps: bool) -> bool:
    return may_wait(run) and not has_steps


def held_by(run: Run, has_steps: bool, loaded: blockers.Blockers) -> list[HeldBy]:
    """The Tasks a Queued Run waits for before its first Step; none for any other Run."""
    if not is_candidate(run, has_steps):
        return []
    return [HeldBy(id=h.id, title=h.title, state=h.state) for h in loaded.holding(run.task_id)]


def waits_for_task(db: Session, run: Run) -> bool:
    """Whether the Run is held back by its Task's blockers and has reached no Step."""
    if not may_wait(run):
        return False
    if db.exec(select(Step.id).where(col(Step.run_id) == run.id)).first() is not None:
        return False
    return bool(blockers.holding(db, run.task_id))
