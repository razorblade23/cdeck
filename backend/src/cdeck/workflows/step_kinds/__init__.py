"""Step kinds behind one seam (ADR-0056): the `StepKind` Protocol, what its hooks answer with, and
the registry `Runs` looks a kind up in.
"""

from cdeck.workflows.step_kinds.kind import (
    KindBase,
    LookedAtKind,
    StepKind,
    joined,
    reopen_for_accept,
)
from cdeck.workflows.step_kinds.progress import (
    Asking,
    AtGate,
    AtJoin,
    CarryOutAtLook,
    Done,
    Failed,
    LaunchAttempt,
    Opened,
    Progress,
    Running,
    Skipped,
)
from cdeck.workflows.step_kinds.registry import (
    agent_types,
    attempt_types,
    carried_out_types,
    holds_at_gate_types,
    kind_for,
    kinds,
    task_merge_types,
)

__all__ = [
    "Asking",
    "AtGate",
    "AtJoin",
    "CarryOutAtLook",
    "Done",
    "Failed",
    "KindBase",
    "LaunchAttempt",
    "LookedAtKind",
    "Opened",
    "Progress",
    "Running",
    "Skipped",
    "StepKind",
    "agent_types",
    "attempt_types",
    "carried_out_types",
    "holds_at_gate_types",
    "kind_for",
    "joined",
    "kinds",
    "reopen_for_accept",
    "task_merge_types",
]
