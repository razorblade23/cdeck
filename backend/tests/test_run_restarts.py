"""Runs and Agent steps across a restart of cdeck (ADR-0015): a fresh app on the same database and
the same attempt directories stands for cdeck coming back up, while the supervisor of a step that
was running has gone on without it.
"""

import json
import os
import signal
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import open_and_sync
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE_LOCAL,
    approved_text,
    attempt_directory,
    dispatched,
    finished,
    get_run,
)
from sqlmodel import Session, select
from test_issue_steps import ASK
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.board.models import utcnow
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.workflows.models import Attempt, Run


@contextmanager
def restarted(
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
    now: Callable[[], datetime] = utcnow,
) -> Iterator[TestClient]:
    """cdeck started afresh on the database file the `client` fixture's app uses, with `now` as the
    clock its Runs ask the time of.
    """
    settings = Settings(
        database_url=f"sqlite:///{database_file}",
        frontend_dist=tmp_path / "no-dist",
        run_observer_enabled=False,
    )
    app = create_app(
        settings,
        github=github,
        session_host=FakeSessionHost(),
        git=git,
        push_sender=push_sender,
        now=now,
    )
    with TestClient(app) as again:
        yield again


def a_task(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    return make_task(client, project["id"], "Fix the thing")


def pid_of(client: TestClient, run_id: int) -> int:
    engine = client.app.state.engine
    with Session(engine) as db:
        attempt = db.exec(select(Attempt)).first()
        assert attempt is not None
        return attempt.supervisor_pid


def slow_success(claude: Path, seconds: float) -> None:
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
        pause=seconds,
    )


def test_a_step_still_running_when_cdeck_comes_back_is_left_alone_and_its_result_picked_up(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    claude: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    task = a_task(client, tmp_path, workflows)
    slow_success(claude, 1.5)
    run = dispatched(client, task["id"], "triage")
    supervisor = pid_of(client, run["id"])

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        again.app.state.runs.look()
        during = get_run(again, run["id"])
        assert during["state"] == "running"
        assert during["steps"][0]["attempts"][0]["state"] == "running"
        assert pid_of(again, run["id"]) == supervisor

        done = finished(again, run["id"], timeout=30)

    assert done["state"] == "completed"
    assert done["steps"][0]["output"] == GOOD_OUTPUT
    assert len(stand_in_claude.calls(claude)) == 1  # reattached, not started again


def test_a_step_that_finished_while_cdeck_was_down_is_picked_up_and_notified_once(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    claude: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    register(client)
    task = a_task(client, tmp_path, workflows)
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result()])
    run = dispatched(client, task["id"], "triage")
    while not (attempt_directory(run) / "outcome.json").exists():  # nobody looks
        time.sleep(0.05)

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        again.app.state.runs.look()
        again.app.state.runs.look()
        after = get_run(again, run["id"])

    assert after["state"] == "failed"
    assert after["steps"][0]["failure_reason"] == "no_structured_output"
    wait_until(lambda: len(push_sender.sent) >= 1)
    time.sleep(0.2)
    [(_, payload)] = push_sender.sent
    assert json.loads(payload)["event"] == "failed"


def test_runs_and_steps_that_ended_are_restored_from_storage(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    claude: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    task = a_task(client, tmp_path, workflows)
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    before = finished(client, dispatched(client, task["id"], "triage")["id"])

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        after = get_run(again, before["id"])
        listed = again.get(f"/api/tasks/{task['id']}/runs").json()
        attempt = after["steps"][0]["attempts"][0]
        log = again.get(f"/api/runs/{before['id']}/attempts/{attempt['id']}/log")

    assert after == before
    assert [r["id"] for r in listed] == [before["id"]]
    assert log.status_code == 200 and log.json()["events"]


def test_a_step_whose_supervisor_died_with_cdeck_down_fails_as_interrupted(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    claude: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    task = a_task(client, tmp_path, workflows)
    slow_success(claude, 2)
    run = dispatched(client, task["id"], "triage")
    os.kill(pid_of(client, run["id"]), signal.SIGKILL)  # as a reboot would, before any outcome
    time.sleep(0.2)

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        done = finished(again, run["id"])

    assert done["state"] == "failed"
    [step] = done["steps"]
    assert (step["state"], step["failure_reason"]) == ("failed", "interrupted")
    assert step["failure_message"]
    assert step["attempts"][0]["state"] == "failed"


def test_a_queued_run_that_never_began_carries_on_when_cdeck_comes_back(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    claude: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    task = a_task(client, tmp_path, workflows)
    succeeded = stand_in_claude.result(GOOD_OUTPUT)
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), succeeded])
    done = finished(client, dispatched(client, task["id"], "triage")["id"])
    with Session(client.app.state.engine) as db:
        queued = Run(
            task_id=task["id"],
            workflow_id="triage",
            workflow_name="triage",
            workflow=db.get(Run, done["id"]).workflow,
            task_title="Fix the thing",
            state="queued",
        )
        db.add(queued)
        db.commit()
        queued_id = queued.id
    assert queued_id is not None

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        carried = finished(again, queued_id)

    assert carried["state"] == "completed"
    assert carried["steps"][0]["output"] == GOOD_OUTPUT


def test_an_issue_step_caught_halfway_by_a_restart_is_run_again_without_writing_twice(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    github.open_issue(REPO, 1, "issue 1", labels=("triage",))
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    write_workflow(workflows, "ask", ASK.replace("mine", "alpha"))
    run = dispatched(client, task["id"], "ask", approved_text("issue 1"))
    # The write was made, but cdeck went down before it recorded the step as done.
    client.app.state.runs.look()
    with client.app.state.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE run SET state = 'running', finished_at = NULL")
        connection.exec_driver_sql("UPDATE step SET state = 'running', finished_at = NULL")

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        done = finished(again, run["id"])

    assert done["state"] == "completed"
    assert [w[0] for w in github.writes].count("post_comment") == 1
    assert len(github.comments(REPO, 1).visible) == 1
