"""The merging steps' one front (ADR-0055): the Combine step (ADR-0029, ADR-0038) and a Child Run's
step that merges its blockers (ADR-0049).

Outside code imports from this package and nothing under it; `tests/test_branch_merging_imports.py`
checks it. This front re-exports the records the steps keep (`Step.combining`, `Attempt.merging`),
the Step kinds `COMBINE_KIND` and `BLOCKERS_KIND` (ADR-0056), which `Runs` finds in the registry for
each point of a Step's life, and the verbs that `runs.py`, `workflows.cancelling` and
`retry_plan` call for what is not a Step kind's: Cancel, failure, the stop sweep and the Gate's
Answer.

It imports only `record` and `proof`, which build on the models and git alone, and the light
Step kinds, so that `run_context` and `run_lookup`, which the other parts build on, can import it.
The verbs that need the other parts import them where they are called.
"""

from typing import TYPE_CHECKING, Any, cast

from sqlmodel import select

from cdeck.workflows.branch_merging.kinds import BLOCKERS_KIND, COMBINE_KIND
from cdeck.workflows.branch_merging.proof import TaskResolutions, task_resolutions, tested
from cdeck.workflows.branch_merging.record import (
    BLOCKERS_TYPE,
    COMBINE_TYPE,
    MERGING_STEP_TYPES,
    ROUNDS_STEP_TYPES,
    CombineMerge,
    Kept,
    combining_of,
    fix_merging,
    is_fix_attempt,
    merge_of,
    set_combining,
    stored_merging,
)
from cdeck.workflows.models import RESOLVE_STEP_TYPE, Step

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from sqlmodel import Session

    from cdeck.board.models import Task
    from cdeck.workflows import stacking
    from cdeck.workflows.models import Attempt, Run
    from cdeck.workflows.run_context import AgentSteps, Look, RunContext


# --- what kind of step ---------------------------------------------------------------------------


def is_merging(step: "Step") -> bool:
    """Whether the step is a Combine step or the step that merges a Child Run's blockers."""
    return step.type in MERGING_STEP_TYPES


def agent_is_for_conflicts(step: "Step") -> bool:
    """Whether an Agent works on the step only where there is a Conflict, and its Attempts are
    what `agent_definition` says: a merging step and the step you ask to resolve one.
    """
    return step.type in (*MERGING_STEP_TYPES, RESOLVE_STEP_TYPE)


def merges_blockers(step: "Step") -> bool:
    """Whether the step is the one that merges a Child Run's blockers (ADR-0049)."""
    return step.type == BLOCKERS_TYPE


def holds_branch(step: "Step") -> bool:
    """Whether the step has merged, or is to, and so has a branch to put back (ADR-0038)."""
    return combining_of(step) is not None


def undoing(step: "Step") -> bool:
    """Whether cdeck is undoing the merge of an Attempt that asked. Questions whose merge was being
    undone as cdeck stopped passed the checks then.
    """
    return (at := combining_of(step)) is not None and at.unmerging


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
    definition = run_lookup.definition_of(run, step.key)
    if step.type in ROUNDS_STEP_TYPES:  # no asking; `rounds` are the step's (ADR-0068)
        settings = {k: v for k, v in definition["resolve"].items() if k != "rounds"}
        return resolving.agent_definition({**definition, "resolve": settings}, asking=False)
    return resolving.agent_definition(definition)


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


def is_retried(step: "Step", steps: "list[Step]") -> bool:
    """Whether the step is a blockers step of an earlier try, which stays as it ended: a step
    follows it. The step a Run has ended at is the last.
    """
    from cdeck.workflows.branch_merging import blockers

    return blockers.is_retried(step, steps)


# --- an Attempt ends -----------------------------------------------------------------------------


def note_moves(ctx: "RunContext", step: "Step", attempt: "Attempt", note: str) -> str:
    """`note`, with what the Attempt did to the Task's own branch put before it."""
    from cdeck.workflows.branch_merging import conflicts

    return conflicts.note_moves(ctx, step, attempt, note)


def carry_on_fails(step: "Step") -> bool:
    """Whether carrying on without answering what an Attempt of the step asked fails the step: a
    Combine step has no output while its Conflict is unresolved (ADR-0038).
    """
    return step.type == COMBINE_TYPE


