"""Step kinds behind one seam (ADR-0056): the `StepKind` Protocol, what its hooks answer with, and
the registry `Runs` looks a kind up in.
"""

from cdeck.workflows.step_kinds.kind import KindBase, LookedAtKind, StepKind
from cdeck.workflows.step_kinds.progress import (
    Asking,
    AtGate,
    AtJoin,
    CarryOutAtLook,
    Done,
    Failed,
    LaunchAttempt,
    Progress,
    Running,
    Skipped,
)
from cdeck.workflows.step_kinds.registry import (
    UNPORTED,
    agent_types,
    attempt_types,
    carried_out_types,
    holds_at_gate_types,
    kind_for,
    kind_of,
    kinds,
    merging_types,
)

__all__ = [
    "UNPORTED",
    "Asking",
    "AtGate",
    "AtJoin",
    "CarryOutAtLook",
    "Done",
    "Failed",
    "KindBase",
    "LaunchAttempt",
    "LookedAtKind",
    "Progress",
    "Running",
    "Skipped",
    "StepKind",
    "agent_types",
    "attempt_types",
    "carried_out_types",
    "holds_at_gate_types",
    "kind_for",
    "kind_of",
    "kinds",
    "merging_types",
]
