"""What makes the `create:` of a Task step valid: its list, the Gate before it and its fields."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_repeat_steps import flow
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
CREATE = "  - id: make\n    type: task\n    create: {from: plan.items}\n"


def create(fields: str = "from: plan.items") -> str:
    return f"  - id: make\n    type: task\n    create: {{{fields}}}\n"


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


# A list made or approved inside a Repeat: a version 2 file, with `make` after the Steps.
ENUM = {"type": "string", "enum": ["go", "again"]}
PLAN_STEP = {
    "id": "plan",
    "type": "agent",
    "changes_files": False,
    "output": {
        "type": "object",
        "required": ["items", "kind"],
        "properties": {"items": {"type": "array"}, "kind": ENUM},
    },
}
CHECK_STEP = {
    "id": "check",
    "type": "agent",
    "changes_files": False,
    "output": {"type": "object", "required": ["kind"], "properties": {"kind": ENUM}},
}
MAKE_STEP = {"id": "make", "type": "task", "create": {"from": "plan.items"}}
ON_PLAN = {"value": "plan.kind", "in": ["go"]}
ON_CHECK = {"value": "check.kind", "in": ["go"]}
ON_GATE = {"value": "ok.answer", "in": ["go"]}


def gate_step(step_id: str = "ok") -> dict:
    return {"id": step_id, "type": "gate", "message": "Create them", "answers": ["go", "no"]}


def loop(steps: list[dict], until: dict | list, **more) -> dict:
    return {"id": "loop", "type": "repeat", "max": 2, "until": until, "steps": steps, **more}


def guard(*met: bool | str) -> dict:
    return {"when": {"met": list(met)}, "otherwise": "Not clean."}


MAYBE_PLAN = {**PLAN_STEP, "when": {"value": "check.kind", "in": ["again"]}}
PLAN_AFTER_NO = {**PLAN_STEP, "when": {"value": "ok.answer", "in": ["no"]}}
AFTER_THE_GATE = [gate_step(), PLAN_AFTER_NO]


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param([loop([PLAN_STEP], ON_PLAN)], id="no Gate"),
        pytest.param([gate_step(), loop([PLAN_STEP], ON_PLAN)], id="Gate before the Repeat"),
        pytest.param([loop([PLAN_STEP, gate_step()], ON_PLAN)], id="a match skips the Gate"),
        pytest.param(
            [PLAN_STEP, loop([CHECK_STEP, gate_step()], ON_CHECK)],
            id="a match in Pass 1 skips the Gate",
        ),
        pytest.param([loop([gate_step(), PLAN_STEP], ON_PLAN)], id="Gate before the list"),
        pytest.param(
            [loop([CHECK_STEP, MAYBE_PLAN], ON_CHECK)], id="Pass 2 ends with the list of Pass 1"
        ),
        pytest.param(
            [loop(AFTER_THE_GATE, ON_GATE, guard=guard(True, False))],
            id="a Guard lets the last Pass end after the list",
        ),
        pytest.param(
            [loop(AFTER_THE_GATE, ON_GATE, guard=guard("true", "false"))],
            id="a Guard written with text",
        ),
    ],
)
def test_a_list_a_repeat_can_leave_unseen_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, steps: list[dict]
) -> None:
    entry = entry_of(client, tmp_path, workflows, flow([*steps, MAKE_STEP]))

    assert entry["usable"] is False
    assert "no Gate in between" in entry["unusable_reason"]


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param([loop([PLAN_STEP], ON_PLAN), gate_step()], id="Gate after the Repeat"),
        pytest.param([loop([PLAN_STEP, gate_step()], ON_GATE)], id="until reads the Gate"),
        pytest.param(
            [loop([PLAN_STEP, gate_step(), CHECK_STEP], ON_CHECK)], id="Gate before the check"
        ),
        pytest.param(
            [loop([PLAN_STEP, gate_step()], [ON_GATE, ON_PLAN])],
            id="the last Step until names, in the body's order",
        ),
        pytest.param(
            [loop(AFTER_THE_GATE, ON_GATE)], id="the next Pass's Gate comes after the list"
        ),
        pytest.param(
            [loop(AFTER_THE_GATE, ON_GATE, guard=guard(True))],
            id="a Guard that stops an unmet Repeat",
        ),
        pytest.param(
            [loop(AFTER_THE_GATE, ON_GATE, guard=guard(True, False), last_pass="check_only")],
            id="the last Pass ends at its check",
        ),
        pytest.param(
            [loop([CHECK_STEP, MAYBE_PLAN], ON_CHECK, max=1)], id="only one Pass, so no list yet"
        ),
        pytest.param([PLAN_STEP, loop([gate_step()], ON_GATE)], id="Gate inside the Repeat"),
        pytest.param(
            [
                PLAN_STEP,
                CHECK_STEP,
                {
                    "id": "which",
                    "type": "condition",
                    "value": "check.kind",
                    "cases": {"go": [loop([gate_step()], ON_GATE)]},
                    "otherwise": [
                        loop(
                            [gate_step("ok2")],
                            {"value": "ok2.answer", "in": ["go"]},
                            id="other_loop",
                        )
                    ],
                },
            ],
            id="a Repeat in each branch of a Condition",
        ),
    ],
)
def test_a_list_a_gate_shows_on_every_way_out_of_a_repeat_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path, steps: list[dict]
) -> None:
    entry = entry_of(client, tmp_path, workflows, flow([*steps, MAKE_STEP]))

    assert entry["usable"] is True, entry
