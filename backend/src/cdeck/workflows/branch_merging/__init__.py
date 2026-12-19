"""The merging steps' one front (ADR-0055): the Combine step (ADR-0029, ADR-0038) and a Child Run's
step that merges its blockers (ADR-0049).

Outside code imports from this package and nothing under it; `tests/test_branch_merging_imports.py`
checks it, with an allow-list of the parts still imported from outside. This front re-exports the
records the steps keep (`Step.combining`, `Attempt.merging`), and the later slices of the move add
the verbs `runs.py` calls at each point of a Run's life.

It imports only `record`, which builds on the models alone, so that `run_context` and `run_lookup`,
which the other parts build on, can import it. The verbs that need the other parts import them where
they are called.
"""

from typing import TYPE_CHECKING

from cdeck.workflows.branch_merging.record import (
    CombineMerge,
    Combining,
    combining_of,
    fix_merging,
    merge_of,
    set_combining,
    set_merge,
    stored_merging,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from cdeck.workflows.models import Run, Step
    from cdeck.workflows.run_context import AgentSteps


def carry_out(ctx: "AgentSteps", db: "Session", run: "Run", step: "Step") -> bool:
    """Carry a Combine step, or the step that merges a Child Run's blockers, on from wherever it has
    got to, as its Policy says: wait for what holds it up, merge, start an Attempt where a Conflict
    needs one, and carry the Run on or fail the step. Whether anything changed.
    """
    # Here: the parts build on `run_context`, which imports this package.
    from cdeck.workflows.branch_merging import policy

    return policy.carry_out(ctx, db, run, step)


__all__ = [
    "CombineMerge",
    "Combining",
    "carry_out",
    "combining_of",
    "fix_merging",
    "merge_of",
    "set_combining",
    "set_merge",
    "stored_merging",
]
