"""An array field of a step's `output` whose `items` cdeck fills in: the list `findings` names, and
the answers `settles.from` names.
"""

from typing import Any


def problem(step: dict[str, Any], name: str, start: str) -> tuple[str, tuple[str, ...]] | None:
    """What is wrong with `name` as such a field of the step, with its place in the Step, or None.
    `start` begins the message: the step, the key and the name it gives.
    """
    field = step.get("output", {}).get("properties", {}).get(name)
    if not isinstance(field, dict) or field.get("type") != "array":
        return f"{start}, which must be an array field (`type: array`) of its `output`.", ()
    if "items" in field:
        return f"{start}, whose `items` cdeck fills in: take `items` out.", (
            "output",
            "properties",
            name,
            "items",
        )
    return None


def filled(schema: dict[str, Any], field: str, properties: dict[str, Any]) -> dict[str, Any]:
    """The step's `output` schema as an Attempt is given it: `field` holds objects of these
    `properties`, each required and no other allowed, which Codex insists on, and is required.
    """
    items = {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }
    fields = dict(schema["properties"])
    fields[field] = {**fields[field], "items": items}
    required = schema.get("required", [])
    if field not in required:
        required = [*required, field]
    return {**schema, "required": required, "properties": fields}
