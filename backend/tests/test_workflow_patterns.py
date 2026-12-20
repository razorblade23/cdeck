"""The Patterns the editor and `cdeck workflow patterns` offer, served over HTTP."""

import copy
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_workflow_error_location import validate
from test_workflow_schema_kinds import APPROVE, PLAN

pytestmark = pytest.mark.usefixtures("web_project")

REVIEWED = {
    "id": "review_it",
    "type": "agent",
    "prompt": "Review the change.",
    "output": {
        "type": "object",
        "required": ["verdict"],
        "properties": {"verdict": {"type": "string", "enum": ["clean", "dirty"]}},
    },
}

# What each Pattern needs before it in a minimal file, and what fills its empty fields.
BEFORE = {"split-into-child-tasks": [PLAN, APPROVE], "merge-when-clean": [REVIEWED]}
FILLED = {
    "ask-me-first": {
        "ask.message": "Go on?",
        "ask.answers": ["go", "no"],
        "by_answer.cases": {"go": []},
        "by_answer.otherwise": [],
    },
    "agent-then-my-review": {
        "work.prompt": "Do it.",
        "review.message": "Look at it.",
        "review.answers": ["go", "no"],
    },
    "split-into-child-tasks": {
        "create_tasks.create.from": "plan.tasks",
        "fan_out.tasks": "create_tasks",
        "fan_out.workflow": "implement",
        "fan_out.approved_by": "approve",
    },
    "merge-when-clean": {"if_clean.value": "review_it.verdict"},
}


def patterns(client: TestClient) -> list[dict]:
    response = client.get("/api/workflow-patterns")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_four_patterns_are_listed_with_what_the_editor_needs(client: TestClient) -> None:
    listed = patterns(client)
    assert [p["name"] for p in listed] == [
        "Ask me first",
        "Agent, then my review",
        "Split into Child Tasks",
        "Merge when clean",
    ]
    for pattern in listed:
        assert set(pattern) == {"id", "name", "sentence", "steps", "wired", "empty"}
        assert pattern["sentence"].strip() and pattern["steps"] and pattern["empty"]
    kinds = {p["id"]: [s["type"] for s in p["steps"]] for p in listed}
    assert kinds == {
        "ask-me-first": ["gate", "condition"],
        "agent-then-my-review": ["agent", "gate"],
        "split-into-child-tasks": ["task", "delegate", "join", "combine"],
        "merge-when-clean": ["condition"],
    }


def test_the_wired_fields_are_the_condition_value_the_join_delegate_and_the_combine_join(
    client: TestClient,
) -> None:
    wired = {
        (w["step"], w["field"], w["to"], w["suffix"]) for p in patterns(client) for w in p["wired"]
    }
    assert wired == {
        ("by_answer", "value", "ask", ".answer"),
        ("wait", "delegate", "fan_out", ""),
        ("combine_all", "join", "wait", ""),
    }


def test_a_wired_field_holds_the_step_it_names_and_an_empty_field_is_absent(
    client: TestClient,
) -> None:
    for pattern in patterns(client):
        by_id = {s["id"]: s for s in pattern["steps"]}
        for wire in pattern["wired"]:
            assert wire["to"] in by_id
            assert by_id[wire["step"]][wire["field"]] == wire["to"] + wire["suffix"]
        for empty in pattern["empty"]:
            step = by_id.get(empty["step"]) or {}
            *path, last = empty["field"].split(".")
            for key in path:
                step = step.get(key, {})
            assert last not in step, f"{pattern['id']} fills {empty}"


def test_each_pattern_with_its_empty_fields_filled_in_passes_the_check(
    client: TestClient, workflows: Path
) -> None:
    for pattern in patterns(client):
        steps = copy.deepcopy(pattern["steps"])
        by_id = {s["id"]: s for s in steps}
        filled = FILLED[pattern["id"]]
        assert set(filled) == {f"{e['step']}.{e['field']}" for e in pattern["empty"]}
        for path, value in filled.items():
            step_id, *keys = path.split(".")
            target = by_id[step_id]
            for key in keys[:-1]:
                target = target.setdefault(key, {})
            target[keys[-1]] = value
        steps = [*copy.deepcopy(BEFORE.get(pattern["id"], [])), *steps]
        text = yaml.safe_dump({"version": 1, "projects": ["web"], "steps": steps})
        result = validate(client, workflows, text)
        assert result["error"] is None, f"{pattern['id']}: {result['error']}\n{json.dumps(steps)}"


def test_a_pattern_is_not_valid_before_its_empty_fields_are_filled_in(
    client: TestClient, workflows: Path
) -> None:
    pattern = next(p for p in patterns(client) if p["id"] == "agent-then-my-review")
    text = yaml.safe_dump({"version": 1, "projects": ["web"], "steps": pattern["steps"]})
    assert validate(client, workflows, text)["error"] is not None
