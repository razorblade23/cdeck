"""Whether a Failed or Cancelled Run may be Retried, and from where: one pure function of the
database, `decide`, for the Run's own Retry (ADR-0047).

Of git it reads only where the branch is, for `retest`; it reads no GitHub and takes no user
input. The Retry calls it before the write lock, to refuse
early and to know which Child Runs' texts to read, and again under the lock, where its answer
counts. The approved text of the Task, and the limits sent, are the Retry's to check.

Each way of refusing is one entry of `REASONS`, with a fine code, the message of the Run's own
Retry (what POST /retry says), and the message of a Child Run staying Cancelled when its Parent is
Retried, where there is one. `parent_plan` is that second reading: which Child Runs a Retry of a
Parent Run, Cancelled At a Join, brings back, and which stay Cancelled (ADR-0024). A Child's
refusal is the Run's own, minus the rules of `_RULES` that are `own_only`, which the Parent's
Retry overrides.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.git import Git
from cdeck.workflows import (
    branch_merging,
    cancelling,
    describing,
    files,
    occupancy,
    plan_limit_fallback,
    repeating,
    retest,
    run_blockers,
    task_text,
)
from cdeck.workflows.models import (
    ATTEMPT_STEP_TYPES,
    MERGE_STEP_TYPE,
    UNFINISHED_RUN_STATES,
    Run,
    Step,
    live,
)
from cdeck.workflows.run_lookup import agent_of_step, attempt_definition, last_attempt
from cdeck.workflows.step_facts import (
    is_suggestion_gate,
    is_superseded,
    is_track_gate,
    merge_made,
    merged_record,
    resolves,
)

# The codes, in the order the rules are checked.
RUN_STATE = "run_state"
ISSUE_MOVED = "issue_moved"
PARENT_ENDED = "parent_ended"
NO_ENDED_STEP = "no_ended_step"
REPEAT_SPENT = "repeat_spent"
COMBINE_NOT_PUT_BACK = "combine_not_put_back"
CHILDREN_NOT_BROUGHT_BACK = "children_not_brought_back"
TRACK_CHANGE_GATE = "track_change_gate"
SUGGESTION_GATE = "suggestion_gate"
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
    Cancelled (None where a Child Run never meets it).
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
            REPEAT_SPENT,
            "run_not_retryable",
            "The Repeat step spent its Passes without `until` matching, and a Retry would only "
            "spend them again.",
        ),
        Reason(
            COMBINE_NOT_PUT_BACK,
            "run_not_retryable",
            "The branch of the cancelled step is yet to be put back, once its Agent has "
            "stopped. Retry then.",
            "Its step's branch is yet to be put back, once its Agent has stopped.",
        ),
        Reason(CHILDREN_NOT_BROUGHT_BACK, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            TRACK_CHANGE_GATE,
            "run_not_retryable",
            _NOT_RETRYABLE,
            "It is at the Track-change Gate.",
        ),
        Reason(
            SUGGESTION_GATE,
            "run_not_retryable",
            _NOT_RETRYABLE,
            "It is at the Gate of a suggestion of Triage.",
        ),
        Reason(CHILD_RUN, "run_not_retryable", _NOT_RETRYABLE),
        Reason(
            MERGE_MADE,
            "run_not_retryable",
            "The merge was already made, so the Task is finished at the next Sync.",
            "Its merge was already made.",
        ),
        Reason(TASK_DONE, "task_done", "No Run begins on a Task in Done.", "Its Task is in Done."),
        Reason(
            TASK_OCCUPIED,
            "run_unfinished",
            "This Task already has an unfinished Run.",
            "Its Task has another unfinished Run.",
        ),
        Reason(
            LATER_RUN,
            "run_not_retryable",
            "A later Run of this Task exists, so only that one can be retried.",
            "A later Run of its Task exists.",
        ),
        Reason(TASK_DELETED, "run_not_retryable", _NOT_RETRYABLE, "Its Task was deleted."),
    )
}

# What a Child Run staying Cancelled is told, by the code of the rule that refuses it.
AS_CHILD = {code: r.as_child for code, r in REASONS.items() if r.as_child is not None}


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
    """What a Retry of the Run does. `step` is where it ended; `going_back` is set where the Step is
    a Merge step whose branch has moved since the tested step ran (`retest.of`), and unless that
    is blocked, the Retry goes back to its record, to which `base_limits`, `agent` and
    `limit_names` then belong. `base_limits` are those the new
    Attempt starts from (the last Attempt's, none where there is none since the last Answer),
    `agent` the key of the Agent that works on it and `limit_names` the limits that Agent takes
    (None and empty for a Step that has no Attempt). `recorded` is
    a Merge step that Failed, its Task since merged, which succeeds from that record. `children`
    is what a Parent Run Cancelled At its Join brings back, None for any other Run.
    """

    step: Step
    steps: tuple[Step, ...]
    base_limits: dict[str, Any]
    agent: str | None
    limit_names: tuple[files.LimitName, ...]
    recorded: bool
    children: "ParentRetryPlan | None"
    limits_refused: str | None = None  # why a Retry that sends limits is refused, in words
    going_back: retest.Retest | None = None

    @property
    def back_to(self) -> Step | None:
        """The record the Retry goes back to, None where it carries on at `step`."""
        again = self.going_back
        return None if again is None or again.blocked else again.record


def _refuse(code: str, message: str | None = None) -> Refusal:
    reason = REASONS[code]
    return Refusal(reason, message or reason.own)


def ended_step(run: Run, steps: list[Step]) -> Step | None:
    """The Step where the Run ended. A Run Cancelled before it reached a Step, or Given up after
    its Step failed, has none that ended with it. A Run never fails at a step that writes the Pull
    request's description, which it goes on past, so a Failed one is where it ended only where
    there is no other.
    """
    steps = live(steps)
    ended = [s for s in steps if s.state == run.state and not branch_merging.is_retried(s, steps)]
    if run.state == "failed":
        ended = [s for s in ended if not describing.writes_description(s)] or ended
    # A Cancel ends a Repeat step with the Step of its Pass that was running: that is the one.
    return next((s for s in ended if s.type != repeating.TYPE), ended[0] if ended else None)


class _Facts:
    """What the rules look at for one Run, each read from the database once and when first asked
    for. A Child Run staying Cancelled has no `children`: its Parent's Retry is being decided.
    """

    def __init__(self, db: Session, run: Run, task: Task, *, as_child: bool = False) -> None:
        self.db, self.run, self.task, self.as_child = db, run, task, as_child

    @property
    def cancelled(self) -> bool:
        return self.run.state == "cancelled"

    @cached_property
    def parent(self) -> Run | None:
        parent_id = self.run.parent_run_id
        return None if parent_id is None else self.db.get(Run, parent_id)

    @cached_property
    def steps(self) -> list[Step]:
        query = select(Step).where(Step.run_id == self.run.id).order_by(col(Step.position))
        return list(self.db.exec(query))

    @cached_property
    def step(self) -> Step | None:
        return ended_step(self.run, self.steps)

    @cached_property
    def children(self) -> "ParentRetryPlan | None":
        """What a Parent Run Cancelled At its Join brings back, None for any other Run."""
        if self.as_child or not self.cancelled or self.step is None or self.step.type != "join":
            return None
        return parent_plan(self.db, self.run)

    @cached_property
    def recorded(self) -> bool:
        """Whether the Step is a Merge step that Failed, its Task since merged from cdeck or
        finished by a Sync: the Retry is the user's word that it is dealt with, and it succeeds
        from that record.
        """
        step = self.step
        return (
            step is not None
            and step.type == MERGE_STEP_TYPE
            and merged_record(self.task) is not None
        )


def _repeat_spent(f: _Facts) -> bool:
    return f.step is not None and f.step.failure_reason == repeating.SPENT


def _parent_gone(f: _Facts) -> bool:
    return f.run.parent_run_id is not None and f.parent is None


def _parent_ended(f: _Facts) -> bool:
    return f.parent is not None and f.parent.state not in UNFINISHED_RUN_STATES


def _parent_ended_message(f: _Facts) -> str:
    assert f.parent is not None
    return (
        f"Its Parent Run {f.parent.id} has ended, so this Child Run is not retried on its own. "
        "Retry the Parent Run to carry it on."
    )


def _brings_no_children_back(f: _Facts) -> bool:
    # Also a Parent Cancelled before Child Runs were Cancelled so.
    return f.children is not None and not f.children.offered


def _began_children_before_its_join(f: _Facts) -> bool:
    """Whether the Run has begun Child Runs and ended before its Join is done: they were
    cancelled with it, so its Join would drop them all. One that ended after its Join is retried
    from its Step: its children's work is combined or counted, and nothing is done to them.
    """
    step = f.step
    if not f.cancelled or step is None or f.children is not None:
        return False
    has_child_runs = f.db.exec(select(Run.id).where(Run.parent_run_id == f.run.id)).first()
    joined_before = any(
        s.type == "join" and s.position < step.position and s.state == "succeeded" for s in f.steps
    )
    return has_child_runs is not None and not joined_before


def _at_track_gate(f: _Facts) -> bool:
    """The Gate cdeck added for a Track change: `go` picks the Project's Workflow anew, so a Retry
    could show an Approval for another Workflow than it begins.
    """
    return f.cancelled and f.step is not None and is_track_gate(f.step)


def _at_suggestion_gate(f: _Facts) -> bool:
    """As at the Track-change Gate: what was suggested is a Gate of cdeck's own, which is not
    opened again.
    """
    return f.cancelled and f.step is not None and is_suggestion_gate(f.step)


def _combine_not_put_back(f: _Facts) -> bool:
    return f.cancelled and f.step is not None and branch_merging.holds_branch(f.step)


def _merge_made_when_cancelled(f: _Facts) -> bool:
    """A Merge step Cancelled while GitHub's merge was in flight has the merge recorded: the Task
    is finished at the next Sync, and a Retry would merge a merged Pull request again.
    """
    return f.cancelled and f.step is not None and merge_made(f.step)


def _task_done(f: _Facts) -> bool:
    return f.task.column == "done" and not (f.recorded and f.run.state == "failed")


@dataclass(frozen=True)
class _Rule:
    """One way of refusing, `test` true where it applies. `own_only` rules are the Run's own
    Retry's alone: a Child Run staying Cancelled is exempt from them (it is a Child Run whose
    Parent is being Retried, and its Parent's Retry overrides where it ended, and what its Join
    holds).
    `message` is where the entry's own message needs more than the entry.
    """

    code: str
    test: Callable[[_Facts], bool]
    own_only: bool = False
    message: Callable[[_Facts], str] | None = None


_PARENT_GONE = _Rule(RUN_STATE, _parent_gone, own_only=True)
_PARENT_ENDED = _Rule(PARENT_ENDED, _parent_ended, own_only=True, message=_parent_ended_message)

# The order the rules are checked in, for a Run's own Retry and a Child Run staying Cancelled.
_RULES = (
    _Rule(RUN_STATE, lambda f: f.run.state not in ("failed", "cancelled"), own_only=True),
    _Rule(ISSUE_MOVED, lambda f: task_text.issue_moved(f.run, f.task)),
    # A Child Run is retried only with its Parent Run unfinished (at its Join, which a Failed one
    # holds): once the Parent has ended, its commits would land on a branch no Join combines, its
    # Join passes without a Cancelled one, and a stacked one would wait for good (ADR-0024).
    _PARENT_GONE,
    _PARENT_ENDED,
    _Rule(COMBINE_NOT_PUT_BACK, _combine_not_put_back),
    _Rule(CHILDREN_NOT_BROUGHT_BACK, _brings_no_children_back, own_only=True),
    # A Child Cancelled before it reached a Step has none that ended with it, and goes back to
    # Queued.
    _Rule(NO_ENDED_STEP, lambda f: f.step is None, own_only=True),
    # A Retry carries on in the Pass that failed (ADR-0063); one that ended its Repeat step, by
    # spending `max`, has no Pass left to carry on in.
    _Rule(REPEAT_SPENT, _repeat_spent, own_only=True),
    _Rule(TRACK_CHANGE_GATE, _at_track_gate),
    _Rule(SUGGESTION_GATE, _at_suggestion_gate),
    _Rule(CHILD_RUN, lambda f: f.cancelled and f.run.parent_run_id is not None, own_only=True),
    _Rule(CHILDREN_NOT_BROUGHT_BACK, _began_children_before_its_join, own_only=True),
    _Rule(MERGE_MADE, _merge_made_when_cancelled),
    _Rule(TASK_DONE, _task_done),
    _Rule(TASK_OCCUPIED, lambda f: f.task.id in occupancy.unfinished_task_ids(f.db)),
    # A Failed or Cancelled Run is retried only as its Task's latest Run (the largest id, as the
    # Card and the Desk take it): an older one would run its old copy of the Workflow and text on
    # top of later work.
    _Rule(LATER_RUN, lambda f: is_superseded(f.db, f.run)),
)

# The codes a Child Run staying Cancelled can be given: all have a phrasing of their own.
CHILD_CODES = (TASK_DELETED, *(r.code for r in _RULES if not r.own_only))


def _first_refusal(facts: _Facts) -> _Rule | None:
    return next((r for r in _RULES if not (facts.as_child and r.own_only) and r.test(facts)), None)


def parent_refusal(db: Session, run: Run, task: Task) -> Refusal | None:
    """Why a Child Run is not Retried, or its Accept taken, on its own: its Parent Run is gone or
    has ended. None for a Run that is not a Child, or whose Parent is unfinished.
    """
    facts = _Facts(db, run, task)
    for rule in (_PARENT_GONE, _PARENT_ENDED):
        if rule.test(facts):
            return _refuse(rule.code, rule.message(facts) if rule.message else None)
    return None


def decide(db: Session, run: Run, git: Git | None) -> Refusal | Plan:
    """Whether the Run is Retried, checked in the order of `_RULES`: its Task, its state, its
    Issue, its Parent, the Step where it ended, and what that Step, its Children, its Task and
    its later Runs say.
    """
    task = db.get(Task, run.task_id)
    if task is None:
        return _refuse(TASK_DELETED)
    facts = _Facts(db, run, task)
    if (rule := _first_refusal(facts)) is not None:
        return _refuse(rule.code, rule.message(facts) if rule.message else None)
    ended = facts.step
    assert ended is not None  # NO_ENDED_STEP would have refused
    again = None
    if (
        git is not None
        and run.state == "failed"
        and ended.type == MERGE_STEP_TYPE
        and not facts.recorded
    ):
        again = retest.of(db, git, run, ended, facts.steps)
    # The Step that gets the new Attempt.
    step = ended if again is None or again.blocked else again.record
    base: dict[str, Any] = {}
    agent, names, refused = None, (), None
    if step.type in ATTEMPT_STEP_TYPES or resolves(run, step):
        last = last_attempt(db, step.id)
        merges = step.type == MERGE_STEP_TYPE
        if merges and last is not None and branch_merging.is_fix_attempt(last):
            refused = (
                "The last Attempt fixed failed checks, whose limits a Retry does not set: they "
                "are those of `fix_checks`."
            )
        else:
            # A Merge step's limits are those of the Agent that resolves (ADR-0068).
            definition = (
                branch_merging.agent_definition(run, step)
                if merges
                else attempt_definition(run, step)
            )
            if last is not None and last.answer is None:
                base = plan_limit_fallback.limits_to_carry(run, definition, last)
            agent = agent_of_step(run, definition)
            names = files.limits_taken(agent)
    return Plan(
        ended,
        tuple(facts.steps),
        base,
        agent,
        names,
        facts.recorded,
        facts.children,
        refused,
        again,
    )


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


def child_refusal(db: Session, run: Run, task: Task | None) -> ChildReason | None:
    """Why a Child Run stays Cancelled when its Parent is Retried: the rules of its own Retry,
    checked in the same order (`_RULES`), apart from those only a Run's own Retry has.
    """
    if task is None:
        return ChildReason(TASK_DELETED, AS_CHILD[TASK_DELETED])
    rule = _first_refusal(_Facts(db, run, task, as_child=True))
    return None if rule is None else ChildReason(rule.code, AS_CHILD[rule.code])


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
