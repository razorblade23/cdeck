"""A Gate step: the Run waits At a Gate, indefinitely, for the user's Answer (ADR-0016)."""

from pathlib import Path

from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatch, dispatched, get_run
from sqlmodel import Session, select
from test_projects import make_project
from test_run_notifications import sent
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task
from test_track_gate import held
from test_track_handover import triaging
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.workflows.models import Step
from cdeck.workflows.runs import Runs

GATE = """\
version: 1
projects: [mine]
steps:
  - id: ask
    type: gate
    message: "Post the brief for {{ task.title }}?"
    answers: [go, no]
  - id: which
    type: condition
    value: ask.answer
    cases:
      go:
        - id: say_go
          type: notify
          message: "Going: {{ ask.answer }} / {{ ask.note }}"
      no:
        - id: say_no
          type: notify
          message: "Not going."
    otherwise: []
"""

NOTIFY_ONLY = "version: 1\nprojects: [mine]\nsteps:\n  - {id: t, type: notify, message: hi}\n"


def answer(client: TestClient, run_id: int, text: str, note: str | None = None):
    body: dict = {"answer": text}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/runs/{run_id}/answer", json=body)


def at_a_gate(client: TestClient, tmp_path: Path, workflows: Path):
    register(client)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", GATE)
    task = make_task(client, project["id"], "Fix it")
    return project, task, dispatched(client, task["id"], "flow")


