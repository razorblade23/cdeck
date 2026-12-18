"""`resolve:` on a Delegate step (ADR-0038): what it may hold, which widening it is, and the copy
each Child Run it begins keeps of it, as the Parent Run held it when the Child Run began.
"""

# ruff: noqa: F811  (the `task` fixture is imported)

from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import finished, get_run, retry_run
from sqlmodel import Session
from test_combine_resolve import COMBINE, GRANTS, flow, saved, task, validated  # noqa: F401
from test_delegate_steps import (
    CHILD,
    PARENT,
    SUMMARY,
    children_commit,  # noqa: F401
    children_of,
    delegating,
)
from test_delegate_validation import DELEGATE
from test_gate_steps import answer
from test_join_steps import JOIN, at_a_join
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.workflows.models import Run
from cdeck.workflows.stacking import blocker_resolve


def delegate_flow(resolve: str = "", top: str = "") -> str:
    """A valid Workflow whose Delegate step has this written for its `resolve`."""
    written = f"    resolve:{resolve}\n" if resolve else ""
    return flow("", top).replace(DELEGATE, DELEGATE + written)


@pytest.mark.parametrize(
    "resolve",
    [
        "",
        " {}",
        " {grants: [net, sock]}",
        " {agent: codex, grants: [net], limits: {minutes: 10, tokens: 1000}, model: gpt}",
        " {limits: {minutes: 10, usd: 2, turns: 30}, agent: claude-code, model: opus}",
    ],
)
def test_a_delegate_step_may_opt_in_as_a_combine_step_does(
    client: TestClient, workflows: Path, task: dict, resolve: str
) -> None:
    assert validated(client, workflows, delegate_flow(resolve))["error"] is None


@pytest.mark.parametrize(
    ("resolve", "complaint", "field"),
    [
        (" ", "resolve: {}", []),
        (" true", "True is not of type 'object'", []),
        (" {grants: [net, nope]}", "'nope'", ["grants", 1]),
        (" {limits: {tokens: 5}}", "Claude Code takes no `tokens` limit", ["limits", "tokens"]),
        (" {agent: codex, grants: [sock]}", "unix_sockets", ["grants", 0]),
        (" {agent: gemini}", "'gemini'", ["agent"]),
        (" {model: ''}", "model", ["model"]),
        (" {prompt: Take theirs.}", "'prompt' was unexpected", []),
    ],
)
def test_anything_else_in_a_delegate_steps_resolve_is_invalid_as_on_a_combine_step(
    client: TestClient, workflows: Path, task: dict, resolve: str, complaint: str, field: list
) -> None:
    found = validated(client, workflows, delegate_flow(resolve))

    assert found["error"] is not None
    assert complaint in found["error"]
    assert found["location"] == {"step": [3], "field": ["resolve", *field]}


def test_combine_and_delegate_share_one_definition_of_resolve(client: TestClient) -> None:
    defs = client.get("/api/workflow-schema").json()["$defs"]

    for step in ("combine", "delegate"):
        assert defs[step]["properties"]["resolve"]["$ref"] == "#/$defs/resolve"
    assert set(defs["resolve"]["properties"]) == {"grants", "limits", "agent", "model"}
    assert "Gate then always follows" in defs["combine"]["properties"]["resolve"]["description"]
    assert "no Gate follows" in defs["delegate"]["properties"]["resolve"]["description"]


@pytest.mark.parametrize("before", ["", " {}", " {grants: [sock]}"])
def test_a_save_that_adds_a_grant_to_a_delegate_steps_resolve_asks_for_confirmation(
    client: TestClient, workflows: Path, task: dict, before: str
) -> None:
    after = delegate_flow(" {grants: [sock, net]}" if "sock" in before else " {grants: [net]}")

    asked = saved(client, workflows, delegate_flow(before), after)

    assert asked.status_code == 409, asked.text
    assert asked.json()["reason"] == "unconfirmed_widening"
    assert asked.json()["changes"] == ["Delegate step 'hand' now names the Grant 'net'."]
    assert (
        saved(client, workflows, delegate_flow(before), after, confirm_widening=True).status_code
        == 200
    )


def test_a_save_that_adds_no_grant_to_a_delegate_steps_resolve_asks_nothing(
    client: TestClient, workflows: Path, task: dict
) -> None:
    response = saved(
        client,
        workflows,
        delegate_flow(" {grants: [net, sock]}"),
        delegate_flow(" {grants: [net]}"),
    )

    assert response.status_code == 200, response.text


