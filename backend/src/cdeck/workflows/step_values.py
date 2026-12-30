"""A value of a Step, `<step>.<field>`, matched against the values a file lists (ADR-0080): what
`when` on a Step asks, and what else reads `{value, in}` the same way.

The value is that of the latest output of the named Step, in any Pass. Values are matched as text,
as a Condition matches its cases.
"""

from collections.abc import Sequence
from typing import Any

from cdeck.workflows import rendering
from cdeck.workflows.models import Step, live


def latest_value(reference: str, steps: Sequence[Step]) -> Any:
    """The field in the latest output of the Step `reference` names, among `steps` in the order
    they were recorded; None where the Step has no output yet, or its latest one lacks the field.
    A record without output, such as a Skipped one of a later Pass, leaves the one before.
    """
    key, field = reference.split(".", 1)
    for step in reversed(live(steps)):
        if step.key == key and isinstance(step.output, dict):
            return step.output.get(field)
    return None


def has_output(reference: str, steps: Sequence[Step]) -> bool:
    """Whether the Step `reference` names has given any output, in any Pass."""
    key = reference.split(".", 1)[0]
    return any(step.key == key and isinstance(step.output, dict) for step in live(steps))


def matches(condition: dict[str, Any], steps: Sequence[Step]) -> bool | None:
    """Whether the value `condition["value"]` names is one of `condition["in"]`; None where there
    is no value, which each caller decides what to make of.
    """
    value = latest_value(condition["value"], steps)
    if value is None:
        return None
    return rendering.as_text(value) in {rendering.as_text(v) for v in condition["in"]}


def skip_reason(definition: dict[str, Any], steps: Sequence[Step]) -> str | None:
    """Why the Step of this definition is not to run, as the user is shown it; None where it has
    no `when`, or its `when` is met.
    """
    when = definition.get("when")
    if when is None:
        return None
    found = matches(when, steps)
    if found:
        return None
    reference = when["value"]
    if found is None:
        return f"Its `when` wasn't met: {reference} has no value."
    value = rendering.as_text(latest_value(reference, steps))
    return f"Its `when` wasn't met: {reference} is {value}."
