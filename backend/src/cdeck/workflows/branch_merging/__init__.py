"""The merging steps' one front (ADR-0055): the Combine step (ADR-0029, ADR-0038) and a Child Run's
step that merges its blockers (ADR-0049).

Outside code imports from this package and nothing under it; `tests/test_branch_merging_imports.py`
checks it, with an allow-list of the parts still imported from outside. This front re-exports the
records the steps keep (`Step.combining`, `Attempt.merging`), and the later slices of the move add
the verbs `runs.py` calls at each point of a Run's life.

It imports only `record`, which builds on the models alone, so that `run_context` and `run_lookup`,
which the other parts build on, can import it.
"""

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

__all__ = [
    "CombineMerge",
    "Combining",
    "combining_of",
    "fix_merging",
    "merge_of",
    "set_combining",
    "set_merge",
    "stored_merging",
]
