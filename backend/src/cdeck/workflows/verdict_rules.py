"""What a Workflow file may say in the `reviewed` and `tested` of a Merge step (ADR-0073), beyond
the schema: each value is an `enum` field of a step that may run before it, an Agent or Model step
for `reviewed` and an Agent step, which is what can run tests, for `tested`; and each word, the
ones a bare name stands for too, is a value that field can have.
"""

from typing import Any

from cdeck.workflows import files, merge_verdict
from cdeck.workflows.step_children import child_lists

_Place = tuple[Any, ...]

_KINDS = {"reviewed": ("agent", "model"), "tested": ("agent",)}


def problem(steps: list[dict], merge: dict, path: _Place) -> tuple[str, _Place] | None:
    """The first thing wrong with `reviewed` or `tested` of the Merge step `merge`, which stands
    at `path`, with its place in the document.
    """
    before = {s["id"]: s for s in _before(steps, merge["id"]) or []}
    for key in _KINDS:
        written = merge.get(key)
        for index, condition in enumerate(merge_verdict.conditions(merge, key)):
            at = (*path, key, index) if isinstance(written, list) else (*path, key)
            if (found := _problem(merge["id"], key, condition, before)) is not None:
                return found, at
    return None


def _problem(merge_id: str, key: str, condition: dict, before: dict[str, dict]) -> str | None:
    reference = condition["value"]
    step_id, field = reference.split(".", 1)
    what = f"Step {merge_id!r}: `{key}` names {reference!r}"
    step = before.get(step_id)
    if step is None or step["type"] not in _KINDS[key]:
        kinds = " or ".join(kind.capitalize() for kind in _KINDS[key])
        return f"{what}, but {step_id!r} is no {kinds} step that comes before it."
    schema = step.get("output", {}).get("properties", {}).get(field)
    if not isinstance(schema, dict) or not isinstance(schema.get("enum"), list):
        return f"{what}, which is no `enum` field of the `output` of {step_id!r}."
    values = {files._enum_text(v) for v in schema["enum"]}
    for word in condition["in"]:
        if (text := files._enum_text(word)) not in values:
            return f"{what} with the word {text!r}, which is not a value {reference!r} can have."
    return None


def _before(steps: list[dict], target: str) -> list[dict] | None:
    """Every Step that may run before the `target` Step, or None if it is not among `steps`."""
    found: list[dict] = []
    for step in steps:
        if step["id"] == target:
            return found
        for _, branch in child_lists(step):
            if (inside := _before(branch, target)) is not None:
                return [*found, step, *inside]
        found.extend(files.walk([step]))
    return None
