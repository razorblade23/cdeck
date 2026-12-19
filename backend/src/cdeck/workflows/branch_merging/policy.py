"""What differs between the two merging steps (ADR-0055): the Combine step, which merges the
branches of the Completed Child Runs onto the Parent Task's branch (ADR-0029, ADR-0038), and the
step that merges a Child Run's blockers onto its own (ADR-0049).

A `Policy` holds what is merged, the Agent definition, the reason a Conflict that no Agent may
resolve fails the step with, the merge as Attempts record it, the heading and text of the Tasks the
Agent is told of, the note of a refusal it is told of, which of the Runs the step lists the Agent
is told of, what becomes of the Run once all is merged, and the failures, besides a Combine step's
own, that fail the step. `COMBINE` and `BLOCKERS` are the two; `policy_of` chooses by `Step.type`.

This module builds on `steps`, `blockers` and `gate`, which take it only to name its type.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from cdeck.board.models import Project, Task
from cdeck.workflows import stacking
from cdeck.workflows.branch_merging import blockers, resolving
from cdeck.workflows.branch_merging import gate as combine_gate
from cdeck.workflows.branch_merging import resolutions as combine_resolutions
from cdeck.workflows.branch_merging import steps as combine_steps
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import definition_of


@dataclass(frozen=True)
class Policy:
    """What differs between the merging steps."""

    # What is merged, as `merges`, `combined` and `left_out` of the step.
    plan: Callable[[AgentSteps, Session, Run, Step, Project], combine_steps.Plan]
    # Whether the step may have an Agent resolve a Conflict: a Combine step with no `resolve`
    # merges all at once instead.
    resolves: Callable[[Run, Step], bool]
    # The Agent step its Attempts stand for.
    agent: Callable[[Run, Step], dict[str, Any]]
    # The reason a Conflict that no Agent may resolve fails the step with.
    conflict_reason: str
    # The merge as Attempts record it, where an Agent may ask and a Gate follows, or neither.
    merge_of: Callable[[dict[str, Any], str], resolving.Merge]
    # The heading and text of the Tasks the Agent is told of.
    tasks: Callable[[Session, Run], tuple[str, str]]
    # The note of a refusal it is told of.
    refusal: Callable[[Session, Step], str | None]
    # Which of the Runs the step lists the Agent is told of: (listed, this).
    belongs: Callable[[Run, Run], bool]
    # What becomes of the Run once all is merged.
    finish: Callable[[AgentSteps, Session, Run, Step, Task], None]
    # The failures, besides `BadCombine`, that fail the step with their reason.
    failures: tuple[type[stacking.StackingFailed], ...]


def _combine_agent(run: Run, step: Step) -> dict[str, Any]:
    return resolving.agent_definition(definition_of(run, step.key), asking=True)


COMBINE = Policy(
    plan=combine_steps.plan_children,
    resolves=lambda run, step: "resolve" in definition_of(run, step.key),
    agent=_combine_agent,
    conflict_reason="combine_conflict",
    merge_of=combine_steps.merge_of,
    tasks=combine_steps.parent_task,
    refusal=combine_gate.note_of_refusal,
    belongs=combine_steps.is_child_of,
    finish=combine_gate.finish,
    failures=(),
)

BLOCKERS = Policy(
    plan=blockers.plan,
    resolves=lambda run, step: True,
    agent=lambda run, step: blockers.agent_definition(run),
    conflict_reason="blockers_conflict",
    merge_of=blockers.merge_of,
    tasks=blockers.tasks,
    refusal=blockers.no_refusal,
    belongs=blockers.any_blocker,
    finish=blockers.finish,
    failures=(stacking.StackingFailed,),
)

_BY_TYPE = {"combine": COMBINE, combine_resolutions.BLOCKERS_TYPE: BLOCKERS}


def policy_of(step: Step) -> Policy:
    """The Policy of a Combine step or of the step that merges a Child Run's blockers."""
    return _BY_TYPE[step.type]


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """The front's `carry_out`: carry the step on as its Policy says. Whether anything changed."""
    return combine_steps.carry_out(ctx, db, run, step, policy_of(step))
