"""Resuming an Agent step's conversation in a Session once its Run has ended (ADR-0011/0013)."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from httpx2 import Response
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session
from test_file_changing_steps import LOOK as BUILD
from test_file_changing_steps import script, wait_until_called
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.session_host import ResumedConversation
from cdeck.workflows.models import Attempt, Run


def resume_attempt(client: TestClient, run: dict, **options) -> Response:
    attempt = run["steps"][0]["attempts"][0]
    return client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json=options)


def ended_run(
    client: TestClient, workflows: Path, claude: Path, tmp_path: Path
) -> tuple[dict, dict]:
    """A Task and its finished Run of one Agent step."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "Build")
    script(claude, tmp_path)
    run = dispatched(client, task["id"], "build")
    return task, finished(client, run["id"])


def test_an_ended_runs_attempt_resumes_in_a_session_and_the_task_moves_into_now(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    task, run = ended_run(client, workflows, claude, tmp_path)
    assert run["state"] == "completed"
    attempt = run["steps"][0]["attempts"][0]
    assert task["column"] != "now"

    response = resume_attempt(client, run)

    assert response.status_code == 200, response.text
    assert response.json()["column"] == "now"
    [launch] = session_host.launches
    assert launch.task_id == task["id"]
    assert launch.conversation == ResumedConversation(attempt["conversation_id"])
    assert live_ids(session_host) == [task["id"]]
    assert client.get(f"/api/tasks/{task['id']}").json()["has_conversation"] is True


def test_a_failed_run_can_be_resumed_too(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "Build")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()])  # never reports a result
    run = finished(client, dispatched(client, task["id"], "build")["id"])
    assert run["state"] == "failed"

    response = resume_attempt(client, run)

    assert response.status_code == 200, response.text
    assert len(session_host.launches) == 1


def test_it_is_refused_while_a_step_runs_and_nothing_launches(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "first")
    gate = script(claude, tmp_path, held=True)
    running = dispatched(client, task["id"], "build")
    wait_until_called(claude)

    refused = resume_attempt(client, get_run(client, running["id"]))

    assert refused.status_code == 409
    assert refused.json()["reason"] == "run_unfinished"
    assert session_host.launches == []

    gate.touch()
    done = finished(client, running["id"])
    assert resume_attempt(client, done).status_code == 200


def test_it_is_refused_for_a_run_at_a_gate_though_no_step_runs(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    _, run = ended_run(client, workflows, claude, tmp_path)
    with Session(client.app.state.engine) as db:
        stored = db.get(Run, run["id"])
        assert stored is not None
        stored.state = "at_gate"
        db.add(stored)
        db.commit()

    refused = resume_attempt(client, run)

    assert refused.status_code == 409
    assert refused.json()["reason"] == "run_unfinished"
    assert session_host.launches == []


def test_an_attempt_that_is_not_the_runs_is_not_found(
    client: TestClient, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    _, run = ended_run(client, workflows, claude, tmp_path)
    attempt = run["steps"][0]["attempts"][0]

    assert client.post(f"/api/runs/{run['id']}/attempts/999/resume", json={}).status_code == 404
    assert client.post(f"/api/runs/999/attempts/{attempt['id']}/resume", json={}).status_code == 404


def test_a_step_run_leaves_the_handoff_note_alone(
    client: TestClient, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "Build")
    noted = client.put(f"/api/tasks/{task['id']}/handoff-note", json={"text": "mine"}).json()
    assert noted["handoff_note"]["text"] == "mine"
    script(claude, tmp_path)

    finished(client, dispatched(client, task["id"], "build")["id"])

    assert client.get(f"/api/tasks/{task['id']}").json()["handoff_note"] == noted["handoff_note"]


def test_it_runs_with_the_runs_model_which_the_task_then_keeps(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    task, run = ended_run(client, workflows, claude, tmp_path)
    with Session(client.app.state.engine) as db:
        stored = db.get(Run, run["id"])
        assert stored is not None
        stored.model = "haiku"
        db.add(stored)
        db.commit()

    assert resume_attempt(client, run).status_code == 200

    assert session_host.launches[-1].model == "haiku"
    session_host.end(task["id"])
    assert client.post(f"/api/tasks/{task['id']}/resume", json={}).status_code == 200
    assert session_host.launches[-1].model == "haiku"


@pytest.mark.parametrize(
    ("run_state", "backend", "conversation_id", "can_resume"),
    [
        ("at_gate", None, "abc", False),
        ("completed", "ollama", "abc", False),
        ("completed", None, None, False),
        ("completed", None, "abc", True),
    ],
)
def test_the_run_says_for_each_attempt_whether_it_can_be_resumed(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    run_state: str,
    backend: str | None,
    conversation_id: str | None,
    can_resume: bool,
) -> None:
    _, run = ended_run(client, workflows, claude, tmp_path)
    attempt_id = run["steps"][0]["attempts"][0]["id"]
    with Session(client.app.state.engine) as db:
        stored = db.get(Run, run["id"])
        attempt = db.get(Attempt, attempt_id)
        assert stored is not None and attempt is not None
        stored.state = run_state
        attempt.backend = backend
        attempt.conversation_id = conversation_id
        db.add(stored)
        db.add(attempt)
        db.commit()

    read = get_run(client, run["id"])

    assert read["steps"][0]["attempts"][0]["can_resume"] is can_resume
    assert (resume_attempt(client, read).status_code == 200) is can_resume