def carried_on_unanswered(ctx: "RunContext", run: "Run", step: "Step", attempt: "Attempt") -> bool:
    """The user carried on without answering what the Attempt asked. A Combine step, which has no
    output while its Conflict is unresolved, fails, and its branch is put back (ADR-0038): True. For
    any other step nothing is done, and it is left to succeed: False.
    """
    from cdeck.workflows.branch_merging import resolving

    if not carry_on_fails(step):
        return False
    message = (
        "You carried on without answering what the Agent asked about "
        f"{resolving.merge_named(merge_of(attempt))}."
    )
    ctx.fail(run, step, "combine_conflict", message)
    return True


# --- the Gate ------------------------------------------------------------------------------------


def gate_answered(ctx: "AgentSteps", db: "Session", run: "Run", at_gate: "Step", key: str) -> None:
    """Carry the Run on after the Answer at the Gate of the Combine step `key`: `go` gives the step
    its result, `no` puts the branch back and fails the step. Raises where `go` is refused, with the
    Gate still to answer.
    """
    from cdeck.workflows.branch_merging import gate

    gate.settle_gate(ctx, db, run, at_gate, key)


# --- the rounds of resolving a Conflict with the default branch (ADR-0068) ----------------------
#
# Of a Step that is no merging step, whose kind carries the rounds and alone pushes or merges:
# those of `ROUNDS_STEP_TYPES`.


def only_yours(paths: list[str]) -> list[str]:
    """Those of the files in Conflict that no Agent may resolve."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.only_yours(paths)


def begin_round(step: "Step", branch_name: str, worktree: str, head: str) -> None:
    """Begin a round from `head`, where the Task's branch is. It is carried out at the looks that
    follow (`carry_round`).
    """
    from cdeck.workflows.branch_merging import rounds

    rounds.begin(step, branch_name, worktree, head)


def round_under_way(step: "Step") -> bool:
    """Whether a round is under way with nothing of it running, for `carry_round` to go on."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.under_way(step)


def round_waits_to_start(step: "Step") -> bool:
    from cdeck.workflows.branch_merging import rounds

    return rounds.waits_to_start(step)


def carry_round(ctx: "AgentSteps", db: "Session", run: "Run", step: "Step", look: "Look") -> bool:
    """Start the Attempt the round waits to start, or put back what an Accept took."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.carry_on(ctx, db, run, step, look)


def leave_rounds(ctx: "AgentSteps", step: "Step") -> None:
    """The Step ends and the branch stays: finished Resolutions are kept, an unfinished round is
    put back, and the record is dropped. From then on nothing is put back.
    """
    from cdeck.workflows.branch_merging import rounds

    rounds.leave(ctx, step)


def resolution_taken(
    ctx: "AgentSteps",
    db: "Session",
    run: "Run",
    step: "Step",
    attempt: "Attempt",
    output: dict[str, Any],
    found: Any,
) -> None:
    """The resolving Attempt ended: commit, and start the Verify commands, or fail the step."""
    from cdeck.workflows.branch_merging import rounds

    rounds.resolution_taken(ctx, db, run, step, attempt, output, found)


def verify_round_fixed(ctx: "AgentSteps", db: "Session", run: "Run", step: "Step") -> None:
    from cdeck.board.projects import get_project
    from cdeck.board.task_lookup import get_task
    from cdeck.workflows.branch_merging import rounds

    rounds.round_fixed(ctx, get_project(db, get_task(db, run.task_id).project_id), step)


def verify_round_launched(ctx: "AgentSteps", step: "Step") -> None:
    from cdeck.workflows.branch_merging import rounds

    rounds.round_launched(ctx.git, step)


def resolution_verified(
    ctx: "AgentSteps", db: "Session", run: "Run", step: "Step", attempt: "Attempt"
) -> str | None:
    """The Verify commands passed on the commit given back; None where the step failed instead."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.verified(ctx, db, run, step, attempt)


def keep_for_accept(
    ctx: "AgentSteps", db: "Session", run: "Run", step: "Step", attempt: "Attempt", note: str
) -> None:
    from cdeck.workflows.branch_merging import rounds

    rounds.keep(ctx, db, run, step, attempt, note)


