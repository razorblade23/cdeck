"""The order of the Queue: which Queued Run goes before which (ADR-0011, ADR-0087). The observer's
look, admission and the Queue a Project lists all ask here, so the order shown is the order run.

The functions take whole Runs and a database session, so that an order that depends on more of a
Run than its id loads what it needs in bulk, and never for each Run.
"""

from collections.abc import Iterable

from sqlmodel import Session, col, select

from cdeck.workflows.models import Run


def in_start_order(db: Session, runs: Iterable[Run]) -> list[Run]:
    """The Runs in the order they start: the oldest first. Only a Run going straight on to its
    next Agent step may take a free place ahead of older Queued Runs, and a Queued Run that
    can't start for a reason of its own holds up no other, which is for admission to say.
    """
    return sorted(runs, key=lambda run: run.id)


def ahead_of(db: Session, run: Run, *, continuing: bool = False) -> list[Run]:
    """The Queued Runs that have a claim on a free place before this one, in start order: none if
    it is `continuing` straight on from its last step. Whether each competes with it for the
    place is for admission to say.
    """
    if continuing:
        return []
    others = db.exec(select(Run).where(Run.state == "queued", col(Run.id) != run.id))
    ordered = in_start_order(db, [*others, run])
    return ordered[: ordered.index(run)]
