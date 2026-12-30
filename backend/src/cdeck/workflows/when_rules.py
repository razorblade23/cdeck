"""What version 2 of the Workflow file format says of a Step's `when` (ADR-0080), beyond the
schema: its value is an `enum` field of an earlier Step, or a Repeat's own `pass` or `met`, and
each of its `in` is a value that field can have.
"""

from typing import Any

from cdeck.workflows import files, repeat_rules
from cdeck.workflows.step_children import child_lists

_Place = tuple[Any, ...]
# Of each Step that may be named: its fields, each as its schema.
_Fields = dict[str, dict[str, Any]]


def problem(document: dict) -> tuple[str, _Place] | None:
    """The first thing wrong with a `when` of the file, with its place in the document."""
    return _walk(document["steps"], ("steps",), {})


def _walk(steps: list[dict], at: _Place, earlier: _Fields) -> tuple[str, _Place] | None:
    """Check the Steps in the order of the file, `earlier` being what the Steps before this list
    give. What a Condition's branch gives is not named outside it, as with a reference.
    """
    earlier = dict(earlier)
    for index, step in enumerate(steps):
        path = (*at, index)
        if "when" in step and (found := _problem(step, path, earlier)) is not None:
            return found
        if step["type"] == "repeat":
            own = {step["id"]: _repeat_fields(step)}
            if found := _walk(step["steps"], (*path, "steps"), {**earlier, **own}):
                return found
            earlier.update(own)
            for inner in step["steps"]:
                _add(earlier, inner)
            continue
        for inside, branch in child_lists(step):
            if found := _walk(branch, (*path, *inside), earlier):
                return found
        _add(earlier, step)
    return None


def _add(earlier: _Fields, step: dict) -> None:
    if step["type"] == "join":
        earlier[step["id"]] = {"outcome": {"enum": list(files.JOIN_OUTCOMES)}}
    elif (fields := repeat_rules.given(step)) is not None:
        earlier[step["id"]] = fields


def _repeat_fields(step: dict) -> dict[str, Any]:
    passes = list(range(1, step["max"] + 1))
    return {**repeat_rules.OWN_FIELDS, "pass": {"enum": passes}}


def _problem(step: dict, path: _Place, earlier: _Fields) -> tuple[str, _Place] | None:
    when, at = step["when"], (*path, "when")
    reference = when["value"]
    step_id, field = reference.split(".", 1)
    schema = earlier.get(step_id, {}).get(field)
    what = f"Step {step['id']!r}: `when.value` is {reference!r}"
    wanted = "an `enum` field of an earlier Step's output, or a Repeat's `pass` or `met`"
    if schema is None:
        return f"{what}, which no earlier Step gives. It must be {wanted}.", (*at, "value")
    if not isinstance(schema.get("enum"), list):
        return f"{what}, which has no `enum`. It must be {wanted}.", (*at, "value")
    values = {files._enum_text(v) for v in schema["enum"]}
    for index, value in enumerate(when["in"]):
        if files._enum_text(value) not in values:
            return (
                f"Step {step['id']!r}: `when.in` gives {files._enum_text(value)!r}, which is not "
                f"a value {reference!r} can have.",
                (*at, "in", index),
            )
    return None
