"""Dispatching Runs and waiting for them, for the tests of Agent steps."""

import time
from pathlib import Path

from fastapi.testclient import TestClient
from httpx2 import Response

from cdeck.workflows import records

# The Workflow of one read-only Agent step, which returns a structured outcome.
TRIAGE = """\
version: 1
projects: [{projects}]
steps:
  - id: triage
    type: agent
    skill: mattpocock-skills:triage
    changes_files: false
    prompt: |
      Triage "{{{{ task.title }}}}". Change nothing on GitHub.

      {{{{ issue }}}}
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {{type: string, enum: [ready_for_agent, needs_info]}}
        comment: {{type: string}}
"""

# The same for a Local Task, which has no Issue to name.
TRIAGE_LOCAL = TRIAGE.replace("      {{{{ issue }}}}\n", "")

GOOD_OUTPUT = {"outcome": "needs_info", "comment": "What version?"}


def dispatch(
    client: TestClient, task_id: int, workflow_id: str, approved: dict | None = None
) -> Response:
    body: dict = {"workflow_id": workflow_id}
    if approved is not None:
        body["approved"] = approved
    return client.post(f"/api/tasks/{task_id}/runs", json=body)


def dispatched(
    client: TestClient, task_id: int, workflow_id: str, approved: dict | None = None
) -> dict:
    response = dispatch(client, task_id, workflow_id, approved)
    assert response.status_code == 201, response.text
    return response.json()


def approved_text(title: str, body: str = "", comments: list[dict] | None = None) -> dict:
    return {"title": title, "body": body, "comments": comments or []}


def get_run(client: TestClient, run_id: int) -> dict:
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code == 200, response.text
    return response.json()


def finished(client: TestClient, run_id: int, timeout: float = 20) -> dict:
    """The Run once it has ended, the observer having looked as often as it takes."""
    deadline = time.monotonic() + timeout
    while True:
        client.app.state.runs.look()
        run = get_run(client, run_id)
        if run["state"] not in ("queued", "running"):
            return run
        assert time.monotonic() < deadline, f"The Run did not end: {run}"
        time.sleep(0.05)


def attempt_directory(run: dict) -> Path:
    """Where the first Attempt's record is."""
    step = run["steps"][0]
    attempt = step["attempts"][0]
    return records.attempt_directory(
        run["id"], step["id"], attempt["number"], attempt["conversation_id"]
    )
