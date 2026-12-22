"""Cancelling a Run, and what cancels one or refuses a change while it is unfinished."""

import json
import time
from pathlib import Path

import stand_in_claude
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from run_helpers import (
    STEP_ENDS_WITHIN,
    TRIAGE,
    TRIAGE_LOCAL,
    approved_text,
    attempt_directory,
    dispatch,
    dispatched,
    get_run,
)
from sqlmodel import Session, select
from test_gate_steps import at_a_gate
from test_projects import make_project
from test_run_notifications import sent
from test_stopping_steps import running, running_approved, stopping_of
from test_sync import REPO, make_synced_project, sync
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.workflows import records
from cdeck.workflows.models import Attempt, Step


def hanging_run(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> tuple:
    """A Project, a Task and its Run, whose Agent step goes on until it is ended."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    return project, task, dispatched(client, task["id"], "triage")


def wait_for_supervisor_to_end(client: TestClient) -> None:
    with Session(client.app.state.engine) as db:
        attempts = list(db.exec(select(Attempt)))
    deadline = time.monotonic() + STEP_ENDS_WITHIN
    for attempt in attempts:
        while records.supervisor_alive(attempt.supervisor_pid, Path(attempt.directory)):
            assert time.monotonic() < deadline, "The supervisor did not end."
            time.sleep(0.05)


def test_cancelling_a_run_ends_it_and_its_step_and_says_the_user_did(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = hanging_run(client, tmp_path, workflows, claude)
    assert run["cancelled_by"] is None

    response = client.post(f"/api/runs/{run['id']}/cancel")

    assert response.status_code == 200, response.text
    cancelled = response.json()
    assert (cancelled["state"], cancelled["cancelled_by"]) == ("cancelled", "user")
    assert cancelled["finished_at"] is not None
    [step] = cancelled["steps"]
    assert step["state"] == "cancelled"
    assert step["attempts"][0]["state"] == "cancelled"
    assert (attempt_directory(run) / "cancel").exists()  # which stops the supervisor
    assert client.get(f"/api/tasks/{task['id']}").json()["has_unfinished_run"] is False


def test_a_cancelled_run_stays_cancelled_when_its_step_has_ended_and_the_observer_looks(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = hanging_run(client, tmp_path, workflows, claude)
    client.post(f"/api/runs/{run['id']}/cancel")
    wait_for_supervisor_to_end(client)

    client.app.state.runs.look()

    after = get_run(client, run["id"])
    assert (after["state"], after["steps"][0]["state"]) == ("cancelled", "cancelled")


def test_a_run_that_has_ended_cannot_be_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = hanging_run(client, tmp_path, workflows, claude)
    client.post(f"/api/runs/{run['id']}/cancel")

    again = client.post(f"/api/runs/{run['id']}/cancel")

    assert again.status_code == 409
    assert again.json()["reason"] == "run_finished"
    assert client.post("/api/runs/999/cancel").status_code == 404


def test_moving_a_task_to_done_cancels_its_run_as_not_the_users_doing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = hanging_run(client, tmp_path, workflows, claude)

    moved(client, task["id"], "done")

    after = get_run(client, run["id"])
    assert (after["state"], after["cancelled_by"]) == ("cancelled", "task_done")
    assert (attempt_directory(run) / "cancel").exists()


def test_the_cancel_file_says_you_for_the_user_and_otherwise_what_cancelled_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, _, mine = hanging_run(client, tmp_path, workflows, claude)
    client.post(f"/api/runs/{mine['id']}/cancel")
    assert (attempt_directory(mine) / "cancel").read_text() == "you"
    wait_for_supervisor_to_end(client)  # until then it holds the cap

    other = make_task(client, project["id"], "Other")
    theirs = dispatched(client, other["id"], "triage")
    moved(client, other["id"], "done")
    assert (attempt_directory(theirs) / "cancel").read_text() == "task_done"


def test_a_run_cancelled_by_its_task_going_to_done_sends_a_notification(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task, run = hanging_run(client, tmp_path, workflows, claude)

    moved(client, task["id"], "done")

    [message] = sent(push_sender)
    assert (message["event"], message["run_id"], message["task_id"]) == (
        "cancelled",
        run["id"],
        task["id"],
    )


def test_a_run_you_cancel_sends_only_a_settled_message(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, _, run = hanging_run(client, tmp_path, workflows, claude)
    client.post(f"/api/runs/{run['id']}/cancel")
    client.app.state.runs.look()
    time.sleep(0.3)

    assert [json.loads(p)["event"] for _, p in push_sender.sent] == ["settled"]


def test_a_run_at_a_gate_is_cancelled_by_the_user_with_its_gate_and_settles_its_notification(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)
    assert run["state"] == "at_gate"
    sent(push_sender)  # the one for reaching the Gate

    response = client.post(f"/api/runs/{run['id']}/cancel")

    assert response.status_code == 200, response.text
    cancelled = response.json()
    assert (cancelled["state"], cancelled["cancelled_by"]) == ("cancelled", "user")
    assert [(s["key"], s["state"]) for s in cancelled["steps"]] == [("ask", "cancelled")]
    assert cancelled["gate"] is None
    assert client.get(f"/api/tasks/{task['id']}").json()["has_unfinished_run"] is False
    time.sleep(0.3)
    assert [json.loads(p)["event"] for _, p in push_sender.sent] == ["gate", "settled"]


def test_a_run_at_a_gate_is_cancelled_by_its_task_going_to_done_and_that_notifies(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)
    sent(push_sender)

    moved(client, task["id"], "done")

    after = get_run(client, run["id"])
    assert (after["state"], after["cancelled_by"]) == ("cancelled", "task_done")
    assert [s["state"] for s in after["steps"]] == ["cancelled"]
    messages = sent(push_sender, 2)
    assert (messages[1]["event"], messages[1]["run_id"]) == ("cancelled", run["id"])


def test_deleting_a_task_whose_run_is_at_a_gate_removes_the_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    assert client.get(f"/api/runs/{run['id']}").status_code == 404


def test_a_queued_run_that_waits_for_the_cap_is_cancelled_with_its_waiting_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    client.app.state.runs._read_only_step_limit = 1  # the triage only reads
    project, _, first = hanging_run(client, tmp_path, workflows, claude)
    other = make_task(client, project["id"], "Waits its turn")
    waiting = dispatched(client, other["id"], "triage")
    assert waiting["state"] == "queued"
    assert waiting["steps"][0]["attempts"] == []

    response = client.post(f"/api/runs/{waiting['id']}/cancel")

    assert response.status_code == 200, response.text
    cancelled = response.json()
    assert (cancelled["state"], cancelled["cancelled_by"]) == ("cancelled", "user")
    assert [s["state"] for s in cancelled["steps"]] == ["cancelled"]
    with Session(client.app.state.engine) as db:
        assert [s.waiting_limits for s in db.exec(select(Step)) if s.run_id == waiting["id"]] == [
            None
        ]
    client.post(f"/api/runs/{first['id']}/cancel")  # which frees the cap, to no one's use
    client.app.state.runs.look()
    assert get_run(client, waiting["id"])["steps"][0]["attempts"] == []
    assert client.get(f"/api/tasks/{other['id']}").json()["has_unfinished_run"] is False


def test_a_task_in_done_takes_no_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    moved(client, task["id"], "done")

    refused = dispatch(client, task["id"], "triage")

    assert refused.status_code == 409
    assert refused.json()["reason"] == "task_done"


def test_deleting_a_task_cancels_its_run_and_removes_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    # Its supervisor has to outlive the deletion, or the deletion removes the Attempt's directory.
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    directory = attempt_directory(run)

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    assert client.get(f"/api/runs/{run['id']}").status_code == 404
    assert client.get(f"/api/tasks/{task['id']}/runs").status_code == 404
    # The step is still ending, and is told to by the file it looks for.
    assert (directory / "cancel").exists()
    stopping.stop()


def test_deleting_a_task_removes_the_records_of_its_runs_that_ended(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = hanging_run(client, tmp_path, workflows, claude)
    directory = attempt_directory(run)
    client.post(f"/api/runs/{run['id']}/cancel")
    wait_for_supervisor_to_end(client)
    assert directory.exists()

    client.delete(f"/api/tasks/{task['id']}")

    assert not directory.exists()
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(Attempt))) == []


def test_dismissing_a_linked_task_cancels_and_removes_its_run(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    write_workflow(workflows, "triage", TRIAGE, projects="alpha")
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    assert client.get(f"/api/runs/{run['id']}").status_code == 404
    assert (attempt_directory(run) / "cancel").exists()
    stopping.stop()


def test_an_issue_closing_moves_the_task_to_done_and_cancels_its_run_as_not_the_users_doing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    write_workflow(workflows, "triage", TRIAGE, projects="alpha")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1", ""))
    github.close_issue(REPO, 1, "completed")

    sync(client, project["id"])

    after = get_run(client, run["id"])
    assert (after["state"], after["cancelled_by"]) == ("cancelled", "task_done")


def test_a_project_with_an_unfinished_run_is_not_archived_until_it_ends(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, _, run = hanging_run(client, tmp_path, workflows, claude)

    refused = client.post(f"/api/projects/{project['id']}/archive")

    assert refused.status_code == 409
    assert refused.json()["reason"] == "project_has_run"
    client.post(f"/api/runs/{run['id']}/cancel")
    wait_for_supervisor_to_end(client)
    assert client.post(f"/api/projects/{project['id']}/archive").status_code == 200


def test_the_working_directory_of_a_project_with_an_unfinished_run_is_not_changed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, _, run = hanging_run(client, tmp_path, workflows, claude)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    refused = client.patch(f"/api/projects/{project['id']}", json={"working_dir": str(elsewhere)})

    assert refused.status_code == 409
    assert refused.json()["reason"] == "project_has_run"
    renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "other"})
    assert renamed.status_code == 200  # only the working directory is held
    client.post(f"/api/runs/{run['id']}/cancel")
    wait_for_supervisor_to_end(client)
    changed = client.patch(f"/api/projects/{project['id']}", json={"working_dir": str(elsewhere)})
    assert changed.status_code == 200, changed.text


def test_a_run_gives_the_outline_of_the_workflow_it_began_with(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = hanging_run(client, tmp_path, workflows, claude)

    assert [(s["key"], s["type"]) for s in run["outline"]] == [("triage", "agent")]
    client.post(f"/api/runs/{run['id']}/cancel")
