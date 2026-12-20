"""What `cdeck workflow kinds` and `kind` read from the published Workflow schema: the Step kinds
with their group, description, use-it-when line, example and fields.
"""

from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError

_UNTYPED = {"id", "type"}  # every kind has these two; the schema only says `true` for them


def read_kinds(ctx: Context) -> list[dict[str, Any]]:
    """Every Step kind, grouped in the schema's order of groups, each kind in the schema's order."""
    schema = ctx.api.get("/workflow-schema")
    groups = schema.get("x-groups", [])
    found = [
        {
            "name": name,
            "group": definition["x-group"],
            "description": definition.get("description", ""),
            "use_when": definition.get("x-use-when", ""),
            "examples": definition.get("examples", []),
            "required": definition.get("required", []),
            "fields": _fields(definition),
        }
        for name, definition in schema["$defs"].items()
        if isinstance(definition, dict) and "x-group" in definition
    ]
    return sorted(
        found, key=lambda k: groups.index(k["group"]) if k["group"] in groups else len(groups)
    )


def find_kind(ctx: Context, name: str) -> dict[str, Any]:
    kinds = read_kinds(ctx)
    for kind in kinds:
        if kind["name"] == name:
            return kind
    raise CliError(f"No Step kind '{name}'. Use one of: {', '.join(k['name'] for k in kinds)}.")


def one_line(description: str) -> str:
    """The first sentence of a description, on one line."""
    flat = " ".join(description.split())
    end = flat.find(". ")
    return flat if end < 0 else flat[: end + 1]


def _fields(definition: dict[str, Any]) -> list[dict[str, Any]]:
    required = definition.get("required", [])
    return [
        {
            "name": name,
            "type": _type(spec),
            "required": name in required,
            "description": spec.get("description", ""),
        }
        for name, spec in definition.get("properties", {}).items()
        if name not in _UNTYPED and isinstance(spec, dict)
    ]


def _type(spec: dict[str, Any]) -> str:
    if "enum" in spec:
        return " | ".join(str(v) for v in spec["enum"])
    if isinstance(spec.get("type"), str):
        return spec["type"]
    if "$ref" in spec:
        return spec["$ref"].rsplit("/", 1)[-1]
    return ""
