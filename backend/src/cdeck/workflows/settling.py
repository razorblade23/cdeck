"""A fixer that settles the tidy-ups of an earlier step's list of findings (ADR-0075).
`settles: {findings: <step>, from: <field>}` on an Agent step names that step and an array field of
its own `output`, in which it says of each tidy-up whether it fixed or disputes it. Here are the
array's shape, which cdeck fills in, the file rules, and `settled`, which `findings.of_run` lays on
a list. Nobody reviews such a fix, so the fixer's word stands, for tidy-ups and nothing else.
"""

from collections.abc import Iterable
from typing import Any

# The fields of one answer, each required and no other allowed, which Codex insists on.
PROPERTIES: dict[str, dict[str, Any]] = {
    "number": {"type": "integer", "minimum": 1, "description": "The tidy-up's number in the list."},
    "result": {"type": "string", "enum": ["fixed", "disputed"]},
    "reason": {"type": "string", "description": "Why it is disputed, or empty."},
}

_STATES = {"fixed": "fixed", "disputed": "rejected"}


def settlers_in(workflow: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """For each step of a Workflow that has `settles`, by step id: the step whose list it settles,
    and the field of its own output that holds its answers.
    """
    from cdeck.workflows import files  # here: it imports this module

    return {
        step["id"]: (step["settles"]["findings"], step["settles"]["from"])
        for step in files.walk(workflow.get("steps", []))
        if "settles" in step
    }


def file_problem(steps: Iterable[tuple[tuple[Any, ...], dict]]) -> tuple[str, tuple] | None:
    """What is wrong with a `settles` of the file, with its place, or None. `steps` are all Steps
    of the file with their places, in the order of the file.
    """
    listed: set[str] = set()
    for path, step in steps:
        if "settles" in step and (found := _problem(step, listed)) is not None:
            return found[0], (*path, *found[1])
        if "findings" in step:
            listed.add(step["id"])
    return None


def _problem(step: dict, listed: set[str]) -> tuple[str, tuple] | None:
    target, name = step["settles"]["findings"], step["settles"]["from"]
    start = f"Step {step['id']!r}: `settles.findings` names {target!r}"
    if target not in listed:
        return f"{start}, which is no earlier step with `findings`.", ("settles", "findings")
    field = step.get("output", {}).get("properties", {}).get(name)
    start = f"Step {step['id']!r}: `settles.from` names {name!r}"
    if not isinstance(field, dict) or field.get("type") != "array":
        return f"{start}, which must be an array field (`type: array`) of its `output`.", (
            "settles",
            "from",
        )
    if name == step.get("findings"):
        return f"{start}, but `findings` names that field too.", ("settles", "from")
    if "items" in field:
        return f"{start}, whose `items` cdeck fills in: take `items` out.", (
            "output",
            "properties",
            name,
            "items",
        )
    return None


def filled(schema: dict[str, Any] | None, settles: dict[str, str] | None) -> dict[str, Any] | None:
    """The step's `output` schema as an Attempt is given it: the field `settles.from` names holds
    the answers, and is required.
    """
    if schema is None or settles is None:
        return schema
    field = settles["from"]
    items = {
        "type": "object",
        "additionalProperties": False,
        "required": list(PROPERTIES),
        "properties": PROPERTIES,
    }
    properties = dict(schema["properties"])
    properties[field] = {**properties[field], "items": items}
    required = schema.get("required", [])
    if field not in required:
        required = [*required, field]
    return {**schema, "required": required, "properties": properties}


def settled(findings: list[dict], answers: list[dict]) -> list[dict]:
    """The list with the fixer's answers laid on: each open tidy-up it names is fixed, or rejected
    where it disputes it, with its reason. All else stays.
    """
    by_number: dict[int, dict] = {}
    for answer in answers:
        by_number.setdefault(int(answer["number"]), answer)
    result = []
    for finding in findings:
        answer = by_number.get(int(finding["number"]))
        if answer is not None and finding["grade"] == "tidy_up" and finding["state"] == "open":
            finding = {**finding, "state": _STATES[answer["result"]]}
            if answer["result"] == "disputed" and answer["reason"].strip():
                finding["reason"] = answer["reason"]
        result.append(finding)
    return result
