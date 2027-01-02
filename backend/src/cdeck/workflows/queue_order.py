"""The order of the Queue: which Queued Run goes before which, by Priority and then by age
(ADR-0011, ADR-0087). The observer's look, admission and the Queue a Project lists all ask here, so
the order shown is the order run.

The functions take the Runs and a database session: the Priorities are loaded for all the Runs at
once, never for each.
"""

from collections.abc import Collection, Iterable
from typing import NamedTuple

from sqlmodel import Session, col, select

from cdeck.board import priority
from cdeck.workflows.models import Run


class _Row(NamedTuple):
    """What the order reads of a Run, for one who wants the order and not the Runs."""

    id: int
    task_id: int
    parent_run_id: int | None


def in_start_order[R: priority.RunRef](db: Session, runs: Iterable[R]) -> list[R]:
    """The Runs in the order they start: the highest Priority first, and the oldest within one. Only
    a Run going straight on to its next Agent step may take a free place ahead of that, and a
    Queued Run that can't start for a reason of its own holds up no other, which is for admission
    to say.
    """
    runs = list(runs)
    given = priority.of_runs(db, runs)
    return sorted(runs, key=lambda run: (priority.rank(given[run.id].priority), run.id))


def ids_in_start_order(db: Session, states: Collection[str]) -> list[int]:
    """The ids of the Runs in these states, in the order they start. It loads no more of each Run
    than the order reads: a Run keeps its whole Workflow file.
    """
    rows = db.exec(select(Run.id, Run.task_id, Run.parent_run_id).where(col(Run.state).in_(states)))
    return [row.id for row in in_start_order(db, [_Row(*row) for row in rows])]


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
