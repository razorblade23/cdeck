"""Whether a Failed or Cancelled Run may be Retried, and from where: one pure function of the
database, `decide`, for the Run's own Retry (ADR-0047).

It reads no GitHub and takes no user input. The Retry calls it before the write lock, to refuse
early and to know which Child Runs' texts to read, and again under the lock, where its answer
counts. The approved text of the Task, and the limits sent, are the Retry's to check.

Each way of refusing is one entry of `REASONS`, with a fine code, the message of the Run's own
Retry (what POST /retry says), and the message of a Child Run staying Cancelled when its Parent is
Retried, where there is one. `parent_plan` is that second reading: which Child Runs a Retry of a
Parent Run, Cancelled At a Join, brings back, and which stay Cancelled (ADR-0024). A Child's
refusal is the Run's own, minus "is a Child Run" and "Parent unfinished", which the Parent's Retry
overrides.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.workflows import (
    blockers_steps,
    cancelling,
    files,
    occupancy,
    run_blockers,
    task_text,
)
from cdeck.workflows.combine_record import combining_of
from cdeck.workflows.models import (
    ATTEMPT_STEP_TYPES,
    UNFINISHED_RUN_STATES,
    Run,
    Step,
)
from cdeck.workflows.step_facts import (
    _agent_of_step,
    _attempt_definition,
    _resolves,
    is_superseded,
    is_track_gate,
    last_attempt,
    merge_made,
    merged_record,
)

# The codes, in the order the rules are checked.
RUN_STATE = "run_state"
ISSUE_MOVED = "issue_moved"
PARENT_ENDED = "parent_ended"
NO_ENDED_STEP = "no_ended_step"
COMBINE_NOT_PUT_BACK = "combine_not_put_back"
CHILDREN_NOT_BROUGHT_BACK = "children_not_brought_back"
TRACK_CHANGE_GATE = "track_change_gate"
CHILD_RUN = "child_run"
MERGE_MADE = "merge_made"
TASK_DONE = "task_done"
TASK_OCCUPIED = "task_occupied"
LATER_RUN = "later_run"
TASK_DELETED = "task_deleted"

# Why a Child Run stays Cancelled, besides the codes of `REASONS`.
BUILDS_ON_CANCELLED = "builds_on_cancelled"  # it builds on a child that stays Cancelled
BUILDS_ON_DELETED = "builds_on_deleted"  # it built on a child whose Task was deleted

_CANDIDATE_CAUSES = (cancelling.PARENT_CANCELLED, cancelling.BLOCKER_CANCELLED)


_NOT_RETRYABLE = "Only a Run that Failed or was Cancelled can be retried."


@dataclass(frozen=True)
class Reason:
    """One way a Retry is refused. `code` is the fine code, `wire_code` the coarse one POST /retry
    answers with, `own` the message of the Run's own Retry, `as_child` that of a Child Run staying
    Cancelled (None where a Child Run never meets it, or the Task that adds it hasn't).
    """

    code: str
    wire_code: str
    own: str
    as_child: str | None = None


REASONS = {
    r.code: r
    for r in (
        Reason(RUN_STATE, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            ISSUE_MOVED,
            "task_changed",
            "The Task's Issue changed meanwhile.",
            "Its Task is no longer linked to the Issue.",
        ),
        Reason(
            PARENT_ENDED,
            "run_not_retryable",
            "Its Parent Run has ended, so this Child Run is not retried on its own.",
        ),
        Reason(NO_ENDED_STEP, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            COMBINE_NOT_PUT_BACK,
            "run_not_retryable",
            "The branch of the cancelled Combine step is yet to be put back, once its Agent "
            "has stopped. Retry then.",
            "Its Combine step's branch is yet to be put back, once its Agent has stopped.",
        ),
        Reason(CHILDREN_NOT_BROUGHT_BACK, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            TRACK_CHANGE_GATE,
            "run_not_retryable",
            _NOT_RETRYABLE,
            "It is at the Track-change Gate.",
        ),
        Reason(CHILD_RUN, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            MERGE_MADE,
            "run_not_retryable",
            "The merge was already made, so the Task is finished at the next Sync.",
            "Its merge was already made.",
        ),
        Reason(TASK_DONE, "task_done", "No Run begins on a Task in Done.", "Its Task is in Done."),
        Reason(TASK_OCCUPIED, "run_unfinished", "This Task already has an unfinished Run."),
        Reason(
            LATER_RUN,
            "run_not_retryable",
            "A later Run of this Task exists, so only that one can be retried.",
            "A later Run of its Task exists.",
        ),
        Reason(TASK_DELETED, "run_not_retryable", _NOT_RETRYABLE, "Its Task was deleted."),
    )
}


@dataclass(frozen=True)
class Refusal:
    """Why the Run is not Retried: the entry of `REASONS` and the message to show."""

    reason: Reason
    message: str

    @property
    def code(self) -> str:
        return self.reason.code


@dataclass(frozen=True)
class Plan:
    """What a Retry of the Run does. `step` is where it ended; `base_limits` those the new
    Attempt starts from (the last Attempt's, none where there is none since the last Answer) and
    `limit_names` the limits its Agent takes (empty for a Step that has no Attempt). `recorded` is
    a Merge step that Failed, its Task since merged, which succeeds from that record. `children`
    is what a Parent Run Cancelled At its Join brings back, None for any other Run.
    """

    step: Step
    steps: tuple[Step, ...]
    base_limits: dict[str, Any]
    limit_names: tuple[str, ...]
    recorded: bool
    children: "ParentRetryPlan | None"


def _refuse(code: str, message: str | None = None) -> Refusal:
    reason = REASONS[code]
    return Refusal(reason, message or reason.own)


def decide(db: Session, run: Run) -> Refusal | Plan:
    """Whether the Run is Retried, checked in this order: its state, its Issue, its Parent, the
    Step where it ended, and what that Step, its Children, its Task and its later Runs say.
    """
    task = db.get(Task, run.task_id)
    if task is None:
        return _refuse(TASK_DELETED)
    if run.state not in ("failed", "cancelled"):
        return _refuse(RUN_STATE)
    if task_text.issue_moved(run, task):
        return _refuse(ISSUE_MOVED)
    # A Child Run is retried only with its Parent Run unfinished (at its Join, which a Failed one
    # holds): once the Parent has ended, its commits would land on a branch no Join combines, its
    # Join passes without a Cancelled one, and a stacked one would wait for good (ADR-0024).
    if run.parent_run_id is not None:
        parent = db.get(Run, run.parent_run_id)
        if parent is None:
            return _refuse(RUN_STATE)
        if parent.state not in UNFINISHED_RUN_STATES:
            return _refuse(
                PARENT_ENDED,
                f"Its Parent Run {parent.id} has ended, so this Child Run is not retried on "
                "its own. Retry the Parent Run to carry it on.",
            )
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    # The Step where it ended. A Run Cancelled before it reached a Step, or Given up after its Step
    # failed, has none that ended with it.
    step = next(
        (s for s in steps if s.state == run.state and not blockers_steps.is_retried(s, steps)),
        None,
    )
    if step is not None and combining_of(step) is not None and run.state == "cancelled":
        return _refuse(COMBINE_NOT_PUT_BACK)
    # A Parent Run Cancelled At its Join brings back the Child Runs its Cancel took with it.
    children = None
    if run.state == "cancelled" and step is not None and step.type == "join":
        children = parent_plan(db, run)
        if not children.offered:  # also a Parent Cancelled before Child Runs were Cancelled so
            return _refuse(CHILDREN_NOT_BROUGHT_BACK)
    # Not yet retried when Cancelled: a Parent Run that has begun Child Runs and ended before its
    # Join is done (they were cancelled with it, so its Join would drop them all), and a Child Run
    # (its Parent's Join passes without it, and a stacked one would wait for good). One that ended
    # after its Join is retried from its Step: its children's work is combined or counted, and
    # nothing is done to them.
    if step is None:
        return _refuse(NO_ENDED_STEP)
    if run.state == "cancelled":
        # The Gate cdeck added for a Track change: `go` picks the Project's Workflow anew, so a
        # Retry could show an Approval for another Workflow than it begins.
        if is_track_gate(step):
            return _refuse(TRACK_CHANGE_GATE)
        if run.parent_run_id is not None:
            return _refuse(CHILD_RUN)
        if children is None and (
            (
                db.exec(select(Run.id).where(Run.parent_run_id == run.id)).first() is not None
                and not any(
                    s.type == "join" and s.position < step.position and s.state == "succeeded"
                    for s in steps
                )
            )
            or step.type == "join"
        ):
            return _refuse(CHILDREN_NOT_BROUGHT_BACK)
        # A Merge step Cancelled while GitHub's merge was in flight has the merge recorded: the
        # Task is finished at the next Sync, and a Retry would merge a merged Pull request again.
        if merge_made(step):
            return _refuse(MERGE_MADE)
    # A Merge step that Failed, its Task since merged from cdeck or finished by a Sync: the Retry
    # is the user's word that it is dealt with, and it succeeds from that record.
    recorded = step.type == "merge" and merged_record(task) is not None
    if task.column == "done" and not (recorded and run.state == "failed"):
        return _refuse(TASK_DONE)
    if task.id in occupancy.unfinished_task_ids(db):
        return _refuse(TASK_OCCUPIED)
    # A Failed or Cancelled Run is retried only as its Task's latest Run (the largest id, as the
    # Card and the Desk take it): an older one would run its old copy of the Workflow and text on
    # top of later work.
    if is_superseded(db, run):
        return _refuse(LATER_RUN)
    base: dict[str, Any] = {}
    names: tuple[str, ...] = ()
    if step.type in ATTEMPT_STEP_TYPES or _resolves(run, step):
        last = last_attempt(db, step.id)
        base = dict(last.limits) if last is not None and last.answer is None else {}
        names = files.limits_taken(_agent_of_step(run, _attempt_definition(run, step)))
    return Plan(step, tuple(steps), base, names, recorded, children)


@dataclass(frozen=True)
class ChildReason:
    """Why a Child Run stays Cancelled. `blocker_task_id` names the child it builds on, for the
    "builds on" codes (None where that child is gone).
    """

    code: str
    message: str
    blocker_task_id: int | None = None


@dataclass(frozen=True)
class Excluded:
    run: Run
    reason: ChildReason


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


def _child_reason(code: str) -> ChildReason:
    message = REASONS[code].as_child
    assert message is not None, code
    return ChildReason(code, message)


def child_refusal(db: Session, run: Run, task: Task | None) -> ChildReason | None:
    """Why a Child Run stays Cancelled when its Parent is Retried: the rules of its own Retry
    (checked in the order `decide` does), apart from its being a Child Run and its Parent being
    unfinished. A Child Cancelled before it reached a Step has none that ended with it, and goes
    back to Queued.
    """
    if task is None:
        return _child_reason(TASK_DELETED)
    if task_text.issue_moved(run, task):
        return _child_reason(ISSUE_MOVED)
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    step = next(
        (s for s in steps if s.state == run.state and not blockers_steps.is_retried(s, steps)),
        None,
    )
    if step is not None:
        if combining_of(step) is not None:
            return _child_reason(COMBINE_NOT_PUT_BACK)
        if is_track_gate(step):
            return _child_reason(TRACK_CHANGE_GATE)
        if merge_made(step):
            return _child_reason(MERGE_MADE)
    if task.column == "done":
        return _child_reason(TASK_DONE)
    if is_superseded(db, run):
        return _child_reason(LATER_RUN)
    return None


def _builds_on(blocker_task: Task | None, blocker_id: int) -> ChildReason:
    title = blocker_task.title if blocker_task is not None else f"Run {blocker_id}"
    return ChildReason(
        BUILDS_ON_CANCELLED,
        f"Builds on {title}, which stays Cancelled.",
        blocker_task.id if blocker_task is not None else None,
    )


def parent_plan(db: Session, parent: Run) -> ParentRetryPlan:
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
    excluded: dict[int, ChildReason] = {}
    for run_id, run in candidates.items():
        if (reason := child_refusal(db, run, tasks[run_id])) is not None:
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
    excluded: dict[int, ChildReason],
    tasks: dict[int | None, Task | None],
) -> ChildReason | None:
    """The reason the Child Run can't come back for what it builds on, if there is one."""
    cancelled_blockers = 0
    for blocker_id in blocker_ids:
        blocker = db.get(Run, blocker_id)
        if blocker is None:
            return ChildReason(BUILDS_ON_DELETED, "Builds on a child whose Task was deleted.")
        if blocker.state != "cancelled":
            continue  # it Completed, or is Failed or running again: the child waits as before
        cancelled_blockers += 1
        if blocker_id in candidates and blocker_id not in excluded:
            continue
        return _builds_on(db.get(Task, blocker.task_id), blocker_id)
    if not blocker_ids and run.blocked_by_run_id is not None:
        # The record of what it builds on went with a Task that was deleted.
        return ChildReason(BUILDS_ON_DELETED, "Builds on a child whose Task was deleted.")
    if run.cancelled_by == cancelling.BLOCKER_CANCELLED and cancelled_blockers == 0:
        # Cancelled for a blocker, yet none of them leads back to a child of this Parent.
        return ChildReason(BUILDS_ON_DELETED, "Builds on a child that is gone.")
    return None
