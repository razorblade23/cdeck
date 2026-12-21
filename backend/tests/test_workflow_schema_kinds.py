"""Each Step kind of the published schema says what it is, when to use it, and shows one."""

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_workflow_error_location import validate

pytestmark = pytest.mark.usefixtures("web_project")

SIZE = {
    "id": "size",
    "type": "model",
    "prompt": "Size it.",
    "output": {
        "type": "object",
        "required": ["size"],
        "properties": {"size": {"type": "string", "enum": ["small", "large"]}},
    },
}
PLAN = {
    "id": "plan",
    "type": "agent",
    "changes_files": False,
    "output": {
        "type": "object",
        "required": ["tasks"],
        "properties": {
            "tasks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["title", "body"],
                    "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
                },
            }
        },
    },
}
APPROVE = {"id": "approve", "type": "gate", "message": "Go?", "answers": ["go", "stop"]}
CREATE = {"id": "create_tasks", "type": "task", "create": {"from": "plan.tasks"}}
FAN_OUT = {
    "id": "fan_out",
    "type": "delegate",
    "tasks": "create_tasks",
    "workflow": "implement",
    "approved_by": "approve",
}
WAIT = {"id": "wait", "type": "join", "delegate": "fan_out"}
IMPLEMENT = {"id": "implement", "type": "agent", "prompt": "Do it."}

# The steps a kind's example needs before it, which the example names.
BEFORE: dict[str, list[dict]] = {
    "condition": [SIZE],
    "delegate": [PLAN, APPROVE, CREATE],
    "join": [PLAN, APPROVE, CREATE, FAN_OUT],
    "combine": [PLAN, APPROVE, CREATE, FAN_OUT, WAIT],
    "merge": [IMPLEMENT],
}


def kind_definitions(client: TestClient) -> dict[str, dict]:
    schema = client.get("/api/workflow-schema").json()
    kinds = schema["$defs"]["step"]["properties"]["type"]["enum"]
    return {kind: schema["$defs"][kind] for kind in kinds}


def test_every_step_kind_has_a_description_a_use_when_line_and_an_example(
    client: TestClient,
) -> None:
    for kind, definition in kind_definitions(client).items():
        for key in ("description", "x-use-when"):
            assert isinstance(definition.get(key), str), f"{kind} lacks {key}"
            assert definition[key].strip(), f"{kind} has an empty {key}"
        examples = definition.get("examples")
        assert isinstance(examples, list) and examples, f"{kind} lacks an example"
        assert examples[0]["type"] == kind


def test_each_kinds_example_is_valid_in_a_minimal_file(client: TestClient, workflows: Path) -> None:
    for kind, definition in kind_definitions(client).items():
        steps = [*BEFORE.get(kind, []), definition["examples"][0]]
        version = 2 if kind == "repeat" else 1
        text = yaml.safe_dump({"version": version, "projects": ["web"], "steps": steps})
        result = validate(client, workflows, text)
        assert result["error"] is None, f"{kind}: {result['error']}\n{json.dumps(steps)}"


GROUPS = {
    "agent": "Work",
    "model": "Work",
    "condition": "Decide",
    "gate": "Decide",
    "task": "Record",
    "issue": "Record",
    "notify": "Record",
    "delegate": "Child Tasks",
    "join": "Child Tasks",
    "combine": "Child Tasks",
    "merge": "Ship",
    "repeat": "Decide",
}


def test_every_step_kind_is_served_with_exactly_one_group(client: TestClient) -> None:
    served = {kind: d.get("x-group") for kind, d in kind_definitions(client).items()}
    assert served == GROUPS


def test_the_schema_lists_the_groups_in_the_order_the_editor_shows_them(client: TestClient) -> None:
    served = client.get("/api/workflow-schema").json()["x-groups"]
    assert served == ["Work", "Decide", "Record", "Child Tasks", "Ship"]
