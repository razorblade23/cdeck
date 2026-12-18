"""How a Run is named: `17` or `R-17`, or a Task (`T-42`, `#42`) for the latest Run of it."""

import re
from dataclasses import dataclass

from cdeck.cli.errors import CliError
from cdeck.cli.references import TaskRef, parse_reference

_RUN = re.compile(r"(?:[Rr]-)?([0-9]+)")


@dataclass(frozen=True)
class RunRef:
    """Either the number of a Run, or the Task whose latest Run is meant."""

    number: int | None = None
    task: TaskRef | None = None


def run_name(run_id: int) -> str:
    return f"R-{run_id}"


def parse_run_reference(text: str) -> RunRef:
    if match := _RUN.fullmatch(text):
        return RunRef(number=int(match[1]))
    try:
        return RunRef(task=parse_reference(text))
    except CliError:
        raise CliError(
            f"{text!r} does not name a Run. Write R-17 or 17 for a Run, or T-42 (or '#42' for "
            "a Linked Task) for the latest Run of a Task."
        ) from None
