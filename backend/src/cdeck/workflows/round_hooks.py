"""What a Step kind that carries rounds of resolving a Conflict with the default branch has in
common (ADR-0068): the Merge step's and that of the Run you ask to resolve one. The rounds
themselves are `branch_merging`'s: this is what they are to a Step kind, its Attempts and Verify
commands, and what its output lists.

A round's commit that is done with is noted as the step's `end_commit`, which the step compares the
branch with from then on, and listed in the output's `resolved`.
"""

from abc import ABC, abstractmethod
from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows import branch_merging, verify_rounds
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import attempt_definition
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import Failed, Progress, Running

# How many times at most a Conflict is resolved, where `resolve` says no `rounds`.
DEFAULT_ROUNDS = 2


def rounds_of(definition: dict[str, Any]) -> int | None:
    """The most rounds the Step's `resolve` allows, None for a step without the block."""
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
            note_resolutions(step, done=attempt.verification is None)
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


def note_resolutions(step: Step, *, done: bool) -> None:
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


class RoundsKind(KindBase, ABC):
    """The hooks of a kind whose Step carries rounds, the parts that are the same for both."""

    carried_out_at_look = True
    works_with_agent = True

    @abstractmethod
    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool: ...

    @abstractmethod
    def attempt_ended(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        step: Step,
        attempt: Attempt,
        output: Any,
        found: Any,
    ) -> Progress: ...

    def waits_to_start(self, step: Step) -> bool:
        return branch_merging.round_waits_to_start(step)

    def verified(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt
    ) -> Progress:
        return verified(ctx, db, run, step, attempt)

    def verify_failure(self, ctx: AgentSteps, step: Step, message: str) -> tuple[str, str]:
        return verify_failure(message)

    def verify_round_launched(self, ctx: AgentSteps, step: Step) -> None:
        branch_merging.verify_round_launched(ctx, step)

    def keep_for_accept(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt, note: str
    ) -> None:
        branch_merging.keep_for_accept(ctx, db, run, step, attempt, note)

    def check_accept(
        self, ctx: AgentSteps, db: Session, task: Task, step: Step, last: Attempt | None
    ) -> None:
        if branch_merging.has_kept_resolution(last):
            branch_merging.check_accept_resolution(ctx, db, task, last)
