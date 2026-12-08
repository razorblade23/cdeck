"""What makes the `create:` of an Issue step valid: its list, the Gate before it and its fields."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

HEAD = "version: 1\nprojects: [mine]\nsteps:\n"
PLAN = """\
  - id: plan
    type: agent
    changes_files: false
    output:
      type: object
      required: [items, note]
      properties:
        items: {type: array}
        note: {type: string}
        maybe: {type: array}
"""
PLAN_WITH_ENUM = PLAN.replace("note: {type: string}", "kind: {type: string, enum: [go]}").replace(
    "required: [items, note]", "required: [items, kind]"
)
GATE = "  - {id: ok, type: gate, message: Create them, answers: [go, no]}\n"
CREATE = "  - id: make\n    type: issue\n    create: {from: plan.items}\n"


def create(fields: str = "from: plan.items") -> str:
    return f"  - id: make\n    type: issue\n    create: {{{fields}}}\n"


def entry_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    return entry


@pytest.mark.parametrize(
    "text",
    [
        HEAD + PLAN + GATE + CREATE,
        HEAD + PLAN + GATE + create("from: plan.items, add: [child], max: 3"),
        # A Gate on each branch of a Condition lies on every path.
        HEAD
        + PLAN_WITH_ENUM
        + "  - id: which\n    type: condition\n    value: plan.kind\n    cases:\n"
        + "      go:\n        - {id: g1, type: gate, message: Sure, answers: [go]}\n"
        + "    otherwise:\n        - {id: g2, type: gate, message: Sure, answers: [go]}\n"
        + create(),
        # A Gate before the Condition does as well.
        HEAD
        + PLAN
        + GATE
        + "  - {id: c, type: condition, value: ok.answer, cases: {go: []}, otherwise: []}\n"
        + create(),
    ],
)
def test_a_creating_step_after_a_gate_that_follows_its_list_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path, text: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["unusable_reason"] is None or "Local" in entry["unusable_reason"]
    assert "create" not in (entry["unusable_reason"] or "")


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        # A list nobody saw.
        (HEAD + PLAN + CREATE, "no Gate in between"),
        # The Gate is before the Agent step, so it does not see the list.
        (HEAD + GATE + PLAN + CREATE, "no Gate in between"),
        # A Gate on only one way to the step.
        (
            HEAD
            + PLAN_WITH_ENUM
            + "  - id: which\n    type: condition\n    value: plan.kind\n    cases:\n"
            + "      go:\n        - {id: g, type: gate, message: Sure, answers: [go]}\n"
            + "    otherwise: []\n"
            + CREATE,
            "no Gate in between",
        ),
    ],
)
def test_a_creating_step_a_list_can_reach_without_a_gate_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (HEAD + GATE + create("from: plan.items"), "create.from"),  # no such step
        (HEAD + PLAN + GATE + create("from: plan.nope"), "create.from"),
        (HEAD + PLAN + GATE + create("from: plan.note"), "create.from"),  # not an array
        (HEAD + PLAN + GATE + create("from: plan.maybe"), "create.from"),  # not required
        (HEAD + PLAN + GATE + create("from: ok.answer"), "create.from"),  # a Gate
        (HEAD + create("from: plan.items") + PLAN + GATE, "create.from"),  # later, not earlier
        (HEAD + PLAN + GATE + create("from: plan"), "from"),
        (HEAD + PLAN + GATE + create("add: [x]"), "from"),
        (HEAD + PLAN + GATE + create("from: plan.items, add: []"), "add"),
        (HEAD + PLAN + GATE + create("from: plan.items, add: ['{{ plan.note }}']"), "literal"),
        (HEAD + PLAN + GATE + create("from: plan.items, max: 0"), "max"),
        (HEAD + PLAN + GATE + create("from: plan.items, max: 2.5"), "max"),
        (HEAD + PLAN + GATE + create("from: plan.items, max: many"), "max"),
        (HEAD + PLAN + GATE + create("from: plan.items, extra: 1"), "extra"),
    ],
)
def test_a_creating_step_with_a_wrong_field_is_refused_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_creating_step_does_nothing_else(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + PLAN
        + GATE
        + "  - id: make\n    type: issue\n    comment: hi\n    create: {from: plan.items}\n"
    )

    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "does not allow" in entry["unusable_reason"]
