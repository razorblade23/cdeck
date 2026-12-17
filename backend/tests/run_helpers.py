"""Dispatching Runs and waiting for them, for the tests of Agent steps."""

import time
from pathlib import Path

import stand_in_claude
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


def local_approval(client: TestClient, task_id: int, workflow_id: str) -> dict | None:
    """What cdeck's pages send for a Local Task: the text its Dispatch sheet shows. None for a
    Linked Task, whose text a test approves itself, and for a Workflow with no sheet.
    """
    if client.get(f"/api/tasks/{task_id}").json().get("issue_number") is not None:
        return None
    sheet = client.get(f"/api/tasks/{task_id}/workflows/{workflow_id}/sheet")
    return sheet.json()["approved"] if sheet.status_code == 200 else None


def run_approval(client: TestClient, run_id: int) -> dict | None:
    """The same for Retry and Accept of a Run on a Local Task."""
    run = client.get(f"/api/runs/{run_id}")
    if run.status_code != 200 or run.json()["issue_number"] is not None:
        return None
    return client.get(f"/api/runs/{run_id}/text").json()


def retry_run(client: TestClient, run_id: int, body: dict | None = None) -> Response:
    """Retry as cdeck's pages do: with the text of a Local Task, which they always send."""
    body = dict(body or {})
    if "approved" not in body and (approved := run_approval(client, run_id)) is not None:
        body["approved"] = approved
    return client.post(f"/api/runs/{run_id}/retry", json=body)


def dispatch(
    client: TestClient,
    task_id: int,
    workflow_id: str,
    approved: dict | None = None,
    model: str | None = None,
    model_agent: str | None = None,
) -> Response:
    body: dict = {"workflow_id": workflow_id}
    if approved is None:
        approved = local_approval(client, task_id, workflow_id)
    if approved is not None:
        body["approved"] = approved
    if model is not None:
        body["model"] = model
    if model_agent is not None:
        body["model_agent"] = model_agent
    return client.post(f"/api/tasks/{task_id}/runs", json=body)


def dispatched(
    client: TestClient,
    task_id: int,
    workflow_id: str,
    approved: dict | None = None,
    model: str | None = None,
    model_agent: str | None = None,
) -> dict:
    response = dispatch(client, task_id, workflow_id, approved, model, model_agent)
    assert response.status_code == 201, response.text
    return response.json()


def models_given(claude: Path) -> list[str | None]:
    """The `--model` each call of the stand-in Agent was given, in order, or None for none."""
    argvs = [call["argv"] for call in stand_in_claude.calls(claude)]
    return [argv[argv.index("--model") + 1] if "--model" in argv else None for argv in argvs]


def approved_text(
    title: str, body: str = "", comments: list[dict] | None = None, notes: list[dict] | None = None
) -> dict:
    return {"title": title, "body": body, "comments": comments or [], "notes": notes or []}


def get_run(client: TestClient, run_id: int) -> dict:
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code == 200, response.text
    return response.json()


def wait_for_calls(claude: Path, count: int) -> None:
    """Wait until the stand-in Agent has been called this often. A Step runs before its Agent does,
    and one cancelled in between never calls it: the next Agent then plays its part of a `sequence`.
    """
    deadline = time.monotonic() + STEP_ENDS_WITHIN
    while (made := len(stand_in_claude.calls(claude))) < count:
        assert time.monotonic() < deadline, f"The Agent was called {made} times, not {count}."
        time.sleep(0.02)


# Longer than the 30 s that an Agent told to end has before it is sent SIGTERM. Python loses a
# SIGINT that comes at a certain moment of its start, and a stand-in Agent then takes all of them.
STEP_ENDS_WITHIN = 60.0


def finished(client: TestClient, run_id: int, timeout: float = STEP_ENDS_WITHIN) -> dict:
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
