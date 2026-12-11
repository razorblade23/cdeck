"""A Workflow whose Agent step names Codex (ADR-0030): the Run starts the step under the Codex
adapter, records the conversation id once Codex gives it, and a step that died before it has no
conversation to Resume.
"""

from pathlib import Path

import stand_in_codex
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_codex_step_adapter import THREAD
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

FLOW = """\
version: 1
projects: [mine]
agent: codex
steps:
  - id: look
    type: agent
    skill: tdd
    changes_files: false
    prompt: Look at it.
    output:
      type: object
      required: [ok]
      properties:
        ok: {type: boolean}
"""


def run_flow(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")
    return finished(client, dispatched(client, task["id"], "look")["id"])


def test_a_codex_step_runs_under_its_adapter_and_records_the_conversation_codex_gave(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "completed"
    [step] = run["steps"]
    assert step["output"] == {"ok": True}
    [attempt] = step["attempts"]
    assert attempt["agent"] == "codex"
    assert attempt["conversation_id"] == THREAD
    assert attempt["tokens"] == {"input": 100, "output": 15, "cache_read": 40}
    assert attempt["cost_usd"] is None
    [call] = stand_in_codex.calls(codex)
    assert call["stdin"] == "$tdd Look at it."  # the skill's invocation is Codex's own
    assert call["argv"][0] == "exec"


def test_a_codex_step_that_died_before_its_id_has_no_conversation_to_resume(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(codex, stderr="Error: login required", exit_code=1)

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "failed"
    [attempt] = run["steps"][0]["attempts"]
    assert attempt["conversation_id"] is None
    response = client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json={})
    assert response.status_code == 409
    assert "attempt_not_resumable" in response.text
