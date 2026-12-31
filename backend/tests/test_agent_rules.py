"""What an Agent may not do is refused by the API itself (ADR-0036)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatch
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.main import api
from cdeck.routers.agent_rules import RULE_ATTRIBUTE

AGENT = {"X-Cdeck-Author": "agent"}


def _routes(router, prefix: str = "") -> Iterator[APIRoute]:
    for route in router.routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from _routes(route.original_router)


def _rules(dependant) -> set[str]:
    found = {getattr(dependant.call, RULE_ATTRIBUTE, None)}
    for sub in dependant.dependencies:
        found |= _rules(sub)
    return found - {None}


def test_every_writing_route_allows_or_refuses_an_agent_explicitly() -> None:
    writing = [r for r in _routes(api) if r.methods - {"GET", "HEAD", "OPTIONS"}]
    assert len(writing) > 40  # the walk found the routes
    undecided = [f"{sorted(r.methods)} {r.path}" for r in writing if not _rules(r.dependant)]
    assert undecided == [], (
        "Say whether an Agent may call these: `dependencies=[user_only(...)]` or "
        "`dependencies=[agent_may(...)]` from cdeck.routers.agent_rules"
    )


def _refused(response) -> None:
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["reason"] == "agent_forbidden"
    assert body["message"].startswith("An Agent may not ")


def _id(client: TestClient, project: dict, **fields) -> int:
    return make_task(client, project["id"], "Work", **fields)["id"]


def test_an_agent_may_not_move_a_task_into_now(client: TestClient, project: dict) -> None:
    task_id = _id(client, project)

    _refused(
        client.post(
            f"/api/tasks/{task_id}/move", json={"column": "now", "position": 0}, headers=AGENT
        )
    )

    assert client.get(f"/api/tasks/{task_id}").json()["column"] == "later"


def test_an_agent_may_not_create_a_task_in_now(client: TestClient, project: dict) -> None:
    _refused(
        client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "T", "column": "now"},
            headers=AGENT,
        )
    )


def test_an_agent_may_move_between_later_and_next(client: TestClient, project: dict) -> None:
    task_id = _id(client, project)

    moved = client.post(
        f"/api/tasks/{task_id}/move", json={"column": "next", "position": 0}, headers=AGENT
    )

    assert moved.status_code == 200
    assert moved.json()["column"] == "next"


@pytest.mark.parametrize("source", ["now", "done"])
def test_an_agent_may_not_move_a_task_that_is_in_now_or_done(
    client: TestClient, project: dict, source: str
) -> None:
    task_id = _id(client, project)
    moved(client, task_id, source)

    for column in ("later", "next"):
        response = client.post(
            f"/api/tasks/{task_id}/move", json={"column": column, "position": 0}, headers=AGENT
        )
        _refused(response)
    assert client.get(f"/api/tasks/{task_id}").json()["column"] == source
    assert moved(client, task_id, "later")["column"] == "later"  # you may


def test_an_agent_may_not_create_a_task_in_done(client: TestClient, project: dict) -> None:
    _refused(
        client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "T", "column": "done"},
            headers=AGENT,
        )
    )


def test_an_agent_may_not_finish_a_task_with_an_unfinished_run(
    client: TestClient, project: dict, workflows: Path
) -> None:
    write_workflow(
        workflows,
        "go",
        f"version: 1\nprojects: [{project['name']}]\nsteps:\n  - id: ask\n    type: gate\n"
        "    message: Go?\n    answers: [go, no]\n",
    )
    task_id = _id(client, project)
    assert dispatch(client, task_id, "go").status_code == 201

    refused = client.post(f"/api/tasks/{task_id}/finish", json={}, headers=AGENT)

    _refused(refused)
    assert "Run" in refused.json()["message"]
    assert client.get(f"/api/tasks/{task_id}").json()["column"] != "done"
    # You may, which cancels the Run.
    assert client.post(f"/api/tasks/{task_id}/finish", json={}).status_code == 200


def test_an_agent_may_not_move_a_task_to_done_by_moving(client: TestClient, project: dict) -> None:
    task_id = _id(client, project)

    response = client.post(
        f"/api/tasks/{task_id}/move", json={"column": "done", "position": 0}, headers=AGENT
    )

    _refused(response)
    assert "finish" in response.json()["message"]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("DELETE", "/api/tasks/{t}", None),
        ("POST", "/api/tasks/{t}/start", {}),
        ("POST", "/api/tasks/{t}/resume", {}),
        ("POST", "/api/projects/{p}/new-session", {}),
        ("POST", "/api/tasks/{t}/stop", None),
        ("PUT", "/api/tasks/{t}/assessment", {"kind": "human", "effort": "small"}),
        ("DELETE", "/api/tasks/{t}/assessment", None),
        ("DELETE", "/api/tasks/{t}/worktree", None),
        ("POST", "/api/tasks/{t}/link", {"issue_number": 1}),
        ("POST", "/api/tasks/{t}/runs", {"workflow": "x"}),
        ("POST", "/api/tasks/{t}/track-run", {}),
        ("POST", "/api/tasks/{t}/take-on", {}),
        ("POST", "/api/tasks/{t}/turn-down", {}),
        ("POST", "/api/projects/{p}/run-next", {"task_ids": [], "digest": "x"}),
        ("POST", "/api/runs/1/answer", {}),
        ("POST", "/api/runs/1/retry", {}),
        ("POST", "/api/runs/1/attempts/1/resume", {}),
        ("POST", "/api/runs/1/cancel", None),
        ("POST", "/api/tasks/{t}/pull-request", {}),
        ("PUT", "/api/tasks/{t}/handoff-note", {"text": "x"}),
        ("POST", "/api/projects/{p}/archive", None),
        ("POST", "/api/projects/{p}/sync", None),
        ("POST", "/api/ideas", {"text": "x"}),
        ("POST", "/api/workflow-files", {"name": "x", "content": ""}),
        ("PUT", "/api/default-agent", {"agent": "claude-code"}),
    ],
)
def test_an_agent_is_refused_what_only_you_may_do(
    client: TestClient, project: dict, method: str, path: str, body: dict | None
) -> None:
    task_id = _id(client, project)
    url = path.format(t=task_id, p=project["id"])

    _refused(client.request(method, url, json=body, headers=AGENT))
    assert client.get(f"/api/tasks/{task_id}").status_code == 200


def test_you_may_still_delete_a_task(client: TestClient, project: dict) -> None:
    task_id = _id(client, project)

    assert client.delete(f"/api/tasks/{task_id}").status_code == 204
