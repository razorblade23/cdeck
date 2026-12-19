"""The merging steps' one front (ADR-0055): the Combine step (ADR-0029, ADR-0038) and a Child Run's
step that merges its blockers (ADR-0049).

Outside code imports from this package and nothing under it; `tests/test_branch_merging_imports.py`
checks it, with an allow-list of the parts still imported from outside. This front re-exports the
records the steps keep (`Step.combining`, `Attempt.merging`) and the verbs that `runs.py`,
`cancelling` and `retry_plan` call at each point of a Run's life: Cancel, failure, the stop sweep,
the end of an Attempt, Accept and the Gate's Answer.

It imports only `record`, which builds on the models alone, so that `run_context` and `run_lookup`,
which the other parts build on, can import it. The verbs that need the other parts import them where
they are called.
"""

from typing import TYPE_CHECKING, Any, cast

from sqlmodel import select

from cdeck.workflows.branch_merging.record import (
    BLOCKERS_TYPE,
    MERGING_STEP_TYPES,
    CombineMerge,
    Combining,
    Kept,
    combining_of,
    fix_merging,
    merge_of,
    set_combining,
    set_merge,
    stored_merging,
)
from cdeck.workflows.models import Step

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from sqlmodel import Session

    from cdeck.board.models import Task
    from cdeck.git import Git
    from cdeck.workflows import stacking
    from cdeck.workflows.models import Attempt, Run
    from cdeck.workflows.run_context import AgentSteps, RunContext


def carry_out(ctx: "AgentSteps", db: "Session", run: "Run", step: "Step") -> bool:
    """Carry a Combine step, or the step that merges a Child Run's blockers, on from wherever it has
    got to, as its Policy says: wait for what holds it up, merge, start an Attempt where a Conflict
    needs one, and carry the Run on or fail the step. Whether anything changed.
    """
    # Here: the parts build on `run_context`, which imports this package.
    from cdeck.workflows.branch_merging import policy

    return policy.carry_out(ctx, db, run, step)


# --- what kind of step ---------------------------------------------------------------------------


def is_merging(step: "Step") -> bool:
    """Whether the step is a Combine step or the step that merges a Child Run's blockers."""
    return step.type in MERGING_STEP_TYPES


def merges_blockers(step: "Step") -> bool:
    """Whether the step is the one that merges a Child Run's blockers (ADR-0049)."""
    return step.type == BLOCKERS_TYPE


def holds_branch(step: "Step") -> bool:
    """Whether the step has merged, or is to, and so has a branch to put back (ADR-0038)."""
    return combining_of(step) is not None


def waits(step: "Step") -> bool:
    """Whether the step waits for a place under the cap to start an Attempt at a Conflict."""
    return (at := combining_of(step)) is not None and at.waits


def undoing(step: "Step") -> bool:
    """Whether cdeck is undoing the merge of an Attempt that asked. Questions whose merge was being
    undone as cdeck stopped passed the checks then.
    """
    return (at := combining_of(step)) is not None and at.unmerging


def has_kept(attempt: "Attempt | None") -> bool:
    """Whether the Attempt kept what it resolved, to make the merges again on an Accept."""
    from cdeck.workflows.branch_merging import resolutions

    return resolutions.has_kept(attempt)


def agent_definition(run: "Run", step: "Step") -> dict[str, Any]:
    """The Agent step the Attempts of a merging step stand for: for a Combine step the Agent step
    its `resolve` stands for (ADR-0038), for the step that merges a Child Run's blockers the
    `resolve` the Run holds, with the Grants it names (ADR-0049).
    """
    # Here: the parts build on `run_lookup`, which imports this package.
    from cdeck.workflows import run_lookup
    from cdeck.workflows.branch_merging import blockers, resolving

    if step.type == BLOCKERS_TYPE:
        return blockers.agent_definition(run)
    return resolving.agent_definition(run_lookup.definition_of(run, step.key))


# --- the Gate's keys and words -------------------------------------------------------------------


def is_gate_key(key: str) -> bool:
    """Whether a Step with this key is the Gate cdeck wrote for a Combine step."""
    from cdeck.workflows.branch_merging import resolving

    return resolving.is_gate_key(key)


def answer_effects(gate: dict[str, Any]) -> dict[str, str]:
    """What each Answer of the Gate cdeck wrote for a Combine step will do, by its name."""
    from cdeck.workflows.branch_merging import resolving

    return resolving.answer_effects(gate)


def merge_named(attempt: "Attempt") -> str | None:
    """The merge an Attempt is for, in words, or None for one that is for none (an Attempt of a
    Merge step has none).
    """
    from cdeck.workflows.branch_merging import resolving

    return resolving.merge_named(merge_of(attempt))


# --- what the Run page shows ---------------------------------------------------------------------


