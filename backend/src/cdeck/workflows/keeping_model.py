"""`keep_model: true` on an Agent or Model step (ADR-0078): the step runs on its own `model:`,
whatever model was chosen at Dispatch.
"""

from collections.abc import Iterable, Mapping
from typing import Any


def keeps_model(definition: Mapping[str, Any]) -> bool:
    """Whether the Step's definition has it keep its own model."""
    return definition.get("keep_model") is True


def missing_model(definition: Mapping[str, Any]) -> str | None:
    """What is wrong with a Step that is marked and names no model to keep, or None."""
    if not keeps_model(definition) or "model" in definition:
        return None
    return (
        f"Step {definition['id']!r}: `keep_model` needs a `model:` to keep. Name one, or take "
        "`keep_model` out."
    )


def keeping(steps: Iterable[Mapping[str, Any]]) -> list[str]:
    """The ids of those of the Steps that keep their model, in their order."""
    return [step["id"] for step in steps if keeps_model(step)]