# --- The copy a Child Run keeps ----------------------------------------------------------------

WITH_RESOLVE = (
    PARENT.replace("steps:\n", "grants:\n  net: {domains: [a.example]}\nsteps:\n", 1)
    + "    resolve: {grants: [net], model: opus}\n"
)
COPY = {
    "resolve": {"grants": ["net"], "model": "opus"},
    "grants": {"net": {"domains": ["a.example"]}},
}


def held(client: TestClient, run: dict) -> list[dict | None]:
    with Session(client.app.state.engine) as db:
        return [blocker_resolve(db.get(Run, c["id"])) for c in children_of(client, run)]


def test_a_child_run_begun_by_a_step_without_resolve_holds_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude)
    assert answer(client, run["id"], "go").status_code == 200
    parent = finished(client, run["id"])

    assert held(client, parent) == [None] * 3


def test_a_child_run_keeps_the_copy_it_began_with_through_edits_and_a_retry(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    failing = {
        "lines": [
            stand_in_claude.init(),
            stand_in_claude.result(subtype="error_max_budget_usd", is_error=True),
        ]
    }
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
    _, run = delegating(
        client, tmp_path, workflows, claude, failing, built, built, built,
        parent=WITH_RESOLVE, after=JOIN,
    )  # fmt: skip
    parent = at_a_join(client, run)  # the failed Child Run keeps the Parent Run waiting
    assert held(client, parent) == [COPY] * 3

    # Neither file holds the block now, and the Grant has changed.
    write_workflow(workflows, "flow", PARENT.replace("steps:\n", "grants:\n  net: {}\nsteps:\n", 1))
    write_workflow(workflows, "child", CHILD + "\n")
    first = children_of(client, parent)[0]
    assert finished(client, first["id"])["state"] == "failed"
    retried = retry_run(client, first["id"])
    assert retried.status_code == 200, retried.text

    assert get_run(client, first["id"])["id"] == first["id"]
    assert held(client, parent) == [COPY] * 3


# --- The Dispatch sheet and the model chosen there ---------------------------------------------


def sheet_agents(client: TestClient, task_id: int) -> list[str]:
    response = client.get(f"/api/tasks/{task_id}/workflows/flow/sheet")
    assert response.status_code == 200, response.text
    return response.json()["agents"]


def test_the_sheet_lists_the_agent_of_a_delegate_steps_resolve_among_those_the_workflow_uses(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "the big one")
    write_workflow(workflows, "child", CHILD)
    write_workflow(workflows, "flow", PARENT)
    assert sheet_agents(client, task["id"]) == ["claude-code"]  # no `resolve:`: as before

    write_workflow(workflows, "flow", PARENT + "    resolve: {agent: codex}\n")
    assert sheet_agents(client, task["id"]) == ["claude-code", "codex"]


def test_the_model_chosen_at_dispatch_reaches_each_child_runs_resolve_copy(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
    _, run = delegating(
        client, tmp_path, workflows, claude, built, built, built,
        parent=WITH_RESOLVE, after=JOIN, model="sonnet",
    )  # fmt: skip
    parent = at_a_join(client, run)

    children = children_of(client, parent)
    assert [(c["model"], c["model_agent"]) for c in children] == [("sonnet", "claude-code")] * 3
    assert held(client, parent) == [COPY] * 3


def test_a_delegate_step_with_resolve_changes_no_files_itself() -> None:
    # Its Agent works in the Child Runs' `cdeck:blockers` steps, which hold their own place.
    from cdeck.workflows.occupancy import changes_files

    step = {"id": "hand", "type": "delegate", "resolve": {}}

    assert changes_files(step) is False
    assert changes_files({"id": "x", "type": "combine", "resolve": {}}) is True


@pytest.mark.parametrize("kind", ["agent", "model", "condition", "task", "notify", "gate", "merge"])
def test_resolve_is_refused_on_every_other_step_type(kind: str) -> None:
    from jsonschema import Draft202012Validator

    from cdeck.workflows.files import schema

    step = {"id": "s", "type": kind, "resolve": {}}
    errors = list(Draft202012Validator(schema()).iter_errors({"name": "w", "steps": [step]}))

    assert any("'resolve' was unexpected" in e.message for e in errors)
