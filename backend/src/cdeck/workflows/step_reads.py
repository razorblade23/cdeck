"""Which Steps of a Workflow's text read the output of which (ADR-0060), for the editor's cards.

Read from what a Step's own fields name: the fields the schema marks `x-names-step` (a Condition's
`value`, a Delegate's `tasks` and `approved_by`, a Join's `delegate`, a Combine's `join`, a Task's
`create.from`) and a `{{ step.field }}` in its text fields. `fails_on` and `assess` name fields of
the Step's own output, so they add no edge. A name that is no Step of the file is left out; judging
it is `files`' work. Nothing here fails on a half-written file.
"""

from functools import cache
from typing import Any

from cdeck.workflows import files
from cdeck.workflows.files import REFERENCE, TEXT_FIELDS
from cdeck.workflows.step_children import child_lists


@cache
def naming_fields() -> dict[str, list[tuple[str, ...]]]:
    """For each kind of Step, the paths of its fields that name a Step (`x-names-step`), as the
    schema marks them: `("value",)`, or `("create", "from")` for one nested in another field.
    `*` stands for each item of a list, as in `("until", "*", "value")`.
    """
    found: dict[str, list[tuple[str, ...]]] = {}
    for kind, definition in files.schema()["$defs"].items():
        paths = _marked(definition, ())
        if paths:
            found[kind] = paths
    return found


def _marked(node: Any, path: tuple[str, ...]) -> list[tuple[str, ...]]:
    if not isinstance(node, dict):
        return []
    shared = str(node.get("$ref", "")).removeprefix("#/$defs/")
    if shared in files.schema()["$defs"]:  # a block several kinds share, such as `when`
        node = {**files.schema()["$defs"][shared], **node}
    found = [path] if node.get("x-names-step") else []
    for name, child in (node.get("properties") or {}).items():
        found += _marked(child, (*path, name))
    return found + _marked(node.get("items"), (*path, "*"))


def reads(document: Any) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """For each Step with an id, the ids of the Steps it reads, and the ids of those that read it.

    Both are in the order the Steps stand in the file, each id once, a Step never reading itself.
    """
    steps: list[dict] = []
    _collect(document.get("steps") if isinstance(document, dict) else None, steps)
    ids = [step["id"] for step in steps]
    reading = {
        step["id"]: [other for other in ids if other in _named(step) and other != step["id"]]
        for step in steps
    }
    used_by: dict[str, list[str]] = {step_id: [] for step_id in ids}
    for step_id, read in reading.items():
        for other in read:
            used_by[other].append(step_id)
    return reading, used_by


def _collect(steps: Any, found: list[dict]) -> None:
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, dict):
            continue
        if isinstance(step.get("id"), str) and step["id"] and step["id"] not in _ids(found):
            found.append(step)
        for _, branch in child_lists(step):
            _collect(branch, found)


def _ids(steps: list[dict]) -> set[str]:
    return {step["id"] for step in steps}


def _named(step: dict) -> set[str]:
    """The ids of the Steps the Step's fields name, whether or not there is such a Step."""
    named: set[str] = set()
    for name in TEXT_FIELDS:
        text = step.get(name)
        for match in REFERENCE.finditer(text) if isinstance(text, str) else ():
            named.add(match.group(1).strip().split(".", 1)[0])
    for path in naming_fields().get(str(step.get("type")), ()):
        named.update(_step_of(value) for value in _values(step, path))
    return named


def _values(held: Any, path: tuple[str, ...]) -> list[Any]:
    """What stands at `path`, each item of a list where it says `*`."""
    if not path:
        return [held]
    key, rest = path[0], path[1:]
    if key == "*":
        return [v for item in held for v in _values(item, rest)] if isinstance(held, list) else []
    return _values(held[key], rest) if isinstance(held, dict) and key in held else []


def _step_of(value: Any) -> str:
    return value.split(".", 1)[0] if isinstance(value, str) else ""
