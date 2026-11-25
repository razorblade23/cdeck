"""The slots in Now held for Tasks whose Sessions are still opening.

Start and Resume move their Task into Now only once Claude Code has stayed up for a few seconds.
Until then the slot, and the Swap asked for, are held, so that nothing else can take them. They are
held in memory, as cdeck is one process. Take a hold, and count with them, only while holding the
database's write lock.
"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import event
from sqlalchemy.orm import SessionTransaction
from sqlmodel import Session

# The key in a database session's `info` under which it notes the Tasks leaving their Column.
_LEAVING = "tasks_leaving_their_column"


@dataclass(eq=False)  # each hold is only itself, even should two name the same Tasks
class Hold:
    """A slot in Now held for a Task that is to move there."""

    task_id: int
    swap_out_task_id: int | None  # the Task in Now that is to make room for it, if one is


_holds: set[Hold] = set()


def take(task_id: int, swap_out_task_id: int | None) -> Hold:
    hold = Hold(task_id, swap_out_task_id)
    _holds.add(hold)
    return hold


def release(hold: Hold) -> bool:
    """Let go of a hold. False if it was gone already, as its Task has left its Column since."""
    held = hold in _holds
    _holds.discard(hold)
    return held


def occupancy(now_ids: Collection[int], moving: Collection[int]) -> int:
    """How many slots of Now are taken once it holds the Tasks `now_ids`, counting those held.

    A Task a slot is held for takes one, and the Task it is to swap out gives its own up. The
    Tasks in `moving` are changing Column, which undoes what is held for or through them.
    """
    holds = [hold for hold in list(_holds) if hold.task_id not in moving]
    incoming = {hold.task_id for hold in holds}
    outgoing = {hold.swap_out_task_id for hold in holds} - set(moving)
    return len((set(now_ids) | incoming) - (outgoing & set(now_ids)))


def note_leaving(db: Session, task_id: int) -> None:
    """Note that a Task is leaving its Column, or being deleted. Once that is committed, no slot
    is held for it any more, and no hold counts on swapping it out.
    """
    db.info.setdefault(_LEAVING, set()).add(task_id)


@event.listens_for(Session, "before_commit")  # the write lock is still held
def _apply_departures(db: Session) -> None:
    leaving = db.info.pop(_LEAVING, set())
    for hold in list(_holds):
        if hold.task_id in leaving:
            _holds.discard(hold)
        if hold.swap_out_task_id in leaving:
            hold.swap_out_task_id = None


@event.listens_for(Session, "after_transaction_end")
def _forget_departures(db: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:  # rolled back, so nothing left after all
        db.info.pop(_LEAVING, None)
