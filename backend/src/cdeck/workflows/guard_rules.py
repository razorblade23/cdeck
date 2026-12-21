"""The file rules of a Guard (ADR-0063), read when a version 2 Workflow file is checked. Free of
`files`, which calls it; the part that stops a Run is in `guards`.
"""

from collections.abc import Callable
from typing import Any

# What a file problem is: the text, and its place in the document.
Problem = tuple[str, tuple[Any, ...]]


def fields_of(step: dict, known: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The fields of the Step a Guard may name, each as its schema, from `known` (the fields of
    the Steps before it and its own); a Condition's `value` is the field it reads.
    """
    if step["type"] != "condition":
        return known.get(step["id"], {})
    step_id, name = step["value"].split(".", 1)
    schema = known.get(step_id, {}).get(name)
    return {} if schema is None else {"value": schema}


def problem(
    step: dict, path: tuple[Any, ...], fields: dict[str, Any], enum_text: Callable[[Any], str]
) -> Problem | None:
    """What is wrong with the Guard of a Step: its field must be one the Step gives with an
    `enum`, and each of its values one of it.
    """
    for name, values in step["guard"]["when"].items():
        at = (*path, "guard", "when", name)
        enum = fields.get(name, {}).get("enum")
        if not isinstance(enum, list):
            return (
                f"Step {step['id']!r}: `guard.when` names {name!r}, which must be an `enum` "
                f"field of the step's output ({_what_it_gives(step)}).",
                at,
            )
        allowed = [enum_text(v) for v in enum]
        if strays := [v for v in values if enum_text(v) not in allowed]:
            return (
                f"Step {step['id']!r}: `guard.when` gives {name!r} the value "
                f"{enum_text(strays[0])!r}, which is not a value of its `enum`.",
                at,
            )
    return None


def _what_it_gives(step: dict) -> str:
    if step["type"] == "gate":
        return "a Gate's is `answer`"
    if step["type"] == "repeat":
        return "a Repeat's is `met`, with `true` or `false`"
    if step["type"] == "condition":
        return "a Condition's is `value`, and what it reads must be an `enum`"
    return "one of `output.properties`"


def reference_problem(
    step: dict,
    path: tuple[Any, ...],
    references: list[str],
    check: Callable[[str], str | None],
) -> Problem | None:
    """What is wrong with how the Guard's message names values: `references` are those it names,
    and `check` gives the problem of one, or None.
    """
    for reference in references:
        if (found := check(reference)) is not None:
            return found, (*path, "guard", "otherwise")
    return None
