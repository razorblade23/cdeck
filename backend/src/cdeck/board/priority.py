"""Priority (ADR-0087): which Queued Run gets a free place first."""

from enum import StrEnum


class Priority(StrEnum):
    """The levels, highest first."""

    URGENT = "urgent"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


DEFAULT = Priority.NORMAL
