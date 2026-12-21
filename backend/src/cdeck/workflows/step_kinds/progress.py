"""What a Step kind answers a hook with: how far its Step has come (ADR-0056). The core applies it
with `ctx.settle`; a kind never sets the state of its Step or its Run itself. There is no generic
"handled" value: a kind that needs another says so with a value of its own.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Done:
    """The Step succeeded, with this output if it has one, and the Run goes on."""

    output: dict[str, Any] | None = None


@dataclass(frozen=True)
class Failed:
    """The Step failed, and so did the Run."""

    reason: str
    message: str | None = None


@dataclass(frozen=True)
class AtGate:
    """The Run waits At a Gate for the user's Answer."""


@dataclass(frozen=True)
class Asking:
    """The Run is Asking: the Attempt that just ended has these questions for the user."""

    questions: str


@dataclass(frozen=True)
class AtJoin:
    """The Run waits for its Child Runs, and is carried on when it is next looked at."""


@dataclass(frozen=True)
class CarryOutAtLook:
    """The Step stays running, to be carried out when the Run is next looked at, with no
    transaction open. `limits` are those of each Attempt it then starts, if it starts any.
    """

    limits: dict[str, Any] | None = None


@dataclass(frozen=True)
class LaunchAttempt:
    """Begin Attempt `number` of the Step now, under `limits`."""

    number: int
    limits: dict[str, Any]


@dataclass(frozen=True)
class Running:
    """The Step goes on running as it is: nothing is written."""


@dataclass(frozen=True)
class Skipped:
    """The Step is skipped, for this reason as the user is shown it, and the Run goes on."""

    reason: str


@dataclass(frozen=True)
class Opened:
    """The Step stays running with Steps of its own (a Repeat step), whose first the Run goes on
    to begin. `output` is what the Step then has.
    """

    output: dict[str, Any]


Progress = (
    Done
    | Failed
    | AtGate
    | Asking
    | AtJoin
    | CarryOutAtLook
    | LaunchAttempt
    | Running
    | Skipped
    | Opened
)
