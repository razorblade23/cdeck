"""Which Steps of a Workflow's text read the output of which (ADR-0060), for the editor's cards.

Read from what a Step's own fields name: a `{{ step.field }}` in its text, a Condition's `value`,
a Join's `delegate` and a Combine's `join`. `fails_on` and `track` name fields of the Step's own
`output`, so they give no other Step. A name that is no Step of the file is left out; judging it
is `files`' work. Nothing here fails on a half-written file.
"""

from typing import Any

from cdeck.workflows.files import REFERENCE, TEXT_FIELDS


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
        if step.get("type") == "condition":
            cases = step.get("cases")
            for branch in cases.values() if isinstance(cases, dict) else ():
                _collect(branch, found)
            _collect(step.get("otherwise"), found)


def _ids(steps: list[dict]) -> set[str]:
    return {step["id"] for step in steps}


def _named(step: dict) -> set[str]:
    """The ids of the Steps the Step's fields name, whether or not there is such a Step."""
    named: set[str] = set()
    for name in TEXT_FIELDS:
        text = step.get(name)
        for match in REFERENCE.finditer(text) if isinstance(text, str) else ():
            named.add(match.group(1).strip().split(".", 1)[0])
    kind = step.get("type")
    if kind == "condition":
        named.add(_step_of(step.get("value")))
    elif kind == "delegate":
        named.update(_step_of(step.get(key)) for key in ("tasks", "approved_by"))
    elif kind == "join":
        named.add(_step_of(step.get("delegate")))
    elif kind == "combine":
        named.add(_step_of(step.get("join")))
    create = step.get("create")
    if isinstance(create, dict):
        named.add(_step_of(create.get("from")))
    return named


def _step_of(value: Any) -> str:
    return value.split(".", 1)[0] if isinstance(value, str) else ""
