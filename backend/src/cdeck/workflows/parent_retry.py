"""Which Child Runs a Retry of a Parent Run, cancelled At a Join, brings back, and which stay
Cancelled and why (ADR-0024).

`plan` is one pure function of the database: the read the Retry form uses and the Retry, under the
lock, both call it and compare what they get. It reads no GitHub and changes nothing.
"""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.workflows import cancelling, run_blockers
from cdeck.workflows.models import Run, Step
from cdeck.workflows.step_facts import is_superseded, is_track_gate, merge_made
from cdeck.workflows.task_text import issue_moved

# Why a Child Run stays Cancelled, as stable codes.
TASK_DONE = "task_done"
TASK_DELETED = "task_deleted"
LATER_RUN = "later_run"
TRACK_CHANGE_GATE = "track_change_gate"  # its own Retry is refused: it is at the Track-change Gate
MERGE_MADE = "merge_made"  # ... or at a Merge step whose merge was made
ISSUE_MOVED = "issue_moved"  # ... or its Issue moved
BUILDS_ON_CANCELLED = "builds_on_cancelled"  # it builds on a child that stays Cancelled
BUILDS_ON_DELETED = "builds_on_deleted"  # it built on a child whose Task was deleted

_CANDIDATE_CAUSES = (cancelling.PARENT_CANCELLED, cancelling.BLOCKER_CANCELLED)


@dataclass(frozen=True)
class Reason:
    """Why a Child Run stays Cancelled. `blocker_task_id` names the child it builds on, for the
    "builds on" codes (None where that child is gone).
    """

    code: str
    message: str
    blocker_task_id: int | None = None


@dataclass(frozen=True)
class Excluded:
    run: Run
    reason: Reason


@dataclass(frozen=True)
class ParentRetryPlan:
    """`offered` is whether a Retry of the Parent brings children back at all; `returning` are
    those Child Runs, and `excluded` those that stay Cancelled, each in the order of their ids.
    """

    offered: bool
    returning: tuple[Run, ...]
    excluded: tuple[Excluded, ...]

    def same_as(self, other: "ParentRetryPlan") -> bool:
        """Whether the two bring back the same Child Runs, for the same reasons for the rest."""
        return self.offered == other.offered and (
            [r.id for r in self.returning] == [r.id for r in other.returning]
            and [(e.run.id, e.reason) for e in self.excluded]
            == [(e.run.id, e.reason) for e in other.excluded]
        )


def _cancelled_at_a_join(db: Session, parent: Run) -> bool:
    if parent.state != "cancelled":
        return False
    steps = db.exec(select(Step).where(Step.run_id == parent.id, Step.state == "cancelled")).all()
    return any(step.type == "join" for step in steps)


def _own_refusal(db: Session, run: Run, task: Task | None) -> Reason | None:
    """Why a Retry of the Run itself would be refused, apart from its being a Child Run."""
    if task is None:
        return Reason(TASK_DELETED, "Its Task was deleted.")
    if task.column == "done":
        return Reason(TASK_DONE, "Its Task is in Done.")
    if is_superseded(db, run):
        return Reason(LATER_RUN, "A later Run of its Task exists.")
    if issue_moved(run, task):
        return Reason(ISSUE_MOVED, "Its Task is no longer linked to the Issue.")
    # The Step where it ended; a Run Cancelled before it reached a Step has none, and goes back
    # to Queued.
    step = db.exec(select(Step).where(Step.run_id == run.id, Step.state == "cancelled")).first()
    if step is not None and is_track_gate(step):
        return Reason(TRACK_CHANGE_GATE, "It is at the Track-change Gate.")
    if step is not None and merge_made(step):
        return Reason(MERGE_MADE, "Its merge was already made.")
    return None


def _builds_on(blocker_task: Task | None, blocker_id: int) -> Reason:
    title = blocker_task.title if blocker_task is not None else f"Run {blocker_id}"
    return Reason(
        BUILDS_ON_CANCELLED,
        f"Builds on {title}, which stays Cancelled.",
        blocker_task.id if blocker_task is not None else None,
    )


def plan(db: Session, parent: Run) -> ParentRetryPlan:
    """Which Child Runs a Retry of the Parent Run would bring back."""
    if not _cancelled_at_a_join(db, parent):
        return ParentRetryPlan(False, (), ())
    children = db.exec(
        select(Run).where(Run.parent_run_id == parent.id).order_by(col(Run.id))
    ).all()
    offered = any(c.cancelled_by == cancelling.PARENT_CANCELLED for c in children)
    candidates = {
        c.id: c for c in children if c.state == "cancelled" and c.cancelled_by in _CANDIDATE_CAUSES
    }
    tasks = {c.id: db.get(Task, c.task_id) for c in candidates.values()}
    excluded: dict[int, Reason] = {}
    for run_id, run in candidates.items():
        if (reason := _own_refusal(db, run, tasks[run_id])) is not None:
            excluded[run_id] = reason
    blockers = {run_id: run_blockers.blockers_of(db, run) for run_id, run in candidates.items()}

    # A child comes back only if every Cancelled child it builds on does, so exclusions spread
    # down the stacks until none is left to add.
    changed = True
    while changed:
        changed = False
        for run_id, run in candidates.items():
            if run_id in excluded:
                continue
            reason = _unreturned_blocker(db, run, blockers[run_id], candidates, excluded, tasks)
            if reason is not None:
                excluded[run_id] = reason
                changed = True
    returning = tuple(r for i, r in candidates.items() if i not in excluded)
    return ParentRetryPlan(
        offered, returning, tuple(Excluded(candidates[i], r) for i, r in excluded.items())
    )


def _unreturned_blocker(
    db: Session,
    run: Run,
    blocker_ids: list[int],
    candidates: dict[int | None, Run],
    excluded: dict[int, Reason],
    tasks: dict[int | None, Task | None],
) -> Reason | None:
    """The reason the Child Run can't come back for what it builds on, if there is one."""
    cancelled_blockers = 0
    for blocker_id in blocker_ids:
        blocker = db.get(Run, blocker_id)
        if blocker is None:
            return Reason(BUILDS_ON_DELETED, "Builds on a child whose Task was deleted.")
        if blocker.state != "cancelled":
            continue  # it Completed, or is Failed or running again: the child waits as before
        cancelled_blockers += 1
        if blocker_id in candidates and blocker_id not in excluded:
            continue
        return _builds_on(db.get(Task, blocker.task_id), blocker_id)
    if not blocker_ids and run.blocked_by_run_id is not None:
        # The record of what it builds on went with a Task that was deleted.
        return Reason(BUILDS_ON_DELETED, "Builds on a child whose Task was deleted.")
    if run.cancelled_by == cancelling.BLOCKER_CANCELLED and cancelled_blockers == 0:
        # Cancelled for a blocker, yet none of them leads back to a child of this Parent.
        return Reason(BUILDS_ON_DELETED, "Builds on a child that is gone.")
    return None