def list_resolutions(step: "Step") -> list[str]:
    """Have the step's output list the Resolutions its record holds; their merge commits."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.list_resolutions(step)


def only_yours_message(paths: list[str], what: str = "It") -> str:
    """Why no Agent is asked to resolve a Conflict with these files in it."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.only_yours_message(paths, what)


def rounds_spent_message(count: int, then: str = "") -> str:
    """Why no further round begins, after `count` of them."""
    from cdeck.workflows.branch_merging import rounds

    return rounds.rounds_spent_message(count, then)


def has_kept_resolution(attempt: "Attempt | None") -> bool:
    from cdeck.workflows.branch_merging import resolutions

    return resolutions.has_kept(attempt)


def check_accept_resolution(
    ctx: "AgentSteps", db: "Session", task: "Task", attempt: "Attempt | None"
) -> None:
    from cdeck.workflows.branch_merging import resolutions

    resolutions.check_accept(ctx, db, task, attempt)


def accept_resolution(step: "Step", task: "Task", attempt: "Attempt | None") -> None:
    """Have what the Attempt resolved put back onto the branch when the Run is next looked at."""
    from cdeck.workflows.branch_merging import resolutions

    resolutions.begin_accept(step, task, attempt)


# --- Cancel, failure and the stop sweep ----------------------------------------------------------


def before_cancel(ctx: "AgentSteps", db: "Session", run: "Run") -> "Step | None":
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
    db: "Session",
    project_id: int,
    branch_name: str,
    old: str,
    new: str,
    since: "datetime",
    passes: "Callable[[str, str], bool]",
) -> bool:
    """Whether the branch of another Task, which went from `old` to `new` while a step of this Task
    ran since `since`, was moved by the merging steps (ADR-0038), put-backs included, and otherwise
    only in ways that `passes(old, new)` lets through. False if cdeck made no move of it then.
    """
    from cdeck.workflows.branch_merging import branch

    return branch.tolerates_own_moves(db, project_id, branch_name, old, new, since, passes)


def kept_on_rerun(step: "Step") -> dict[str, Any] | None:
    """The output of a Step that is to run again: None, but for a Combine step whose earlier try
    may have left its merges on the branch, whose Tasks' Tracks `merge_permission` still asks.
    """
    combined = (step.output or {}).get("combined") if step.type == "combine" else None
    return {"combined": combined} if combined else None


def task_deleted_or_done(step: "Step", *, deleted: bool, done_at_gate: bool) -> None:
    """The Task of a Cancelled Run was deleted, or finished with the step At its Gate, so that all
    was merged and the user kept it. git is not asked, so the branch stays as it is. A step that
    holds no branch, or any other cause, is left as it is.
    """
    if (at := combining_of(step)) is None or not (deleted or done_at_gate):
        return
    if not deleted:
        # The branch keeps the merges: `merge_permission` asks these Tasks' Tracks too.
        step.output = {**(step.output or {}), "combined": at.combined}
        step.failure_message = (
            f"cdeck left {at.branch} as it is. It was at {at.start} before the step."
        )
    set_combining(step, None)


__all__ = [
    "MERGING_STEP_TYPES",
    "ROUNDS_STEP_TYPES",
    "CombineMerge",
    "TaskResolutions",
    "Kept",
    "BLOCKERS_KIND",
    "COMBINE_KIND",
    "accept_note",
    "accept_resolution",
    "begin_round",
    "carry_round",
    "check_accept_resolution",
    "has_kept_resolution",
    "keep_for_accept",
    "kept_on_rerun",
    "leave_rounds",
    "list_resolutions",
    "agent_is_for_conflicts",
    "is_fix_attempt",
    "only_yours",
    "only_yours_message",
    "rounds_spent_message",
    "task_resolutions",
    "tested",
    "resolution_taken",
    "resolution_verified",
    "round_under_way",
    "round_waits_to_start",
    "verify_round_fixed",
    "verify_round_launched",
    "agent_definition",
    "answer_effects",
    "blockers_added",
    "cancelled",
    "before_cancel",
    "carried_on_unanswered",
    "failing",
    "fix_merging",
    "gate_answered",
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
    "stored_merging",
    "task_deleted_or_done",
    "tolerates_own_moves",
    "undoing",
]
