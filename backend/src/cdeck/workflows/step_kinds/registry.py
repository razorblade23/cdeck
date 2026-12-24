"""The closed registry of Step kinds, keyed by `Step.type` (ADR-0056). A test checks it against
every kind in `schema.json` and the Blockers step.

The kinds are built on the first lookup, not when this module is imported: `occupancy`, which the
board imports, asks the registry, and the kinds import what imports the board. This module imports
nothing from `runs`.
"""

from functools import cache

from cdeck.workflows.step_kinds.kind import StepKind


@cache
def kinds() -> dict[str, StepKind]:
    # See the module docstring.
    from cdeck.workflows.branch_merging import BLOCKERS_KIND, COMBINE_KIND
    from cdeck.workflows.delegating import DELEGATE, JOIN
    from cdeck.workflows.merge_step import MERGE
    from cdeck.workflows.resolve_step import RESOLVE
    from cdeck.workflows.step_kinds.agent import AGENT
    from cdeck.workflows.step_kinds.condition import CONDITION
    from cdeck.workflows.step_kinds.gate import GATE
    from cdeck.workflows.step_kinds.issue import ISSUE
    from cdeck.workflows.step_kinds.model import MODEL
    from cdeck.workflows.step_kinds.notify import NOTIFY
    from cdeck.workflows.step_kinds.repeat import REPEAT
    from cdeck.workflows.step_kinds.task import TASK

    return {
        kind.type: kind
        for kind in (
            AGENT,
            MODEL,
            GATE,
            NOTIFY,
            CONDITION,
            ISSUE,
            TASK,
            DELEGATE,
            JOIN,
            MERGE,
            COMBINE_KIND,
            BLOCKERS_KIND,
            RESOLVE,
            REPEAT,
        )
    }


def kind_for(step_type: str) -> StepKind:
    """The kind of the Step type, which a Step that was written by cdeck has. Raises KeyError."""
    return kinds()[step_type]


def types_where(fact: str) -> tuple[str, ...]:
    """The types of the registered kinds whose attribute `fact` is true."""
    return tuple(kind.type for kind in kinds().values() if getattr(kind, fact))


def attempt_types() -> tuple[str, ...]:
    """The types of the kinds whose Steps are carried out by Attempts the core launches."""
    return types_where("runs_attempts")


def agent_types() -> tuple[str, ...]:
    """The types of the kinds whose Attempts an Agent with tools works on."""
    return types_where("works_with_agent")


def holds_at_gate_types() -> tuple[str, ...]:
    """The types of the kinds whose Step, while it waits, holds the Run At a Gate."""
    return types_where("waits_at_gate")


def carried_out_types() -> tuple[str, ...]:
    """The types of the registered kinds that cdeck carries out itself at the look."""
    return types_where("carried_out_at_look")


def task_merge_types() -> tuple[str, ...]:
    """The types of the registered kinds that merge the Task's branch (the Merge step)."""
    return types_where("merges_task")
