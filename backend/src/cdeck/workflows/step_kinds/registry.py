"""The closed registry of Step kinds, keyed by `Step.type` (ADR-0056). A test checks it against
every kind in `schema.json` and the Blockers step.

The kinds are built on the first lookup, not when this module is imported: `occupancy`, which the
board imports, asks the registry, and the kinds import what imports the board. This module imports
nothing from `runs`.
"""

from functools import cache

from cdeck.workflows.step_kinds.kind import StepKind

# Kinds `runs.py` still carries out itself, by branching on `Step.type`. Each slice of T-764 that
# ports one takes it off this set; it is empty when the last is ported.
UNPORTED = frozenset(
    {
        "agent",
        "condition",
        "gate",
        "model",
        "notify",
    }
)


@cache
def kinds() -> dict[str, StepKind]:
    # See the module docstring.
    from cdeck.workflows.branch_merging import BLOCKERS_KIND, COMBINE_KIND
    from cdeck.workflows.delegating import DELEGATE, JOIN
    from cdeck.workflows.merge_kind import MERGE
    from cdeck.workflows.step_kinds.issue import ISSUE
    from cdeck.workflows.step_kinds.task import TASK

    return {
        kind.type: kind
        for kind in (ISSUE, TASK, DELEGATE, JOIN, MERGE, COMBINE_KIND, BLOCKERS_KIND)
    }


def kind_of(step_type: str) -> StepKind | None:
    """The kind of the Step type, or None for one `runs.py` still carries out itself."""
    return kinds().get(step_type)


def carried_out_types() -> tuple[str, ...]:
    """The types of the registered kinds that cdeck carries out itself at the look."""
    return tuple(kind.type for kind in kinds().values() if kind.carried_out_at_look)


def merging_types() -> tuple[str, ...]:
    """The types of the registered kinds that merge the Task's branch."""
    return tuple(kind.type for kind in kinds().values() if kind.merges_branch)
