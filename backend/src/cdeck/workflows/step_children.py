"""The lists of Steps a Step holds: a Condition's cases and its `otherwise`, a Repeat's `steps`.

Every walk of a Workflow's Steps takes the lists from here, so that none misses a kind of Step
that holds others. It reads a document that may not be well formed: a branch is given as it is
found, whatever it is, and a Condition without `cases` has only its `otherwise`.
"""

from collections.abc import Iterator, Mapping
from typing import Any


def child_lists(step: Mapping[str, Any]) -> Iterator[tuple[tuple[Any, ...], Any]]:
    """Each list of Steps the Step holds, as its place within the Step (`("cases", case)`,
    `("otherwise",)` or `("steps",)`, in file order) and the list.
    """
    kind = step.get("type")
    if kind == "condition":
        cases = step.get("cases")
        for case, branch in cases.items() if isinstance(cases, Mapping) else ():
            yield ("cases", case), branch
        yield ("otherwise",), step.get("otherwise")
    elif kind == "repeat":
        yield ("steps",), step.get("steps")