def test_a_run_reaching_a_gate_waits_there_with_its_message_and_answers(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project, task, run = at_a_gate(client, tmp_path, workflows)

    assert run["state"] == "at_gate"
    assert [(s["key"], s["state"]) for s in run["steps"]] == [("ask", "waiting")]
    assert run["gate"] == {
        "step_key": "ask",
        "message": "Post the brief for Fix it?",
        "answers": ["go", "no"],
        "effects": [{"answer": "go", "effect": None}, {"answer": "no", "effect": None}],
        "track": None,
        "workflow_name": "flow",
        "workflow_gate_count": 1,
        "delegations": [],
        "track_change": None,
        "resolutions": None,
        "findings": None,
    }
    client.app.state.runs.look()  # looking at it moves nothing on
    assert get_run(client, run["id"])["state"] == "at_gate"
    [summary] = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    assert (summary["task_id"], summary["state"]) == (task["id"], "at_gate")


def test_reaching_a_gate_sends_a_notification_that_shows_the_gates_message_and_its_answers(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)

    [message] = sent(push_sender)

    assert message["kind"] == "run"
    assert message["event"] == "gate"
    assert (message["run_id"], message["task_id"]) == (run["id"], task["id"])
    assert message["task_title"] == "Fix it"
    assert message["text"] == "Post the brief for Fix it?"
    assert message["answers"] == ["go", "no"]


def test_answering_resumes_the_run_and_later_steps_and_conditions_read_the_answer(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    sent(push_sender)

    response = answer(client, run["id"], "go", "  with care ")

    assert response.status_code == 200, response.text
    done = response.json()
    assert done["state"] == "completed"
    assert done["gate"] is None
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("ask", "succeeded"),
        ("which", "succeeded"),
        ("say_no", "skipped"),
        ("say_go", "succeeded"),
    ]
    assert done["steps"][0]["output"] == {"answer": "go", "note": "with care"}
    assert done["steps"][1]["branch"] == "go"
    assert sent(push_sender, 2)[1]["text"] == "Going: go / with care"


def test_an_answer_without_a_note_gives_an_empty_note_and_takes_the_other_branch(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)

    done = answer(client, run["id"], "no").json()

    assert done["steps"][0]["output"] == {"answer": "no", "note": ""}
    assert [(s["key"], s["state"]) for s in done["steps"]][2:] == [
        ("say_go", "skipped"),
        ("say_no", "succeeded"),
    ]


def test_an_answer_the_gate_does_not_offer_is_refused_and_the_run_keeps_waiting(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)

    response = answer(client, run["id"], "maybe")

    assert (response.status_code, response.json()["reason"]) == (422, "answer_not_offered")
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_answer_is_final(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    assert answer(client, run["id"], "no").status_code == 200

    again = answer(client, run["id"], "go")

    assert (again.status_code, again.json()["reason"]) == (409, "run_not_at_gate")
    assert get_run(client, run["id"])["steps"][0]["output"]["answer"] == "no"


def test_a_task_with_an_unanswered_gate_takes_no_other_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task, _ = at_a_gate(client, tmp_path, workflows)

    response = dispatch(client, task["id"], "flow")

    assert (response.status_code, response.json()["reason"]) == (409, "run_unfinished")


def test_a_run_at_a_gate_survives_a_restart_and_is_answered_through_a_fresh_runs(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    state = client.app.state
    restarted = Runs(
        state.engine, state.step_adapter, state.git, lambda: None, read_paths=state.read_paths
    )
    restarted.look()  # what the observer does when cdeck is back up

    with Session(state.engine) as db:
        restarted.answer(db, run["id"], "go", "after the restart")

    done = get_run(client, run["id"])
    assert done["state"] == "completed"
    assert done["steps"][0]["output"] == {"answer": "go", "note": "after the restart"}


def test_answering_a_run_that_does_not_exist_or_is_not_at_a_gate_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "tell", NOTIFY_ONLY)
    run = dispatched(client, make_task(client, project["id"])["id"], "tell")

    assert answer(client, 999, "go").status_code == 404
    assert answer(client, run["id"], "go").json()["reason"] == "run_not_at_gate"


def linked_run(client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path) -> dict:
    github.open_issue(REPO, 1, "issue 1", "the body")
    project = make_synced_project(client, tmp_path, "mine")
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(workflows, "flow", GATE)
    return dispatched(client, task["id"], "flow", approved_text("issue 1", "the body"))


def test_the_gate_says_if_the_issue_changed_and_that_does_not_block_the_answer(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    run = linked_run(client, github, tmp_path, workflows)
    url = f"/api/runs/{run['id']}/text-change"

    assert client.get(url).json() == {"changed": False}
    github.comment(REPO, 1, "Actually, do something else.")
    assert client.get(url).json() == {"changed": True}
    assert answer(client, run["id"], "go").json()["state"] == "completed"


def test_an_edited_issue_title_or_body_counts_as_changed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    run = linked_run(client, github, tmp_path, workflows)
    github.edit_issue(REPO, 1, body="rewritten")

    assert client.get(f"/api/runs/{run['id']}/text-change").json() == {"changed": True}


def test_an_unreadable_issue_is_unknown(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    run = linked_run(client, github, tmp_path, workflows)
    github.failure = "boom"

    assert client.get(f"/api/runs/{run['id']}/text-change").json() == {"changed": None}


def test_a_local_task_has_changed_when_its_text_or_notes_differ_from_the_runs_copy(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)
    assert client.get(f"/api/runs/{run['id']}/text-change").json() == {"changed": False}

    client.post(f"/api/tasks/{task['id']}/notes", json={"text": "later"})

    assert client.get(f"/api/runs/{run['id']}/text-change").json() == {"changed": True}


def test_a_gate_step_with_its_own_definition_is_shown_and_answered_without_a_file_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    """A Gate that cdeck writes itself (the Track Gate on a move) is in no file's copy."""
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    gate = get_run(client, run["id"])["gate"]
    assert gate["step_key"] not in {o["key"] for o in run["outline"]}
    assert gate["answers"] == ["go", "no"]
    assert gate["delegations"] == []
    assert gate["track_change"]["to_track"] == "large"
    assert answer(client, run["id"], "approve").status_code == 422  # not one of its answers

    assert answer(client, run["id"], "go", "ok").status_code == 200
    gate_step = next(s for s in get_run(client, run["id"])["steps"] if s["key"] == gate["step_key"])
    assert (gate_step["state"], gate_step["output"]) == (
        "succeeded",
        {"answer": "go", "note": "ok"},
    )


def test_a_gate_step_records_its_definition_from_the_runs_file_copy(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run["id"])).one()
        assert step.definition == {
            "id": "ask",
            "type": "gate",
            "message": "Post the brief for {{ task.title }}?",
            "answers": ["go", "no"],
        }


def answer_expecting(client: TestClient, run_id: int, text: str, step: int, headers=None):
    return client.post(
        f"/api/runs/{run_id}/answer",
        json={"answer": text, "expected_step": step},
        headers=headers or {},
    )


def test_an_answer_naming_the_gates_step_answers_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)

    response = answer_expecting(client, run["id"], "no", run["steps"][0]["id"])

    assert response.status_code == 200
    assert get_run(client, run["id"])["steps"][0]["output"]["answer"] == "no"


def test_an_answer_naming_another_step_is_refused_and_changes_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)

    response = answer_expecting(client, run["id"], "no", run["steps"][0]["id"] + 100)

    assert (response.status_code, response.json()["reason"]) == (409, "gate_moved_on")
    after = get_run(client, run["id"])
    assert (after["state"], after["steps"][0]["state"]) == ("at_gate", "waiting")
    assert after["steps"][0]["output"] is None


def test_an_answer_naming_a_step_for_a_run_not_at_a_gate_is_run_not_at_gate(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    assert answer(client, run["id"], "go").status_code == 200

    response = answer_expecting(client, run["id"], "go", run["steps"][0]["id"])

    assert response.json()["reason"] == "run_not_at_gate"


def test_an_agent_is_refused_with_or_without_the_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = at_a_gate(client, tmp_path, workflows)
    agent = {"X-Cdeck-Author": "agent"}

    assert (
        answer_expecting(client, run["id"], "go", run["steps"][0]["id"], agent).status_code == 403
    )
    plain = client.post(f"/api/runs/{run['id']}/answer", json={"answer": "go"}, headers=agent)
    assert plain.status_code == 403
    assert get_run(client, run["id"])["state"] == "at_gate"
