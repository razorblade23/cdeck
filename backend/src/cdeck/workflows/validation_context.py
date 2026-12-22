"""What validating a Workflow file reads from outside the file."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from cdeck.workflows.read_paths import ReadPathPolicy


@dataclass(frozen=True)
class ValidationContext:
    """The Project names, the Backend names and the read paths a Workflow file is checked against.

    Built afresh for each operation, never kept: a Project or Backend added since counts at once.
    """

    project_names: frozenset[str]
    backend_names: frozenset[str]
    read_paths: ReadPathPolicy
    # By Project name, every Kind that a hand-written `enum` of an `assess.kind` may name, and
    # every Area that one of an `assess.areas` may.
    kind_names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    area_names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
