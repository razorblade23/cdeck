"""A key in a Step's `output` schema that is no JSON Schema keyword is told when the file is
checked (T-1083): an Agent refuses such a schema when the Step runs."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_workflow_error_location import validate

pytestmark = pytest.mark.usefixtures("web_project")

COMMA = "An unquoted comma in a one-line mapping can cause this: put the text in quotes."


def file_of(output: str, step: str = "  - id: a\n    type: agent\n    prompt: Do it.\n") -> str:
    return f"version: 2\nprojects: [web]\nsteps:\n{step}    output: {output}\n"


def check(client: TestClient, workflows: Path, output: str) -> dict:
    return validate(client, workflows, file_of(output))


def test_an_unquoted_comma_is_told_at_the_key_it_makes(client: TestClient, workflows: Path) -> None:
    found = check(
        client,
        workflows,
        "{type: object, properties: {summary: {type: string, description: Short, clear}}}",
    )

    assert found["error"] == (
        "Step 'a': `output.properties.summary` has `clear`, which is not a JSON Schema keyword. "
        + COMMA
    )
    assert found["location"] == {
        "step": [0],
        "field": ["output", "properties", "summary", "clear"],
    }


def test_the_text_in_quotes_is_valid(client: TestClient, workflows: Path) -> None:
    output = '{type: object, properties: {s: {type: string, description: "Short, clear"}}}'

    assert check(client, workflows, output)["error"] is None


@pytest.mark.parametrize(
    ("inside", "field"),
    [
        ("oops: 1", "output"),
        ("properties: {a: {type: array, items: {oops: 1}}}", "output.properties.a.items"),
        ("properties: {a: {items: [true, {oops: 1}]}}", "output.properties.a.items[1]"),
        ("patternProperties: {x: {oops: 1}}", "output.patternProperties.x"),
        ("$defs: {x: {oops: 1}}", "output.$defs.x"),
        ("definitions: {x: {oops: 1}}", "output.definitions.x"),
        ("dependentSchemas: {x: {oops: 1}}", "output.dependentSchemas.x"),
        ("dependencies: {x: {oops: 1}}", "output.dependencies.x"),
        ("allOf: [{}, {oops: 1}]", "output.allOf[1]"),
        ("anyOf: [{oops: 1}]", "output.anyOf[0]"),
        ("oneOf: [{oops: 1}]", "output.oneOf[0]"),
        ("prefixItems: [{oops: 1}]", "output.prefixItems[0]"),
        ("not: {oops: 1}", "output.not"),
        ("if: {}, then: {}, else: {oops: 1}", "output.else"),
        ("additionalProperties: {oops: 1}", "output.additionalProperties"),
        ("additionalItems: {oops: 1}", "output.additionalItems"),
        ("contains: {oops: 1}", "output.contains"),
        ("propertyNames: {oops: 1}", "output.propertyNames"),
        ("unevaluatedItems: {oops: 1}", "output.unevaluatedItems"),
        ("unevaluatedProperties: {oops: 1}", "output.unevaluatedProperties"),
    ],
)
def test_an_unknown_keyword_is_found_at_any_depth(
    client: TestClient, workflows: Path, inside: str, field: str
) -> None:
    found = check(client, workflows, f"{{type: object, {inside}}}")

    assert found["error"] == f"Step 'a': `{field}` has `oops`, which is not a JSON Schema keyword."


def test_names_and_values_are_not_taken_for_keywords(client: TestClient, workflows: Path) -> None:
    output = yaml.safe_dump(
        {
            "type": "object",
            "title": "t",
            "$comment": "c",
            "required": ["clear"],
            "additionalProperties": False,
            "dependencies": {"clear": ["other"]},
            "dependentRequired": {"clear": ["other"]},
            "properties": {
                "clear": {"enum": [{"oops": 1}], "const": {"oops": 1}, "format": "uri"},
                "other": {"default": {"oops": 1}, "examples": [{"oops": 1}], "items": True},
                "shorthand": "string",
            },
        },
        default_flow_style=True,
        width=10_000,
    ).strip()

    assert check(client, workflows, output)["error"] is None


@pytest.mark.parametrize(
    "steps",
    [
        [{"id": "m", "type": "model", "prompt": "Small?"}],
        [
            {
                "id": "polish",
                "type": "repeat",
                "max": 2,
                "until": {"value": "m.v", "in": ["clean"]},
                "steps": [{"id": "m", "type": "model", "prompt": "Clean?"}],
            }
        ],
        [
            {"id": "ask", "type": "gate", "message": "Go?", "answers": ["go", "no"]},
            {
                "id": "c",
                "type": "condition",
                "value": "ask.answer",
                "cases": {"go": [{"id": "m", "type": "agent", "prompt": "Do it."}]},
                "otherwise": [],
            },
        ],
    ],
    ids=["model", "in a Repeat", "in a case"],
)
def test_every_step_with_an_output_is_checked(
    client: TestClient, workflows: Path, steps: list[dict]
) -> None:
    output = {
        "type": "object",
        "required": ["v"],
        "properties": {"v": {"type": "string", "enum": ["clean", "fix"], "oops": 1}},
    }
    last = steps[-1]
    step = last["steps"][0] if "steps" in last else last.get("cases", {}).get("go", [last])[0]
    step["output"] = output
    text = yaml.safe_dump({"version": 2, "projects": ["web"], "steps": steps})

    error = validate(client, workflows, text)["error"]

    assert (
        error == "Step 'm': `output.properties.v` has `oops`, which is not a JSON Schema keyword."
    )
