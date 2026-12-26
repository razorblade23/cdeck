"""The keywords of a Step's `output` schema, read when a Workflow file is checked. Free of
`files`, which calls it.

A validator of JSON Schema ignores a key it doesn't know, but an Agent asked for that output
refuses the whole schema, so the file would pass and the Step fail when it runs.
"""

from functools import cache
from typing import Any

from jsonschema_specifications import REGISTRY

_DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/"
# Draft 2020-12 by its vocabularies, and draft 7 for the older keywords still accepted.
_METASCHEMAS = (
    "http://json-schema.org/draft-07/schema",
    f"{_DRAFT_2020_12}schema",
    *(
        f"{_DRAFT_2020_12}meta/{name}"
        for name in (
            "core",
            "applicator",
            "unevaluated",
            "validation",
            "meta-data",
            "format-annotation",
            "content",
        )
    ),
)
# What holds schemas, and how. Nothing else is looked into: the keys under `properties` are names,
# and what `enum`, `const`, `default` and `examples` hold are values.
_MAPS_OF_SCHEMAS = frozenset(
    ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies")
)
_SCHEMAS = frozenset(  # one, or a list of them
    (
        "allOf",
        "anyOf",
        "oneOf",
        "prefixItems",
        "items",
        "additionalItems",
        "additionalProperties",
        "unevaluatedItems",
        "unevaluatedProperties",
        "contains",
        "propertyNames",
        "not",
        "if",
        "then",
        "else",
        "contentSchema",
    )
)


@cache
def _keywords() -> frozenset[str]:
    known = {key for uri in _METASCHEMAS for key in REGISTRY[uri].contents["properties"]}
    # OpenAPI's, which common validators take: a file that has it may work, so it is let through.
    return frozenset(known | {"nullable"})


def unknown(schema: Any) -> tuple[tuple[Any, ...], Any] | None:
    """The first key at any depth of the schema that is no keyword of JSON Schema, in the order
    written: the place of the schema that has it, and its value. The key is the last part of the
    place. A part that is no schema, such as `true`, is left to the other checks.
    """
    # A stack, not recursion: a file may nest deeper than Python calls.
    waiting: list[tuple[tuple[Any, ...], Any]] = [((), schema)]
    seen: set[int] = set()  # an anchor may put one mapping in many places
    while waiting:
        path, node = waiting.pop()
        if not isinstance(node, dict) or id(node) in seen:
            continue
        seen.add(id(node))
        inside: list[tuple[tuple[Any, ...], Any]] = []
        for key, value in node.items():
            if key not in _keywords():
                return (*path, key), value
            if key in _MAPS_OF_SCHEMAS and isinstance(value, dict):
                inside += [((*path, key, name), held) for name, held in value.items()]
            elif key in _SCHEMAS and isinstance(value, list):
                inside += [((*path, key, index), held) for index, held in enumerate(value)]
            elif key in _SCHEMAS:
                inside.append(((*path, key), value))
        waiting += reversed(inside)
    return None
