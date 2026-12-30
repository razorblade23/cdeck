"""Every field of a Step kind, and of the definitions Steps share, has a description: the public
docs build their field tables from them (website/src/schema.ts).
"""

from typing import Any

from fastapi.testclient import TestClient

SHARED = ("step", "guard", "when", "verify", "resolve", "grant")


def resolve(defs: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """`spec` with its `$ref`, if any, followed; its own keys win."""
    if "$ref" not in spec:
        return spec
    target: Any = {"$defs": defs}
    for part in spec["$ref"].removeprefix("#/").split("/"):
        target = target[part]
    return {**resolve(defs, target), **{k: v for k, v in spec.items() if k != "$ref"}}


def undescribed(defs: dict[str, Any], spec: dict[str, Any], path: str) -> list[str]:
    """The fields of `spec` without a description, those of the mappings and lists in it too.
    A `true` field is described by the shared `step` definition.
    """
    missing = []
    for name, field in spec.get("properties", {}).items():
        if field is True or field is False:
            continue
        found = resolve(defs, field)
        if not found.get("description", "").strip():
            missing.append(f"{path}.{name}")
        # A `$ref` to a whole definition is checked under that definition's own name.
        if field.get("$ref", "").removeprefix("#/$defs/") in SHARED:
            continue
        # `output` holds a JSON Schema of your own.
        if name != "output":
            missing += undescribed(defs, found, f"{path}.{name}")
            missing += undescribed(defs, found.get("items", {}), f"{path}.{name}[]")
    return missing


def test_every_field_of_a_step_has_a_description(client: TestClient) -> None:
    defs = client.get("/api/workflow-schema").json()["$defs"]
    kinds = defs["step"]["properties"]["type"]["enum"]
    missing = [field for name in (*kinds, *SHARED) for field in undescribed(defs, defs[name], name)]
    assert missing == []
