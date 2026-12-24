"""A Merge step that resolves its Conflict with the default branch (ADR-0068). The rounds
themselves are `branch_merging`'s: this is what they are to a Merge step. `deciding` says when one
begins (`Resolve`) and when its result may be merged; here is what the step's Step kind does with a
round's Attempts and Verify commands, and what its output lists.

A round's commit that is done with is noted as the step's `end_commit`, which the step compares the
branch with from then on, and listed in the output's `resolved`.
"""

from typing import Any

from sqlmodel import Session

from cdeck.workflows import branch_merging, verify_rounds
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import attempt_definition
from cdeck.workflows.step_kinds.progress import Failed, Progress, Running

# How many times at most a Conflict is resolved, where `resolve` says no `rounds`.
DEFAULT_ROUNDS = 2


def rounds_of(definition: dict[str, Any]) -> int | None:
    """The most rounds the Merge step's `resolve` allows, None for a step without the block."""
    settings = definition.get("resolve")
    if settings is None:
        return None
    return settings.get("rounds", DEFAULT_ROUNDS)


def attempt_ended(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
) -> Progress:
    """The resolving Attempt, or that of a Verify round, ended: its commit is verified, or listed
    for the next look to go on with, or the step fails.
    """
    if attempt.verify_round is None:
        branch_merging.resolution_taken(ctx, db, run, step, attempt, output, found)
        if step.state == "running":
            list_resolutions(step, done=attempt.verification is None)
        return Running()
    definition = attempt_definition(run, step)
    progress = verify_rounds.take(ctx, db, run, step, attempt, output, found, definition)
    if isinstance(progress, Failed):
        if progress.reason == "refs_changed":
            branch_merging.keep_for_accept(ctx, db, run, step, attempt, progress.message or "")
        if progress.reason == "verify_failed":
            return Failed(*verify_failure(progress.message or ""))
        return progress
    if step.state == "running":
        branch_merging.verify_round_fixed(ctx, db, run, step)
    return progress


def list_resolutions(step: Step, *, done: bool) -> None:
    """Have the output list the Resolutions so far. With `done`, the latest one needs no Verify
    command and the step compares the branch with it from now on.
    """
    listed = branch_merging.list_resolutions(step)
    if done and listed:
        step.end_commit = listed[-1]


def verified(ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt) -> Progress:
    """The Verify commands passed: the next look goes on to push and merge."""
    if (commit := branch_merging.resolution_verified(ctx, db, run, step, attempt)) is not None:
        output = step.output or {}
        resolved = [
            {**r, "tested": "verify"} if index == len(output["resolved"]) - 1 else r
            for index, r in enumerate(output["resolved"])
        ]
        step.output = {**output, "resolved": resolved}
        step.end_commit = commit
    return Running()


def verify_failure(message: str) -> tuple[str, str]:
    return "merge_conflict", f"The Verify commands did not pass on the Resolution. {message}"
