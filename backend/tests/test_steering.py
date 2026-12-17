"""Steering a running Agent step (ADR-0027): the real supervisor, the Claude Code adapter and the
stand-in `claude`, over the Runs API.
"""

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
import stand_in_claude
import test_asking
from fastapi.testclient import TestClient
from run_helpers import (
    GOOD_OUTPUT,
    STEP_ENDS_WITHIN,
    TRIAGE_LOCAL,
    attempt_directory,
    dispatched,
    finished,
    get_run,
)
from sqlmodel import Session
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.workflows import records
from cdeck.workflows.models import Run


def until(check: Callable[[], Any], timeout: float = STEP_ENDS_WITHIN) -> Any:
    deadline = time.monotonic() + timeout
    while not (found := check()):
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.05)
    return found


def attempt_of(client: TestClient, run_id: int) -> dict:
    return get_run(client, run_id)["steps"][0]["attempts"][0]


def steer_request(client: TestClient, run_id: int, text: str, attempt_id: int | None = None) -> Any:
    """Post a Steering message to the Attempt the drawer would name: the first, unless told."""
    if attempt_id is None:
        attempt_id = attempt_of(client, run_id)["id"]
    return client.post(f"/api/runs/{run_id}/steer", json={"text": text, "attempt_id": attempt_id})


def steer(client: TestClient, run_id: int, text: str) -> dict:
    response = steer_request(client, run_id, text)
    assert response.status_code == 200, response.text
    return response.json()


def log(client: TestClient, run_id: int) -> list[dict]:
    attempt = attempt_of(client, run_id)
    return client.get(f"/api/runs/{run_id}/attempts/{attempt['id']}/log").json()["events"]


def texts_sent(client: TestClient, run_id: int) -> list[str]:
    return [e["text"] for e in log(client, run_id) if e["kind"] == "steering_sent"]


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


def test_a_message_that_arrives_as_a_turn_ends_starts_another_whose_output_replaces_the_first(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    echo_now = tmp_path / "echo-now"
    first = {"outcome": "needs_info", "comment": "Old"}
    second = {"outcome": "needs_info", "comment": "New"}
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init()],
        steering=[
            {
                "lines_before_echo": [
                    stand_in_claude.result(first, num_turns=2, total_cost_usd=0.01)
                ],
                "hold_echo_until": str(echo_now),
                "lines": [stand_in_claude.result(second, num_turns=3, total_cost_usd=0.03)],
            }
        ],
    )
    run = started_run(client, tmp_path, workflows)
    until(lambda: attempt_of(client, run["id"])["can_steer"])
    steer(client, run["id"], "Mind the comment")
    # The first turn's result is printed, but a message awaits its echo: stdin stays open.
    until(lambda: [e for e in log(client, run["id"]) if e["kind"] == "turn_result"])
    echo_now.touch()

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert done["steps"][0]["output"] == second
    attempt = done["steps"][0]["attempts"][0]
    assert (attempt["steering"], attempt["can_steer"]) == ("delivered", False)
    facts = records.read_json(attempt_directory(run), "outcome.json")["facts"]
    assert (facts["turns"], facts["cost_usd"]) == (5, 0.03)


def test_a_message_that_comes_after_the_result_is_not_delivered_and_starts_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    leave = tmp_path / "leave"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
        linger_until=str(leave),
    )
    run = started_run(client, tmp_path, workflows)
    # Claude Code has its result and closes stdin there; the stand-in lingers, so the Attempt runs.
    until(lambda: [e for e in log(client, run["id"]) if e["kind"] == "turn_result"])
    records.write_steering(attempt_directory(run), "late", "Too late")
    until(lambda: [e for e in log(client, run["id"]) if e["kind"] == "steering_not_delivered"])

    assert attempt_of(client, run["id"])["steering"] == "not_delivered"
    leave.touch()
    done = finished(client, run["id"])

    # It never starts a Retry or anything else: the step simply completed.
    assert done["state"] == "completed"
    assert len(done["steps"][0]["attempts"]) == 1
    assert len(stand_in_claude.calls(claude)) == 1
    ended = done["steps"][0]["attempts"][0]
    assert (ended["steering"], ended["can_steer"]) == ("not_delivered", False)
    again = steer_request(client, run["id"], "Again")
    assert again.status_code == 409


# --- Refusals: a message that can't or mustn't be taken writes no file and records nothing -------


def refused(client: TestClient, run: dict, text: str, reason: str, status: int = 409) -> None:
    before = log(client, run["id"])
    response = steer_request(client, run["id"], text)
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason
    assert response.json()["message"]
    assert not list(attempt_directory(run).glob("steer-*"))
    assert log(client, run["id"]) == before


def steerable_run(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init()],
        steering=[{"hold_echo_until": str(tmp_path / "echo-never")}],
        linger_until=str(tmp_path / "leave"),
    )
    run = started_run(client, tmp_path, workflows)
    until(lambda: attempt_of(client, run["id"])["can_steer"])
    until(lambda: log(client, run["id"]))  # that the Agent started, which is logged a bit later
    return get_run(client, run["id"])


