"""A Model step on a local Backend (ADR-0028): one call to Ollama's chat API, run by the
supervisor like any Attempt.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, attempt_directory, dispatched, finished, get_run
from stand_in_ollama import StandInOllama
from test_file_changing_steps import script, wait_until_called
from test_plan_hold import LOOK, hold, reporting_session
from test_projects import make_project
from test_steering import steer_request, until
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.workflows import records

STEP = """\
version: 1
projects: [mine]
steps:
  - id: label
    type: model
    prompt: |
      Label "{{ task.title }}".
    backend: local
    model: haiku
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [ready_for_agent, needs_info]}
        comment: {type: string}
"""


@pytest.fixture
def ollama(claude: Path) -> Iterator[StandInOllama]:
    """A stand-in Ollama, with the stand-in `claude` on PATH too, so that a test can see that
    nothing ran on Claude.
    """
    server = StandInOllama()
    server.start()
    server.answer(GOOD_OUTPUT)
    yield server
    server.stop()


def set_up(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, **backend: object
) -> dict:
    fields = {"name": "local", "address": ollama.address, "model": "gemma4:e4b", **backend}
    assert client.post("/api/backends", json=fields).status_code == 201
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "label", STEP)
    return make_task(client, project["id"], "Fix the thing")


def test_a_local_attempt_makes_one_call_to_the_chat_api_with_no_tools(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = set_up(client, tmp_path, workflows, ollama, context_size=8192)

    run = finished(client, dispatched(client, task["id"], "label", model="sonnet")["id"])

    assert run["state"] == "completed"
    [step] = run["steps"]
    assert step["output"] == GOOD_OUTPUT
    [call] = ollama.calls
    assert ollama.paths == ["/api/chat"]
    assert call["model"] == "gemma4:e4b"  # neither the step's `haiku` nor Dispatch's `sonnet`
    assert call["stream"] is False
    assert call["format"]["required"] == ["outcome", "comment"]
    assert call["options"] == {"temperature": 0, "num_ctx": 8192}
    assert "tools" not in call
    [message] = call["messages"]
    assert message["role"] == "user" and 'Label "Fix the thing".' in message["content"]
    assert stand_in_claude.calls(claude) == []


def only_attempt(run: dict) -> dict:
    [attempt] = run["steps"][0]["attempts"]
    return attempt


def test_the_attempt_records_its_backend_and_model_and_no_cost_or_plan_readings(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    attempt = only_attempt(run)
    assert (attempt["backend"], attempt["model"]) == ("local", "gemma4:e4b")
    assert attempt["cost_usd"] is None  # shown as "none (local)": it has a Backend
    assert attempt["plan_limits"] is None
    assert attempt["tokens"] == {"input": 120, "output": 30}
    assert attempt["limits"]["minutes"] == 30
    assert attempt["can_steer"] is False


def test_a_local_attempt_runs_under_the_supervisor_with_the_record_of_adr_0019(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    directory = attempt_directory(run)
    assert records.read_json(directory, "status.json")["steering"] is False
    assert records.read_json(directory, "outcome.json")["result"] == "succeeded"
    assert records.read_json(directory, "request.json")["no_tools"] is True
    for name in ("raw.jsonl", "events.jsonl"):
        assert (directory / name).read_text()


def failed(client: TestClient, run_id: int) -> tuple[str, str | None]:
    run = finished(client, run_id)
    assert run["state"] == "failed"
    step = run["steps"][0]
    assert only_attempt(run)["state"] == "failed"
    return step["failure_reason"], step["failure_message"]


def test_a_backend_that_does_not_answer_fails_the_step_as_such(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.stop()

    reason, _ = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "backend_not_answering"


@pytest.mark.parametrize("text", ["model 'x' not found", "not json", '{"no": "message"}'])
def test_a_backend_that_answers_with_an_error_or_no_chat_reply_is_not_answering(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, text: str
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.status, ollama.text = (404, text) if "found" in text else (200, text)

    reason, message = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "backend_not_answering"
    assert message


def test_an_answer_that_fails_the_schema_fails_the_step_as_such(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.answer({"outcome": "something_else", "comment": "?"})

    reason, _ = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "output_not_matching_schema"


def test_an_answer_that_is_not_json_fails_the_step_as_failing_the_schema(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.content = '{"outcome": "needs_in'

    reason, _ = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "output_not_matching_schema"


def test_a_prompt_that_leaves_no_room_for_the_answer_fails_without_calling_the_backend(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama, context_size=1500)
    # About 3 characters to a token: 1500 tokens are 4500 characters, and 1024 are for the answer.
    task = make_task(client, task["project_id"], "x" * 2000)

    reason, message = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "prompt_too_long"
    assert "1500" in (message or "")
    assert ollama.calls == []


def test_a_prompt_that_just_fits_is_sent(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama, context_size=1500)
    task = make_task(client, task["project_id"], "x" * 1000)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert run["state"] == "completed"
    assert len(ollama.calls) == 1


def test_the_time_limit_ends_a_backend_that_never_answers(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    write_workflow(
        workflows, "label", STEP.replace("    model: haiku\n", "    limits: {minutes: 0.02}\n")
    )
    ollama.hang = True

    reason, _ = failed(client, dispatched(client, task["id"], "label")["id"])

    assert reason == "time_limit"


def test_cancel_ends_an_attempt_waiting_for_its_backend(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.hang = True
    run = dispatched(client, task["id"], "label")
    until(lambda: ollama.calls)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    ended = finished(client, run["id"])

    assert ended["state"] == "cancelled"
    assert only_attempt(ended)["state"] == "cancelled"


def test_a_backend_removed_after_dispatch_fails_the_step_without_a_call(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    client.app.state.runs._plan_hold_percent = None
    other = make_task(client, task["project_id"], "Holds the place")
    ollama.hang = True
    first = dispatched(client, other["id"], "label")
    until(lambda: ollama.calls)
    queued = dispatched(client, task["id"], "label")
    assert queued["queued_for"] == "cap"
    assert client.delete("/api/backends/local").status_code == 204
    ollama.release()
    finished(client, first["id"])

    run = finished(client, queued["id"])

    assert run["steps"][0]["failure_reason"] == "backend_not_set"
    assert len(ollama.calls) == 1


def test_local_attempts_have_a_cap_of_their_own_that_is_one_unless_set(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    second = make_task(client, task["project_id"], "Second")
    ollama.hang = True
    first_run = dispatched(client, task["id"], "label")
    until(lambda: ollama.calls)

    waiting = dispatched(client, second["id"], "label")

    assert (first_run["state"], waiting["state"]) == ("running", "queued")
    assert get_run(client, waiting["id"])["queued_for"] == "cap"
    ollama.hang = False
    ollama.release()
    assert finished(client, first_run["id"])["state"] == "completed"
    assert finished(client, waiting["id"])["state"] == "completed"


def test_a_higher_local_cap_lets_two_local_attempts_run_at_once(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    second = make_task(client, task["project_id"], "Second")
    assert client.put("/api/backends/local-cap", json={"cap": 2}).status_code == 204
    ollama.hang = True

    runs = [dispatched(client, t["id"], "label") for t in (task, second)]
    until(lambda: len(ollama.calls) == 2)

    assert [run["state"] for run in runs] == ["running", "running"]
    ollama.hang = False
    ollama.release()
    assert [finished(client, run["id"])["state"] for run in runs] == ["completed", "completed"]


def test_a_local_attempt_does_not_use_a_place_under_the_claude_agent_step_cap(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    other = make_task(client, task["project_id"], "Claude's")
    write_workflow(workflows, "look", LOOK, projects="mine")
    ollama.hang = True
    local = dispatched(client, task["id"], "label")
    until(lambda: ollama.calls)
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )

    on_claude = dispatched(client, other["id"], "look")

    assert (local["state"], on_claude["state"]) == ("running", "running")
    assert finished(client, on_claude["id"])["state"] == "completed"
    ollama.hang = False
    ollama.release()
    assert finished(client, local["id"])["state"] == "completed"


def test_a_claude_attempt_does_not_use_a_place_under_the_local_cap(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    other = make_task(client, task["project_id"], "Claude's")
    write_workflow(workflows, "look", LOOK, projects="mine")
    gate = script(claude, tmp_path, held=True)
    on_claude = dispatched(client, other["id"], "look")
    wait_until_called(claude)

    local = dispatched(client, task["id"], "label")

    assert (on_claude["state"], local["state"]) == ("running", "running")
    assert finished(client, local["id"])["state"] == "completed"
    gate.touch()
    assert finished(client, on_claude["id"])["state"] == "completed"


def test_a_local_attempt_ignores_the_plan_limit_hold(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    reporting_session(client, session_host, {"id": task["project_id"]}, five=95)
    hold(client, 80)

    run = dispatched(client, task["id"], "label")

    assert run["state"] == "running"
    assert finished(client, run["id"])["state"] == "completed"


def test_a_local_attempt_cannot_be_resumed_in_a_session_or_steered(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    run = finished(client, dispatched(client, task["id"], "label")["id"])
    attempt = only_attempt(run)

    resumed = client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json={})
    steered = steer_request(client, run["id"], "Also this.")

    assert resumed.status_code == 409
    assert resumed.json()["reason"] == "attempt_not_resumable"
    assert steered.status_code == 409
