"""Notifications of Runs: a Notify step, a Run that fails, and one Cancelled by something other
than you. Each is a web push whose message names the Task and the Run, so that following it can
open the Run's drawer.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.workflows.rendering import RenderError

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


def test_a_login_that_did_not_work_is_said_on_the_step_and_in_the_notification(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = a_task(client, tmp_path)
    own = "Failed to authenticate: OAuth session expired and could not be refreshed"
    result = stand_in_claude.result(None, is_error=True, result=own)
    error = {"type": "assistant", "error": "authentication_failed", "message": {"content": []}}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), error, result], exit_code=1)

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    told = (
        "The Agent's login did not work. Log in again in a Terminal on cdeck's machine "
        f"(a New session in cdeck will do), then Retry. {own}"
    )
    [step] = run["steps"]
    assert (step["failure_reason"], step["failure_message"]) == ("login_failed", told)
    [message] = sent(push_sender)
    assert (message["event"], message["text"]) == ("failed", told)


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


# --- A Gate's Notification (ADR-0051) ---------------------------------------------------------

GATE = """\
version: 1
projects: [mine]
steps:
  - id: ask
    type: gate
    message: "Post the brief for {{ task.title }}?"
    answers: [go, no]
"""
FALLBACK = "Waiting at a Gate for your Answer."


def gate_message(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender, gate: str
) -> tuple[dict, dict]:
    write_workflow(workflows, "flow", gate)
    task = a_task(client, tmp_path)
    run = dispatched(client, task["id"], "flow")
    [message] = sent(push_sender)
    return run, message


def test_a_gate_with_two_answers_shows_its_message_and_carries_its_answers(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run, message = gate_message(client, tmp_path, workflows, push_sender, GATE)

    assert message["step_id"] == run["steps"][0]["id"]
    assert message["answers"] == ["go", "no"]
    assert message["text"] == "Post the brief for Fix the thing?"
    assert message["body"] == "Post the brief for Fix the thing?\nmine"


def test_a_long_gate_message_is_one_line_cut_to_200_characters(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    long = "word \\n" * 100
    _, message = gate_message(
        client,
        tmp_path,
        workflows,
        push_sender,
        GATE.replace("Post the brief for {{ task.title }}?", long),
    )

    first, project = message["body"].split("\n")
    assert len(first) <= 200 and first.endswith("…") and project == "mine"
    assert len(message["text"]) <= 200
    assert "\n" not in message["text"]


def test_a_gate_whose_message_cannot_be_filled_in_shows_the_fallback_and_keeps_its_answers(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    push_sender: FakePushSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def cannot(*_: object) -> str:
        raise RenderError("no value")

    monkeypatch.setattr("cdeck.workflows.runs.gate_message", cannot)

    _, message = gate_message(client, tmp_path, workflows, push_sender, GATE)

    assert message["text"] == FALLBACK
    assert message["answers"] == ["go", "no"]


def test_a_gate_whose_message_fills_in_to_nothing_shows_the_fallback_and_keeps_its_answers(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run, message = gate_message(
        client,
        tmp_path,
        workflows,
        push_sender,
        GATE.replace('"Post the brief for {{ task.title }}?"', '" \\n "'),
    )

    assert message["text"] == FALLBACK
    assert message["answers"] == ["go", "no"]
    assert message["step_id"] == run["steps"][0]["id"]


def test_a_gate_with_other_than_two_answers_is_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, message = gate_message(
        client, tmp_path, workflows, push_sender, GATE.replace("[go, no]", "[go, no, maybe]")
    )

    assert "step_id" not in message and "answers" not in message
    assert message["body"] == f"{FALLBACK}\nmine"


def test_a_gate_with_one_answer_is_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, message = gate_message(
        client, tmp_path, workflows, push_sender, GATE.replace("[go, no]", "[done]")
    )

    assert "step_id" not in message and "answers" not in message
    assert message["text"] == FALLBACK


def test_which_gates_offer_their_answers_as_buttons() -> None:
    from cdeck.workflows.branch_merging import resolving
    from cdeck.workflows.delegating import notification_answers
    from cdeck.workflows.models import Run, Step
    from cdeck.workflows.run_lookup import TRACK_GATE_KEY

    def run_with(*steps: dict) -> Run:
        return Run(task_id=1, workflow={"steps": list(steps)})  # type: ignore[call-arg]

    gate = {"id": "ok", "type": "gate", "message": "m", "answers": ["go", "no"]}
    delegate = {"id": "hand", "type": "delegate", "approved_by": "ok"}
    step = Step(run_id=1, key="ok", type="gate")  # type: ignore[call-arg]

    assert notification_answers(run_with(gate), step, gate) == ["go", "no"]
    assert notification_answers(run_with(gate, delegate), step, gate) is None
    objects = {**gate, "answers": [{"answer": "go"}, {"answer": "no", "does": "x"}]}
    assert notification_answers(run_with(objects), step, objects) == ["go", "no"]
    # One that overrules findings shows them, and a button would answer without them.
    for does in ("rejected", "deferred"):
        overrules = {**gate, "answers": [{"answer": "go", "findings": does}, "no"]}
        assert notification_answers(run_with(overrules), step, overrules) is None
    for key in (TRACK_GATE_KEY, resolving.gate_key("merge")):
        cdecks = Step(run_id=1, key=key, type="gate")  # type: ignore[call-arg]
        assert notification_answers(run_with(gate), cdecks, gate) is None