@pytest.mark.parametrize(
    ("run_state", "reason"),
    [
        ("queued", "run_queued"),
        ("asking", "run_asking"),
        ("at_gate", "run_at_gate"),
        ("at_join", "run_at_join"),
    ],
)
def test_a_run_that_is_not_running_refuses_a_steering_message(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, run_state: str, reason: str
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    with Session(client.app.state.engine) as db:
        row = db.get(Run, run["id"])
        row.state = run_state
        db.add(row)
        db.commit()

    refused(client, run, "Hello", reason)


def test_a_step_that_is_stopping_refuses_a_steering_message(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    (attempt_directory(run) / "cancel").write_text("user")

    refused(client, run, "Hello", "step_stopping")


def test_a_second_message_is_refused_while_the_first_is_pending(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    steer(client, run["id"], "First")
    until(lambda: attempt_of(client, run["id"])["steering"] == "pending")

    response = steer_request(client, run["id"], "Second")

    assert response.status_code == 409
    assert response.json()["reason"] == "steering_pending"
    assert len(list(attempt_directory(run).glob("steer-*.json"))) == 1
    # Logged by the supervisor, a process of its own, once it has taken the message up.
    assert until(lambda: texts_sent(client, run["id"])) == ["First"]


def test_an_attempt_of_an_older_supervisor_cannot_be_steered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    directory = attempt_directory(run)
    status = records.read_json(directory, "status.json")
    status.pop("steering")
    (directory / "status.json").write_text(json.dumps(status))

    assert attempt_of(client, run["id"])["can_steer"] is False
    refused(client, run, "Hello", "steering_unsupported")


@pytest.mark.parametrize("text", ["", "   \n"])
def test_an_empty_message_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, text: str
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)

    refused(client, run, text, "steering_empty", status=422)


def test_a_message_over_the_cap_is_refused_and_one_at_the_cap_is_taken(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)

    refused(client, run, "x" * (records.STEERING_LIMIT + 1), "steering_too_long", status=422)

    steer(client, run["id"], "x" * records.STEERING_LIMIT)


def test_a_run_with_no_running_step_refuses_a_steering_message(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    run = started_run(client, tmp_path, workflows)
    finished(client, run["id"])

    response = steer_request(client, run["id"], "Late")

    assert response.status_code == 409
    assert response.json()["reason"] == "not_steerable"


def test_a_message_naming_another_attempt_than_the_running_one_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    running = attempt_of(client, run["id"])["id"]

    response = steer_request(client, run["id"], "Hello", attempt_id=running + 1000)

    assert response.status_code == 409
    assert response.json()["reason"] == "attempt_superseded"
    assert not list(attempt_directory(run).glob("steer-*"))


def test_a_steering_message_tells_open_pages_of_the_change(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    told: list[int] = []
    monkeypatch.setattr(client.app.state.runs, "_changed", lambda: told.append(1))

    steer(client, run["id"], "Hello")

    assert told == [1]


def test_messages_sent_at_once_to_one_attempt_write_one_file_and_the_rest_are_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    attempt_id = attempt_of(client, run["id"])["id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(
            pool.map(
                lambda n: steer_request(client, run["id"], f"Message {n}", attempt_id),
                range(8),
            )
        )

    assert sorted(r.status_code for r in responses) == [200] + [409] * 7
    assert {r.json()["reason"] for r in responses if r.status_code == 409} == {"steering_pending"}
    assert len(list(attempt_directory(run).glob("steer-*.json"))) == 1


# --- Later Attempts carry Steering messages over (ADR-0027) -----------------------------------


def steered_asking_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> tuple[dict, str]:
    """A Run whose first Attempt took one Steering message, was sent another that it ended
    without reading, and is now Asking. Returns the Run and the Attempt's prompt.
    """
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.tool_use("Bash", {"command": "ls"})],
        steering=[{"lines": [stand_in_claude.result(GOOD_OUTPUT)]}],
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", test_asking.ASKS, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    run_id = dispatched(client, task["id"], "triage")["id"]
    until(lambda: attempt_of(client, run_id)["can_steer"])
    steer(client, run_id, "Use the existing helper")
    until(lambda: attempt_of(client, run_id)["steering"] == "delivered")
    run = finished(client, run_id)
    assert run["state"] == "asking"
    time.sleep(0.01)  # a later modification time than the first message's
    records.write_steering(attempt_directory(run), "late", "Mind the docs too")
    return run, stand_in_claude.calls(claude)[0]["stdin"]


def test_an_answer_gives_the_next_attempt_the_earlier_steering_messages_after_the_rounds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, first = steered_asking_run(client, tmp_path, workflows, claude)
    test_asking.returns(claude, test_asking.SETTLED)

    test_asking.answered(client, run, "Version 2.")

    prompt = stand_in_claude.calls(claude)[-1]["stdin"]
    assert "Use the existing helper" not in first
    texts = ("Version 2.", "Use the existing helper", "Mind the docs too")
    positions = [prompt.index(text) for text in texts]
    assert positions == sorted(positions)
    assert "not delivered" not in prompt[positions[1] - 40 : positions[1]]
    assert "delivered" in prompt[positions[1] - 40 : positions[1]]
    assert "not delivered" in prompt[positions[2] - 40 : positions[2]]


def test_a_retry_gives_the_next_attempt_the_earlier_steering_messages(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, _ = steered_asking_run(client, tmp_path, workflows, claude)
    test_asking.fails(claude)
    failed = test_asking.answered(client, run, "Version 2.")
    assert failed["state"] == "failed"
    test_asking.returns(claude, test_asking.SETTLED)

    test_asking.retried(client, failed)

    prompt = stand_in_claude.calls(claude)[-1]["stdin"]
    assert prompt.index("Version 2.") < prompt.index("Use the existing helper")
    assert prompt.index("Use the existing helper") < prompt.index("Mind the docs too")


def test_a_step_with_no_steering_messages_has_the_prompt_it_always_had(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = test_asking.asking_run(client, tmp_path, workflows, claude)
    test_asking.returns(claude, test_asking.SETTLED)

    test_asking.answered(client, run, "Version 2.")

    prompt = stand_in_claude.calls(claude)[-1]["stdin"]
    assert "Steering" not in prompt
    assert prompt.endswith("Version 2.")
