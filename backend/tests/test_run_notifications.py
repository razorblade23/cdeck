"""Notifications of Runs: a Notify step, a Run that fails, and one Cancelled by something other
than you. Each is a web push whose message names the Task and the Run, so that following it can
open the Run's drawer.
"""

import json
from pathlib import Path

import stand_in_claude
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

NOTIFY = """\
version: 1
projects: [mine]
steps:
  - id: tell
    type: notify
    message: "Looked at {{ task.title }}."
"""


def sent(push_sender: FakePushSender, count: int = 1) -> list[dict]:
    wait_until(lambda: len(push_sender.sent) >= count)
    return [json.loads(payload) for _, payload in push_sender.sent]


def a_task(client: TestClient, tmp_path: Path, title: str = "Fix the thing") -> dict:
    register(client)
    return make_task(client, make_project(client, tmp_path, "mine")["id"], title)


def test_a_notify_step_sends_its_message_naming_the_task_and_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    write_workflow(workflows, "tell", NOTIFY)
    task = a_task(client, tmp_path)

    run = dispatched(client, task["id"], "tell")

    assert run["state"] == "completed"
    assert [(s["key"], s["state"]) for s in run["steps"]] == [("tell", "succeeded")]
    [message] = sent(push_sender)
    assert message == {
        "kind": "run",
        "event": "notify",
        "run_id": run["id"],
        "task_id": task["id"],
        "task_title": "Fix the thing",
        "project_name": "mine",
        "text": "Looked at Fix the thing.",
        "title": f"T-{task['id']} · Fix the thing",
        "body": "Looked at Fix the thing.\nmine",
    }


def test_a_long_notify_message_shows_as_one_cut_line(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    long = "**Backend:**\\n- `thing` " + "changed a lot of things\\n" * 200
    write_workflow(workflows, "tell", NOTIFY.replace("Looked at {{ task.title }}.", long))
    task = a_task(client, tmp_path)

    dispatched(client, task["id"], "tell")

    [message] = sent(push_sender)
    first, project = message["body"].split("\n")
    assert len(first) <= 200
    assert first.endswith("…")
    assert project == "mine"


def test_a_run_that_fails_sends_a_notification(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = a_task(client, tmp_path)
    # No structured output, which the step's `output` asks for.
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(None)])

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert run["state"] == "failed"
    [message] = sent(push_sender)
    assert message["kind"] == "run"
    assert message["event"] == "failed"
    assert message["run_id"] == run["id"]
    assert message["task_title"] == "Fix the thing"
    assert "structured output" in message["text"]


def test_a_run_that_completes_sends_nothing(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = a_task(client, tmp_path)
    answer = {"outcome": "needs_info", "comment": "?"}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(answer)])

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert run["state"] == "completed"
    assert push_sender.sent == []


def hanging(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = a_task(client, tmp_path)
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    return dispatched(client, task["id"], "triage")


def test_a_run_cancelled_by_something_other_than_you_sends_a_notification(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    run = hanging(client, tmp_path, workflows, claude)
    (attempt_directory(run) / "cancel").write_text("cdeck")

    done = finished(client, run["id"])

    assert done["state"] == "cancelled"
    [message] = sent(push_sender)
    assert (message["event"], message["run_id"]) == ("cancelled", run["id"])


def test_a_run_you_cancelled_sends_nothing(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    run = hanging(client, tmp_path, workflows, claude)
    (attempt_directory(run) / "cancel").write_text("you")

    done = finished(client, run["id"])

    assert done["state"] == "cancelled"
    assert push_sender.sent == []
