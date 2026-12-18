"""`resolve:` on a Combine step, which says beforehand that an Agent may resolve its Conflicts
(ADR-0038): what it may hold, what its error says, and where else the file's reader counts it.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_combine_steps import LINK
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_delegate_steps import CHILD
from test_delegate_validation import DELEGATE
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

GRANTS = (
    "grants:\n  net: {domains: [a.example]}\n  sock: {unix_sockets: true}\n"
    "  slow: {command_minutes: 20}\n"
)
COMBINE = "  - id: combine\n    type: combine\n    join: wait\n"


def flow(resolve: str = "", top: str = "", plan: str = PLAN) -> str:
    """A valid Workflow that ends in a Combine step, with this written for its `resolve`."""
    head = HEAD.replace("steps:\n", top + GRANTS + "steps:\n")
    written = f"    resolve:{resolve}\n" if resolve else ""
    return head + plan + GATE + CREATE + DELEGATE + LINK + COMBINE + written


@pytest.fixture
def task(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    write_workflow(workflows, "child", CHILD)
    return make_task(client, make_project(client, tmp_path, "mine")["id"])


def validated(client: TestClient, workflows: Path, text: str) -> dict:
    write_workflow(workflows, "flow", "")
    response = client.post("/api/workflow-files/flow/validate", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("resolve", "top"),
    [
        ("", ""),  # without the block, as ever
        (" {}", ""),
        (" {grants: [net, sock]}", ""),
        (" {limits: {minutes: 10, usd: 2, turns: 30}}", ""),
        (" {agent: codex}", ""),
        (" {model: opus}", ""),
        (" {agent: codex, grants: [net], limits: {minutes: 10, tokens: 1000}, model: gpt}", ""),
        # The Agent falls back to the file's.
        (" {limits: {tokens: 1000}}", "agent: codex\n"),
        (" {agent: claude-code, limits: {usd: 2}}", "agent: codex\n"),
    ],
)
def test_a_combine_step_may_opt_in_with_any_of_four_settings(
    client: TestClient, workflows: Path, task: dict, resolve: str, top: str
) -> None:
    assert validated(client, workflows, flow(resolve, top))["error"] is None


@pytest.mark.parametrize(
    ("resolve", "top", "complaint", "field"),
    [
        (" ", "", "resolve: {}", []),
        (" null", "", "resolve: {}", []),
        (" true", "", "True is not of type 'object'", []),
        (" {grants: [net, nope]}", "", "'nope'", ["grants", 1]),
        (" {limits: {tokens: 5}}", "", "Claude Code takes no `tokens` limit", ["limits", "tokens"]),
        (" {limits: {usd: 5}}", "agent: codex\n", "Codex takes no `usd`", ["limits", "usd"]),
        (" {agent: codex, limits: {turns: 5}}", "", "Codex takes no `turns`", ["limits", "turns"]),
        (" {limits: {minutes: 0}}", "", "minutes", ["limits", "minutes"]),
        (" {agent: codex, grants: [sock]}", "", "unix_sockets", ["grants", 0]),
        (" {agent: codex, grants: [net, slow]}", "", "command_minutes", ["grants", 1]),
        (" {agent: gemini}", "", "'gemini'", ["agent"]),
        (" {model: ''}", "", "model", ["model"]),
        (" {prompt: Take theirs.}", "", "'prompt' was unexpected", []),
        (" {gate: false}", "", "'gate' was unexpected", []),
        (" {answers: [go]}", "", "'answers' was unexpected", []),
        (" {skill: merge}", "", "'skill' was unexpected", []),
        (" {changes_files: true}", "", "'changes_files' was unexpected", []),
    ],
)
def test_anything_else_in_resolve_is_invalid_with_the_reason_at_its_place(
    client: TestClient,
    workflows: Path,
    task: dict,
    resolve: str,
    top: str,
    complaint: str,
    field: list,
) -> None:
    found = validated(client, workflows, flow(resolve, top))

    assert found["error"] is not None
    assert complaint in found["error"]
    assert found["location"] == {"step": [5], "field": ["resolve", *field]}


def test_only_a_combine_step_takes_resolve(client: TestClient, workflows: Path, task: dict) -> None:
    text = flow().replace(LINK, LINK.replace("delegate: hand", "delegate: hand, resolve: {}"))

    assert "'resolve' was unexpected" in validated(client, workflows, text)["error"]


def test_the_workflow_schema_knows_resolve(client: TestClient) -> None:
    defs = client.get("/api/workflow-schema").json()["$defs"]
    combine = defs["combine"]

    assert combine["required"] == ["join"]
    assert combine["properties"]["resolve"]["$ref"] == "#/$defs/resolve"  # shared with Delegate
    resolve = defs["resolve"]
    assert set(resolve["properties"]) == {"grants", "limits", "agent", "model"}
    assert resolve["additionalProperties"] is False


def test_the_sheet_names_the_agent_that_may_resolve_conflicts(
    client: TestClient, workflows: Path, task: dict
) -> None:
    def agents(text: str) -> list[str]:
        write_workflow(workflows, "flow", text)
        response = client.get(f"/api/tasks/{task['id']}/workflows/flow/sheet")
        assert response.status_code == 200, response.text
        return response.json()["agents"]

    assert agents(flow()) == ["claude-code"]
    assert agents(flow(" {}")) == ["claude-code"]
    assert agents(flow(" {agent: codex}")) == ["claude-code", "codex"]
    # With none of its own the block's Agent is the file's.
    own = PLAN.replace("type: agent\n", "type: agent\n    agent: claude-code\n")
    assert agents(flow("", "agent: codex\n", own)) == ["claude-code"]
    assert agents(flow(" {}", "agent: codex\n", own)) == ["claude-code", "codex"]


def saved(client: TestClient, workflows: Path, before: str, after: str, **flags: bool):
    write_workflow(workflows, "flow", before)
    version = client.get("/api/workflow-files/flow").json()["version"]
    return client.put("/api/workflow-files/flow", json={"text": after, "version": version, **flags})


@pytest.mark.parametrize("before", ["", " {}", " {grants: [sock]}"])
def test_a_save_that_adds_a_grant_to_resolve_asks_for_confirmation(
    client: TestClient, workflows: Path, task: dict, before: str
) -> None:
    after = flow(" {grants: [sock, net]}" if "sock" in before else " {grants: [net]}")

    asked = saved(client, workflows, flow(before), after)

    assert asked.status_code == 409, asked.text
    assert asked.json()["reason"] == "unconfirmed_widening"
    assert asked.json()["changes"] == ["Combine step 'combine' now names the Grant 'net'."]
    assert saved(client, workflows, flow(before), after, confirm_widening=True).status_code == 200


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("", " {}"),
        (" {grants: [net, sock]}", " {grants: [net]}"),
        (" {grants: [net]}", ""),
        (" {grants: [net]}", " {grants: [net], limits: {usd: 50}}"),
    ],
)
def test_a_save_that_adds_no_grant_to_resolve_asks_nothing(
    client: TestClient, workflows: Path, task: dict, before: str, after: str
) -> None:
    response = saved(client, workflows, flow(before), flow(after))

    assert response.status_code == 200, response.text