def resolutions_shown(
    ctx: "RunContext", db: "Session", run: "Run", step: "Step"
) -> dict[str, Any] | None:
    """What the Run page shows of the Conflicts an Agent resolved, on the Gate of a Combine step
    and on the step that merges a Child Run's blockers: `resolutions`, `left_at`, the commit cdeck
    left the branch at, `tip`, where the branch is now or was when the Gate was answered (None if
    it is gone, and for blockers), and `moved`, whether that is elsewhere (None where that can't
    be told). None for any other Step, or one with no Resolution.
    """
    from cdeck.workflows.branch_merging import blockers, gate

    return gate.resolutions_at(ctx, db, run, step) or blockers.resolutions_of(db, step)


def accept_note(step: "Step", last: "Attempt | None") -> str | None:
    """What Accepting the failed merging step does, for the Run page to show with the offer; None
    for any other Step or where Accept is not offered.
    """
    from cdeck.workflows.branch_merging import resolutions

    return resolutions.accept_note(step, last)


# --- the step that merges a Child Run's blockers -------------------------------------------------


def blockers_added(
    ctx: "AgentSteps",
    db: "Session",
    run: "Run",
    task: "Task",
    step: "Step",
    error: "stacking.StackingFailed",
) -> bool:
    """Where merging the blockers met a Conflict before the Run's first step that changes files: if
    an Agent may resolve it, put the step that merges them in the place of `step`, which has not
    begun, and return True. Otherwise fail `step`, and return False.
    """
    from cdeck.workflows.branch_merging import blockers

    return blockers.take_over(ctx, db, run, task, step, error)


def begin_again(db: "Session", run: "Run", steps: "list[Step]", limits: dict[str, Any]) -> None:
    """A Retry of a Child Run that ended at a step that merges its blockers: they are merged anew,
    in a step of its own, with `limits` for each Attempt. The step that ended stays as it ended.
    """
    from cdeck.workflows.branch_merging import blockers

    blockers.begin_again(db, run, steps, limits)


def is_retried(step: "Step", steps: "list[Step]") -> bool:
    """Whether the step is a blockers step of an earlier try, which stays as it ended: a step
    follows it. The step a Run has ended at is the last.
    """
    from cdeck.workflows.branch_merging import blockers

    return blockers.is_retried(step, steps)


# --- an Attempt ends -----------------------------------------------------------------------------


def attempt_ended(
    ctx: "AgentSteps",
    db: "Session",
    run: "Run",
    step: "Step",
    attempt: "Attempt",
    output: dict[str, Any],
    found: Any,
) -> None:
    """The Attempt of a merging step ended with `output` that passed its schema: take what the
    Agent gave, which is no result of the step, or fail the step. A Combine step's Agent may ask
    instead (the Run is left Asking). The next merge follows when the Run is next looked at.
    `found` is what the checks after the step found, if they were made.
    """
    from cdeck.workflows.branch_merging import conflicts, resolving

    if step.type == "combine" and output["outcome"] == resolving.ASKING:
        conflicts.take_questions(ctx, db, run, step, attempt, output["questions"], found)
    else:
        conflicts.take_resolution(ctx, run, step, attempt, output, found)


def note_moves(ctx: "RunContext", step: "Step", attempt: "Attempt", note: str) -> str:
    """`note`, with what the Attempt did to the Task's own branch put before it."""
    from cdeck.workflows.branch_merging import conflicts

    return conflicts.note_moves(ctx, step, attempt, note)


def carried_on_unanswered(ctx: "RunContext", run: "Run", step: "Step", attempt: "Attempt") -> bool:
    """The user carried on without answering what the Attempt asked. A Combine step, which has no
    output while its Conflict is unresolved, fails, and its branch is put back (ADR-0038): True. For
    any other step nothing is done, and it is left to succeed: False.
    """
    from cdeck.workflows.branch_merging import resolving

    if step.type != "combine":
        return False
    message = (
        "You carried on without answering what the Agent asked about "
        f"{resolving.merge_named(merge_of(attempt))}."
    )
    ctx.fail(run, step, "combine_conflict", message)
    return True


# --- Accept --------------------------------------------------------------------------------------


def check_accept(ctx: "RunContext", db: "Session", task: "Task", last: "Attempt | None") -> None:
    """Refuse an Accept of the failed merging step whose last Attempt this is, if what the Attempt
    resolved can't be put back onto the branch. Nothing is changed.
    """
    from cdeck.workflows.branch_merging import resolutions

    resolutions.check_accept(ctx, db, task, last)


def begin_accept(step: "Step", task: "Task", last: "Attempt | None") -> None:
    """Begin an Accept: what the step's Agent resolved is put back onto the branch, carried out when
    the Run is next looked at.
    """
    from cdeck.workflows.branch_merging import resolutions

    resolutions.begin_accept(step, task, last)


