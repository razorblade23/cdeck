"""A local Attempt that fails is followed once by an Attempt on Claude (ADR-0028, Fallback)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, dispatched, finished, get_run, models_given
from stand_in_ollama import StandInOllama
from test_file_changing_steps import script, wait_until_called
from test_local_attempts import STEP, set_up
from test_plan_hold import LOOK, hold, reporting_session
from test_steering import until
from test_tasks import make_task
from workflow_helpers import write_workflow

BAD_OUTPUT = {"outcome": "something_else", "comment": "?"}


def claude_answers(claude: Path, output: dict | None = None) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(output or GOOD_OUTPUT)]
    )


def queued(client: TestClient, run_id: int) -> None:
    """Look at the Run until it is Queued, as its fallback waits."""

    def check() -> bool:
        client.app.state.runs.look()
        return get_run(client, run_id)["state"] == "queued"

    until(check)


def attempts_of(run: dict) -> list[dict]:
    return run["steps"][0]["attempts"]


def fail_by_backend_not_answering(ollama: StandInOllama, **_: object) -> None:
    ollama.stop()


def fail_by_schema(ollama: StandInOllama, **_: object) -> None:
    ollama.answer(BAD_OUTPUT)


def fail_by_time_limit(ollama: StandInOllama, workflows: Path, **_: object) -> None:
    write_workflow(
        workflows, "label", STEP.replace("    model: haiku\n", "    limits: {minutes: 0.05}\n")
    )
    ollama.hang = True


FAILURES: list[tuple[str, Callable[..., None], str]] = [
    ("backend_not_answering", fail_by_backend_not_answering, "did not answer"),
    ("output_not_matching_schema", fail_by_schema, "does not match"),
    ("time_limit", fail_by_time_limit, "ran out of time"),
]


@pytest.mark.parametrize(("reason", "fail", "said"), FAILURES, ids=[f[0] for f in FAILURES])
def test_a_failed_local_attempt_is_followed_by_one_claude_attempt_with_a_note(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
    reason: str,
    fail: Callable[..., None],
    said: str,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    fail(ollama=ollama, workflows=workflows)
    claude_answers(claude)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert run["state"] == "completed"
    local, fallback = attempts_of(run)
    assert (local["backend"], local["state"], local["reason"]) == ("local", "failed", reason)
    assert (fallback["backend"], fallback["state"], fallback["number"]) == (None, "succeeded", 2)
    assert said in fallback["note"]
    assert local["note"] is None
    assert run["steps"][0]["output"] == GOOD_OUTPUT
    [call] = stand_in_claude.calls(claude)
    assert 'Label "Fix the thing".' in call["stdin"]
    schema = json.loads(call["argv"][call["argv"].index("--json-schema") + 1])
    assert schema["required"] == ["outcome", "comment"]
    assert fallback["note"] not in call["stdin"]


def test_a_prompt_that_is_too_long_falls_back_to_claude(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama, context_size=1500)
    task = make_task(client, task["project_id"], "x" * 2000)
    claude_answers(claude)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    local, fallback = attempts_of(run)
    assert (run["state"], local["reason"], fallback["backend"]) == (
        "completed",
        "prompt_too_long",
        None,
    )
    assert "1500" in fallback["note"]
    assert ollama.calls == []


@pytest.mark.parametrize(
    ("step_model", "dispatch_model", "expected"),
    [(None, None, "haiku"), ("opus", None, "opus"), ("opus", "sonnet", "sonnet")],
)
def test_the_fallback_model_is_the_dispatch_choice_else_the_steps_else_haiku(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
    step_model: str | None,
    dispatch_model: str | None,
    expected: str,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    model_line = f"    model: {step_model}\n" if step_model else ""
    write_workflow(workflows, "label", STEP.replace("    model: haiku\n", model_line))
    ollama.answer(BAD_OUTPUT)
    claude_answers(claude)

    run = finished(client, dispatched(client, task["id"], "label", model=dispatch_model)["id"])

    assert models_given(claude) == [expected]
    assert attempts_of(run)[1]["model"] == expected


def test_a_failed_fallback_fails_the_step_with_no_second_fallback(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.answer(BAD_OUTPUT)
    claude_answers(claude, BAD_OUTPUT)

    run = finished(client, dispatched(client, task["id"], "label")["id"])

    assert run["state"] == "failed"
    assert [(a["backend"], a["state"]) for a in attempts_of(run)] == [
        ("local", "failed"),
        (None, "failed"),
    ]
    assert run["steps"][0]["failure_reason"] == "output_not_matching_schema"
    assert len(ollama.calls) == 1
    assert len(stand_in_claude.calls(claude)) == 1


def test_a_retry_starts_on_the_local_backend_again_with_fallback_available(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.answer(BAD_OUTPUT)
    claude_answers(claude, BAD_OUTPUT)
    run = finished(client, dispatched(client, task["id"], "label")["id"])
    assert run["state"] == "failed"

    assert client.post(f"/api/runs/{run['id']}/retry", json={}).status_code == 200
    retried = finished(client, run["id"])

    assert retried["state"] == "failed"
    assert [a["backend"] for a in attempts_of(retried)] == ["local", None, "local", None]
    assert len(ollama.calls) == 2
    assert len(stand_in_claude.calls(claude)) == 2

    ollama.answer(GOOD_OUTPUT)
    assert client.post(f"/api/runs/{run['id']}/retry", json={}).status_code == 200
    again = finished(client, run["id"])
    assert again["state"] == "completed"
    assert [a["backend"] for a in attempts_of(again)] == ["local", None, "local", None, "local"]


def test_the_fallback_waits_in_the_queue_for_a_place_under_the_claude_cap(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    client.app.state.runs._read_only_step_limit = 1  # the fallback is read-only, as `look` is
    other = make_task(client, task["project_id"], "Claude's")
    write_workflow(workflows, "look", LOOK, projects="mine")
    ollama.answer(BAD_OUTPUT)
    gate = script(claude, tmp_path, held=True)
    on_claude = dispatched(client, other["id"], "look")
    wait_until_called(claude)

    run = dispatched(client, task["id"], "label")
    queued(client, run["id"])

    waiting = get_run(client, run["id"])
    assert (waiting["state"], waiting["queued_for"]) == ("queued", "read_only_cap")
    assert [a["state"] for a in attempts_of(waiting)] == ["failed"]
    gate.touch()
    assert finished(client, on_claude["id"])["state"] == "completed"
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    assert [a["backend"] for a in attempts_of(done)] == ["local", None]


def test_the_fallback_is_held_by_the_plan_limits_though_the_local_attempt_was_not(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    reporting_session(client, session_host, {"id": task["project_id"]}, five=95)
    hold(client, 80)
    ollama.answer(BAD_OUTPUT)
    claude_answers(claude)

    run = dispatched(client, task["id"], "label")
    queued(client, run["id"])

    waiting = get_run(client, run["id"])
    assert (waiting["state"], waiting["queued_for"]) == ("queued", "plan_limit")
    assert stand_in_claude.calls(claude) == []
    hold(client, None)
    assert finished(client, run["id"])["state"] == "completed"


def test_cancel_during_the_fallback_attempt_ends_the_run(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.answer(BAD_OUTPUT)
    script(claude, tmp_path, held=True)
    run = dispatched(client, task["id"], "label")
    until(lambda: (client.app.state.runs.look(), stand_in_claude.calls(claude))[1])

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    ended = finished(client, run["id"])

    assert ended["state"] == "cancelled"
    assert [(a["backend"], a["state"]) for a in attempts_of(ended)] == [
        ("local", "failed"),
        (None, "cancelled"),
    ]


def test_cancel_during_the_local_attempt_starts_no_fallback(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    ollama.hang = True
    run = dispatched(client, task["id"], "label")
    until(lambda: ollama.calls)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    ended = finished(client, run["id"])

    assert ended["state"] == "cancelled"
    assert len(attempts_of(ended)) == 1
    assert stand_in_claude.calls(claude) == []


def test_a_backend_removed_after_dispatch_fails_the_step_without_a_fallback(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    claude: Path,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    client.app.state.runs._plan_hold_percent = None
    other = make_task(client, task["project_id"], "Holds the place")
    ollama.hang = True
    first = dispatched(client, other["id"], "label")
    until(lambda: ollama.calls)
    queued = dispatched(client, task["id"], "label")
    assert client.delete("/api/backends/local").status_code == 204
    ollama.hang = False
    ollama.release()
    claude_answers(claude)
    finished(client, first["id"])

    run = finished(client, queued["id"])

    assert run["steps"][0]["failure_reason"] == "backend_not_set"
    assert attempts_of(run) == []
