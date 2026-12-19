"""Settled messages: what a Run's Notification asked of you is done, so every enabled browser is
told to close it, and shows nothing in its place. They go on the Run's own topic, after the
Notification they close, and never close a newer one.
"""

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import GOOD_OUTPUT, attempt_directory, dispatched, finished, get_run
from sqlmodel import Session
from test_asking import ASKS, asking_run, reply, returns
from test_extending import extend_request
from test_failure_retry import failed_run, retry
from test_gate_steps import answer
from test_projects import make_project
from test_run_cancelling import hanging_run, wait_for_supervisor_to_end
from test_run_notifications import hanging, sent
from test_steering import attempt_of, steerable_run, until
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.workflows.models import Attempt

GATE = """\
version: 1
projects: [mine]
steps:
  - id: ask
    type: gate
    message: "Go on?"
    answers: [go, no]
"""
TWO_GATES = GATE + '  - id: again\n    type: gate\n    message: "Again?"\n    answers: [go, no]\n'
SETTLED_KEYS = {"kind", "event", "run_id", "task_id"}


def at_gate(client: TestClient, tmp_path: Path, workflows: Path, text: str = GATE) -> dict:
    register(client)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    return dispatched(client, make_task(client, project["id"], "Fix it")["id"], "flow")


def test_answering_a_gate_settles_its_notification_on_the_runs_topic(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run = at_gate(client, tmp_path, workflows)
    assert answer(client, run["id"], "go").status_code == 200

    messages = sent(push_sender, 2)

    assert [m["event"] for m in messages] == ["gate", "settled"]
    assert set(messages[1]) == SETTLED_KEYS
    assert push_sender.topics == [f"runs{run['id']:012}"] * 2


def test_the_settled_message_is_dropped_when_the_commit_sends_a_newer_one_for_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run = at_gate(client, tmp_path, workflows, TWO_GATES)
    answer(client, run["id"], "go")

    messages = sent(push_sender, 2)

    assert [m["event"] for m in messages] == ["gate", "gate"]
    assert len(push_sender.sent) == 2


def test_cancelling_a_run_at_a_gate_settles(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run = at_gate(client, tmp_path, workflows)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    assert [m["event"] for m in sent(push_sender, 2)] == ["gate", "settled"]


def test_cancelling_a_run_that_is_running_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    run = hanging(client, tmp_path, workflows, claude)
    register(client)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    finished(client, run["id"])

    messages = sent(push_sender, 1)
    assert [m["event"] for m in messages] == ["settled"]
    assert len(push_sender.sent) == 1


def test_answering_the_questions_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, GOOD_OUTPUT)

    assert reply(client, run, "answer", "Version 2.").status_code == 200

    assert [m["event"] for m in sent(push_sender, 2)][:2] == ["asking", "settled"]


def test_carrying_on_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    text = ASKS.split("  - id: tell")[0]
    _, _, run = asking_run(client, tmp_path, workflows, claude, text)

    assert reply(client, run, "carry_on").status_code == 200

    assert [m["event"] for m in sent(push_sender, 2)] == ["asking", "settled"]


def test_cancelling_a_run_while_it_is_asking_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    messages = sent(push_sender, 2)
    assert [m["event"] for m in messages] == ["asking", "settled"]
    assert set(messages[1]) == SETTLED_KEYS
    assert push_sender.topics == [f"runs{run['id']:012}"] * 2


def test_retrying_a_failed_run_settles_its_failure(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    done = failed_run(client, tmp_path, workflows, claude)
    assert retry(client, done["id"]).status_code == 200

    assert [m["event"] for m in sent(push_sender, 2)][:2] == ["failed", "settled"]


def near_its_limit(client: TestClient, push_sender: FakePushSender, run: dict) -> dict:
    attempt = attempt_of(client, run["id"])
    with Session(client.app.state.engine) as db:
        row = db.get(Attempt, attempt["id"])
        row.started_at = datetime.now(UTC) - timedelta(minutes=attempt["limits"]["minutes"] - 5)
        db.add(row)
        db.commit()

    def notified() -> bool:
        client.app.state.runs.look()
        return len(push_sender.sent) >= 1

    until(notified)
    return attempt


def test_extending_a_notified_attempt_out_of_range_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    run = steerable_run(client, tmp_path, workflows, claude)
    near_its_limit(client, push_sender, run)

    assert extend_request(client, run["id"], 60).status_code == 200

    messages = sent(push_sender, 2)
    assert [m["event"] for m in messages] == ["time_limit", "settled"]
    assert set(messages[1]) == SETTLED_KEYS


def test_extending_an_attempt_that_was_never_notified_sends_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    run = steerable_run(client, tmp_path, workflows, claude)

    assert extend_request(client, run["id"], 10).status_code == 200

    assert push_sender.sent == []


def test_the_end_of_a_notified_attempt_settles(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    run = steerable_run(client, tmp_path, workflows, claude)
    near_its_limit(client, push_sender, run)
    (attempt_directory(get_run(client, run["id"])) / "cancel").write_text("you")

    finished(client, run["id"])

    wait_until(lambda: len(push_sender.sent) >= 2)
    assert [json.loads(p)["event"] for _, p in push_sender.sent] == ["time_limit", "settled"]


def test_the_end_of_an_attempt_that_was_never_notified_settles_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    run = steerable_run(client, tmp_path, workflows, claude)
    (attempt_directory(get_run(client, run["id"])) / "cancel").write_text("you")

    finished(client, run["id"])
    time.sleep(0.3)

    assert "settled" not in [json.loads(p)["event"] for _, p in push_sender.sent]


def test_retrying_a_run_cancelled_by_something_else_settles_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task, run = hanging_run(client, tmp_path, workflows, claude)
    moved(client, task["id"], "done")
    assert [m["event"] for m in sent(push_sender)] == ["cancelled"]
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()
    moved(client, task["id"], "now")

    assert retry(client, run["id"]).status_code == 200
    time.sleep(0.3)

    assert "settled" not in [json.loads(p)["event"] for _, p in push_sender.sent]
