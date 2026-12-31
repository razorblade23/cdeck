"""What makes a Delegate step valid: the creating step it names, the Gate that approves it and the
child Workflow, which may not itself delegate (ADR-0024).
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_creating_task_validation import (
    CREATE,
    GATE,
    HEAD,
    MAKE_STEP,
    ON_PLAN,
    PLAN,
    PLAN_STEP,
    gate_step,
    loop,
)
from test_projects import make_project
from test_repeat_steps import flow
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

DELEGATE = (
    "  - id: hand\n    type: delegate\n    tasks: make\n    workflow: child\n    approved_by: ok\n"
)
AGAIN = "  - {id: ok2, type: gate, message: Again, answers: [go]}\n"


def entry_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    """The listing of the Workflow `flow` that holds the text, among any others written."""
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    return next(e for e in listed(client, task["id"]) if e["id"] == "flow")


def delegate(**fields: str) -> str:
    """A Delegate step with these fields over the usual ones; a field given as `-` is left out."""
    named = {"tasks": "make", "workflow": "child", "approved_by": "ok", **fields}
    body = "".join(f"    {k}: {v}\n" for k, v in named.items() if v != "-")
    return f"  - id: hand\n    type: delegate\n{body}"


def test_a_delegate_step_after_the_gate_and_the_creating_step_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE)

    assert "hand" not in (entry["unusable_reason"] or "")
    assert "delegate" not in (entry["unusable_reason"] or "").lower()


def test_the_gate_may_be_followed_by_a_condition_before_the_creating_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + PLAN
        + GATE
        + "  - {id: c, type: condition, value: ok.answer, cases: {go: []}, otherwise: []}\n"
        + CREATE
        + DELEGATE
    )

    entry = entry_of(client, tmp_path, workflows, text)

    assert "hand" not in (entry["unusable_reason"] or "")


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        # `tasks` must name a Task step that creates, before this step.
        (HEAD + PLAN + GATE + CREATE + delegate(tasks="nope"), "tasks"),
        (HEAD + PLAN + GATE + CREATE + delegate(tasks="plan"), "tasks"),
        (HEAD + PLAN + GATE + CREATE + delegate(tasks="ok"), "tasks"),
        (
            HEAD
            + PLAN
            + GATE
            + "  - {id: label, type: task, add: [x]}\n"
            + CREATE
            + delegate(tasks="label"),
            "tasks",
        ),
        (HEAD + PLAN + GATE + delegate() + CREATE, "tasks"),
        # `approved_by` must be the Gate that lies between the list and the creating step.
        (HEAD + PLAN + GATE + CREATE + delegate(approved_by="nope"), "approved_by"),
        (HEAD + PLAN + GATE + CREATE + delegate(approved_by="plan"), "approved_by"),
        (HEAD + PLAN + GATE + CREATE + delegate(approved_by="make"), "approved_by"),
        # A Gate before the list was made saw no list.
        (HEAD + GATE + PLAN + AGAIN + CREATE + delegate(), "approved_by"),
        # A Gate after the creating step approves nothing that was created.
        (HEAD + PLAN + GATE + CREATE + AGAIN + delegate(approved_by="ok2"), "approved_by"),
        # Fields.
        (HEAD + PLAN + GATE + CREATE + delegate(workflow="-"), "workflow"),
        (HEAD + PLAN + GATE + CREATE + delegate(tasks="-"), "tasks"),
        (HEAD + PLAN + GATE + CREATE + delegate(approved_by="-"), "approved_by"),
        (HEAD + PLAN + GATE + CREATE + delegate(extra="1"), "extra"),
    ],
)
def test_a_delegate_step_that_does_not_follow_the_rules_is_refused_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_gate_on_only_one_branch_does_not_approve_the_list(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + PLAN.replace("note: {type: string}", "kind: {type: string, enum: [go]}").replace(
            "required: [items, note]", "required: [items, kind]"
        )
        + "  - id: which\n    type: condition\n    value: plan.kind\n    cases:\n"
        + "      go:\n        - {id: ok, type: gate, message: Sure, answers: [go]}\n"
        + "    otherwise: []\n"
        + "  - {id: make, type: task, create: {from: plan.items}}\n"
        + DELEGATE
    )

    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False


def test_a_delegate_step_may_not_name_a_workflow_that_has_a_delegate_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    write_workflow(
        workflows, "child", HEAD + PLAN + GATE + CREATE + DELEGATE.replace("child", "grandchild")
    )

    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE)

    assert entry["usable"] is False
    assert "'child'" in entry["unusable_reason"]
    assert "Delegate" in entry["unusable_reason"]


def test_a_workflow_that_delegates_to_itself_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + PLAN + GATE + CREATE + DELEGATE.replace("workflow: child", "workflow: flow")

    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "Delegate" in entry["unusable_reason"]


def test_a_child_workflow_that_is_missing_does_not_make_the_file_invalid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    # That is for the step to fail when it runs: the file may name a Workflow written later.
    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE)

    assert "hand" not in (entry["unusable_reason"] or "")


HAND_STEP = {
    "id": "hand",
    "type": "delegate",
    "tasks": "make",
    "workflow": "child",
    "approved_by": "ok",
}


@pytest.mark.parametrize(
    "between",
    [
        pytest.param([loop([PLAN_STEP], ON_PLAN), gate_step("ok2")], id="a Gate after it"),
        pytest.param(
            [loop([PLAN_STEP, gate_step("ok2")], {"value": "ok2.answer", "in": ["go"]})],
            id="a Gate in its body",
        ),
    ],
)
def test_a_gate_before_the_repeat_that_makes_the_list_does_not_approve_it(
    client: TestClient, tmp_path: Path, workflows: Path, between: list[dict]
) -> None:
    steps = [gate_step(), *between, MAKE_STEP, HAND_STEP]

    entry = entry_of(client, tmp_path, workflows, flow(steps))

    assert entry["usable"] is False
    assert "`approved_by` names 'ok', which must be a Gate" in entry["unusable_reason"]


def test_a_gate_after_the_repeat_that_makes_the_list_approves_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    write_workflow(workflows, "child", HEAD + PLAN)
    steps = [loop([PLAN_STEP], ON_PLAN), gate_step(), MAKE_STEP, HAND_STEP]

    entry = entry_of(client, tmp_path, workflows, flow(steps))

    assert entry["usable"] is True, entry
