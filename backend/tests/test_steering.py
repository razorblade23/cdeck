"""Steering a running Agent step (ADR-0027): the real supervisor, the Claude Code adapter and the
stand-in `claude`, over the Runs API.
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE_LOCAL,
    attempt_directory,
    dispatched,
    finished,
    get_run,
)
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.workflows import records


def until(check: Callable[[], Any], timeout: float = 20) -> Any:
    deadline = time.monotonic() + timeout
    while not (found := check()):
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.05)
    return found


def attempt_of(client: TestClient, run_id: int) -> dict:
    return get_run(client, run_id)["steps"][0]["attempts"][0]


def steer(client: TestClient, run_id: int, text: str) -> dict:
    response = client.post(f"/api/runs/{run_id}/steer", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def log(client: TestClient, run_id: int) -> list[dict]:
    attempt = attempt_of(client, run_id)
    return client.get(f"/api/runs/{run_id}/attempts/{attempt['id']}/log").json()["events"]


def started_run(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    return dispatched(client, task["id"], "triage")


def test_a_steering_message_goes_from_pending_to_delivered_only_when_claude_echoes_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    echo_now = tmp_path / "echo-now"
    leave = tmp_path / "leave"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.tool_use("Bash", {"command": "ls"})],
        steering=[
            {
                "hold_echo_until": str(echo_now),
                "lines": [stand_in_claude.result(GOOD_OUTPUT)],
            }
        ],
        linger_until=str(leave),
    )
    run = started_run(client, tmp_path, workflows)
    run_id = run["id"]
    attempt = until(lambda: (a := attempt_of(client, run_id))["can_steer"] and a)
    assert attempt["steering"] is None

    after = steer(client, run_id, "Use the existing helper")

    assert after["steps"][0]["attempts"][0]["steering"] == "pending"
    sent = until(
        lambda: [e for e in log(client, run_id) if e["kind"] == "steering_sent"],
    )
    assert [(e["text"], "at" in e, "id" in e) for e in sent] == [
        ("Use the existing helper", True, True)
    ]
    # Written to the Agent's stdin, but not echoed: still Pending.
    until(lambda: stand_in_claude.steering_received(claude))
    [received] = stand_in_claude.steering_received(claude)
    assert received["message"]["content"] == "Use the existing helper"
    assert received["uuid"] == sent[0]["id"]
    assert attempt_of(client, run_id)["steering"] == "pending"
    assert not [e for e in log(client, run_id) if e["kind"] == "steering_delivered"]

    echo_now.touch()

    until(lambda: attempt_of(client, run_id)["steering"] == "delivered")
    delivered = [e for e in log(client, run_id) if e["kind"] == "steering_delivered"]
    assert [(e["id"], e["text"]) for e in delivered] == [(sent[0]["id"], "Use the existing helper")]
    assert attempt_of(client, run_id)["can_steer"]  # the next may be sent

    leave.touch()
    done = finished(client, run_id)

    # The step kept its conversation: one Attempt, one call, and nothing but the step's own result.
    assert done["state"] == "completed"
    assert len(done["steps"][0]["attempts"]) == 1
    assert len(stand_in_claude.calls(claude)) == 1
    kinds = [e["kind"] for e in log(client, run_id)]
    assert kinds.index("steering_sent") < kinds.index("steering_delivered")
    assert kinds.index("steering_delivered") < len(kinds) - 1 - kinds[::-1].index("turn_result")


def test_the_next_steering_message_can_be_sent_once_the_previous_is_delivered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    leave = tmp_path / "leave"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init()],
        steering=[{}, {"lines": [stand_in_claude.result(GOOD_OUTPUT)]}],
        linger_until=str(leave),
    )
    run_id = started_run(client, tmp_path, workflows)["id"]
    until(lambda: attempt_of(client, run_id)["can_steer"])

    steer(client, run_id, "First")
    until(lambda: attempt_of(client, run_id)["steering"] == "delivered")
    steer(client, run_id, "Second")
    until(lambda: len(stand_in_claude.steering_received(claude)) == 2)
    until(lambda: len([e for e in log(client, run_id) if e["kind"] == "steering_delivered"]) == 2)

    leave.touch()
    finished(client, run_id)
    sent = [e["text"] for e in log(client, run_id) if e["kind"] == "steering_sent"]
    assert sent == ["First", "Second"]
    assert [m["message"]["content"] for m in stand_in_claude.steering_received(claude)] == sent


def test_the_message_is_a_file_in_the_attempts_directory_and_the_run_is_otherwise_unchanged(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init()],
        steering=[{"lines": [stand_in_claude.result(GOOD_OUTPUT)]}],
    )
    run = started_run(client, tmp_path, workflows)
    until(lambda: attempt_of(client, run["id"])["can_steer"])

    steer(client, run["id"], "Mind the schema")

    [file] = sorted(attempt_directory(run).glob("steer-*.json"))
    assert records.read_json(attempt_directory(run), file.name)["text"] == "Mind the schema"
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    assert done["steps"][0]["output"] == GOOD_OUTPUT
