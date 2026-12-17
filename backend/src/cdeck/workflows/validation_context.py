"""What validating a Workflow file reads from outside the file."""

from dataclasses import dataclass

from cdeck.workflows.read_paths import ReadPathPolicy


@dataclass(frozen=True)
class ValidationContext:
    """The Project names, the Backend names and the read paths a Workflow file is checked against.

    Built afresh for each operation, never kept: a Project or Backend added since counts at once.
    """

    project_names: frozenset[str]
    backend_names: frozenset[str]
    read_paths: ReadPathPolicy
    # Every Track, in the order shown, that a hand-written `enum` of a `track.value` may name.
    track_names: tuple[str, ...] = ("trivial", "small", "large", "human")
