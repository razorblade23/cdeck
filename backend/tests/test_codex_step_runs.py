"""A Workflow whose Agent step names Codex (ADR-0030): the Run starts the step under the Codex
adapter, records the conversation id once Codex gives it, and a step that died before it has no
conversation to Resume.
"""

import time
from pathlib import Path

import stand_in_codex
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from test_codex_step_adapter import THREAD, conversation_path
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


LIMITED = FLOW.replace("    skill: tdd\n", "    skill: tdd\n    limits: {tokens: 1000}\n")


def test_a_codex_step_past_its_token_limit_fails_as_the_token_limit_with_no_cost(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [{"type": "session_meta"}]},
        grow={str(path): [stand_in_codex.token_count(n) for n in (400, 1_300, 9_000)]},
        grow_pause=0.3,
        wait_for=str(tmp_path / "never"),
        exit_code=1,
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LIMITED)
    task = make_task(client, project["id"], "Look")

    run = finished(client, dispatched(client, task["id"], "look")["id"])

    assert run["state"] == "failed"
    [step] = run["steps"]
    assert step["failure_reason"] == "token_limit"
    assert "token limit" in step["failure_message"]
    [attempt] = step["attempts"]
    assert attempt["reason"] == "token_limit"
    assert attempt["token_limit"] == 1_000
    assert attempt["limits"]["tokens"] == 1_000
    assert attempt["tokens_used"] >= 1_300
    assert attempt["cost_usd"] is None


def test_a_running_codex_attempt_shows_the_tokens_used_so_far(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [stand_in_codex.token_count(250)]},
        wait_for=str(tmp_path / "go"),
        last_message='{"ok": true}',
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")
    run = dispatched(client, task["id"], "look")

    deadline = time.monotonic() + 20
    while True:
        [attempt] = get_run(client, run["id"])["steps"][0]["attempts"]
        if attempt["tokens_used"] == 250:
            break
        assert time.monotonic() < deadline, attempt
        time.sleep(0.1)

    assert attempt["state"] == "running"
    assert attempt["token_limit"] == 2_000_000
    (tmp_path / "go").write_text("")
    finished(client, run["id"])