# --- the Gate ------------------------------------------------------------------------------------


def gate_answered(ctx: "AgentSteps", db: "Session", run: "Run", gate: "Step", key: str) -> None:
    """Carry the Run on after the Answer at the Gate of the Combine step `key`: `go` gives the step
    its result, `no` puts the branch back and fails the step. Raises where `go` is refused, with the
    Gate still to answer.
    """
    from cdeck.workflows.branch_merging import gate as gate_part

    gate_part.settle_gate(ctx, db, run, gate, key)


# --- Cancel, failure and the stop sweep ----------------------------------------------------------


def cancelling(ctx: "AgentSteps", db: "Session", run: "Run") -> "Step | None":
    """Before the Run is cancelled: note on a waiting Gate what it said of the branch, which goes
    on, and return the merging step whose branch is to be put back once it is, if no Agent is at
    work on it. Where one is, `put_back_awaiting` does it once the Agent has stopped.
    """
    from cdeck.workflows.branch_merging import branch, gate

    held = branch.step_to_put_back(ctx, db, cast("int", run.id))
    for step in db.exec(select(Step).where(Step.run_id == run.id, Step.state == "waiting")):
        gate.keep_where_branch_is(ctx, db, run, step)  # before a put back moves it
    return held


def cancelled(ctx: "RunContext", step: "Step") -> None:
    """The Run is cancelled: put the branch of the step back, at its Gate or between two merges."""
    from cdeck.workflows.branch_merging import branch

    branch.put_back_cancelled(ctx, step)


def failing(
    ctx: "RunContext", step: "Step", reason: str, message: str | None, texts: dict[str, str]
) -> tuple[str, str | None, dict[str, str]]:
    """A step is to fail with `reason` and `message`, `texts` being the words of the reasons: the
    reason, message and texts to record. A step that holds a branch puts it back, whatever it failed
    for, and a branch that could not be put back is the reason then.
    """
    if not holds_branch(step):
        return reason, message, texts
    from cdeck.workflows.branch_merging import branch, resolving

    texts = {**texts, **resolving.FAILURE_TEXT}
    reason, message = branch.put_back_on_failure(ctx, step, reason, message, texts)
    return reason, message, texts


def put_back_awaiting(ctx: "RunContext", db: "Session") -> list[int]:
    """The stop sweep: put back the branch of each cancelled step whose Agent has stopped, or had
    none, and the ids of their Tasks. The caller holds the write lock and commits.
    """
    from cdeck.workflows.branch_merging import branch

    return branch.put_back_awaiting(ctx, db)


def tolerates_own_moves(
    git: "Git",
    directory: str,
    db: "Session",
    project_id: int,
    branch_name: str,
    old: str,
    new: str,
    since: "datetime",
    is_busy: "Callable[[], bool]",
) -> bool | None:
    """Whether the branch of another Task, which went from `old` to `new` while a step of this Task
    ran since `since`, was moved only by the merging steps (ADR-0038), put-backs included, and by
    commits added to it. None if cdeck made no move of it then, which leaves the question to the
    ordinary check.
    """
    from cdeck.workflows.branch_merging import branch

    return branch.tolerates_own_moves(
        git, directory, db, project_id, branch_name, old, new, since, is_busy
    )


def task_deleted_or_done(step: "Step", *, deleted: bool, done_at_gate: bool) -> None:
    """The Task of a Cancelled Run was deleted, or finished with the step At its Gate, so that all
    was merged and the user kept it. git is not asked, so the branch stays as it is. A step that
    holds no branch, or any other cause, is left as it is.
    """
    if (at := combining_of(step)) is None or not (deleted or done_at_gate):
        return
    if not deleted:
        step.failure_message = (
            f"cdeck left {at.branch} as it is. It was at {at.start} before the step."
        )
    set_combining(step, None)


__all__ = [
    "MERGING_STEP_TYPES",
    "CombineMerge",
    "Combining",
    "Kept",
    "accept_note",
    "agent_definition",
    "answer_effects",
    "attempt_ended",
    "begin_accept",
    "begin_again",
    "blockers_added",
    "cancelled",
    "cancelling",
    "carried_on_unanswered",
    "carry_out",
    "check_accept",
    "combining_of",
    "failing",
    "fix_merging",
    "gate_answered",
    "has_kept",
    "holds_branch",
    "is_gate_key",
    "is_merging",
    "is_retried",
    "merge_named",
    "merge_of",
    "merges_blockers",
    "note_moves",
    "put_back_awaiting",
    "resolutions_shown",
    "set_combining",
    "set_merge",
    "stored_merging",
    "task_deleted_or_done",
    "tolerates_own_moves",
    "undoing",
    "waits",
]
