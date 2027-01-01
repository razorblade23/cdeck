"""The private temporary directory of an Agent step (ADR-0019): the supervisor removes it, and
cdeck removes what a killed supervisor left, but only the one named in a record of its own, and
never while that step's supervisor lives. The tests that kill a supervisor leave its Agent behind,
which the autouse `ended_processes` fixture ends.
"""

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, attempt_directory, dispatched, finished, get_run
from sqlmodel import Session, select
from test_stopping_steps import a_project, cancel, running, stopping_of, supervisor_of
from test_sync_timer import wait_until
from test_tasks import make_task
from worktree_helpers import deleted

from cdeck.agents import supervisor
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.workflows import records
from cdeck.workflows.models import StoppingAgent


def left_by(run: dict) -> Path:
    """The temporary directory of the Run's first Attempt, once its supervisor has recorded it."""
    directory = attempt_directory(run)
    wait_until(
        lambda: "temporary_directory" in (records.read_json(directory, "status.json") or {}),
        seconds=20,
    )
    status = records.read_json(directory, "status.json")
    assert status is not None
    return Path(status["temporary_directory"])


def killed(client: TestClient, run: dict) -> Path:
    """Kill the Run's supervisor as the system's out-of-memory killer would, and return the
    temporary directory it leaves.
    """
    temporary = left_by(run)
    pid = supervisor_of(client, attempt_directory(run))
    os.kill(pid, signal.SIGKILL)
    wait_until(lambda: not records.supervisor_alive(pid, attempt_directory(run)), seconds=20)
    assert temporary.is_dir()
    return temporary


@pytest.fixture
def task(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    return make_task(client, a_project(client, tmp_path, workflows)["id"])


def test_a_step_that_ends_leaves_no_temporary_directory(
    client: TestClient, task: dict, claude: Path
) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    run = dispatched(client, task["id"], "triage")
    temporary = left_by(run)

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert temporary.name.startswith(supervisor.TEMPORARY_PREFIX)
    assert not temporary.exists()


def test_looking_at_a_step_whose_supervisor_was_killed_fails_it_and_removes_its_directory(
    client: TestClient, task: dict, claude: Path, tmp_path: Path
) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage")
    temporary = killed(client, run)

    done = finished(client, run["id"])

    assert done["steps"][0]["failure_reason"] == "interrupted"
    assert not temporary.exists()


@pytest.mark.heavy
def test_a_directory_that_could_not_be_removed_whole_is_tried_again_at_the_next_look(
    client: TestClient, left: Path, tmp_path: Path
) -> None:
    a_dead_attempt(tmp_path / "gone", left)
    held = left / "held"
    held.mkdir()
    (held / "file").write_text("x")
    held.chmod(0o500)  # as if the Agent left behind were still writing in it
    try:
        records.clean_up_after_all_supervisors()
        assert left.exists()
    finally:
        held.chmod(0o700)

    client.app.state.runs.look()

    assert not left.exists()


def test_startup_removes_the_directory_a_killed_supervisor_left(
    client: TestClient, task: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage")
    temporary = killed(client, run)

    records.clean_up_after_all_supervisors()

    assert not temporary.exists()
    assert get_run(client, run["id"])["state"] == "running"  # looking is for the observer


def test_the_directory_of_a_cancelled_step_is_removed_once_its_supervisor_is_killed(
    client: TestClient, task: dict, claude: Path, tmp_path: Path
) -> None:
    stopping = cancel(client, claude, tmp_path, task["id"])
    temporary = left_by(stopping.run)
    os.kill(stopping._pid, signal.SIGKILL)
    wait_until(lambda: not stopping.alive(), seconds=20)

    client.app.state.runs.look()

    assert not temporary.exists()
    with Session(client.app.state.engine) as db:
        assert db.exec(select(StoppingAgent)).all() == []


def test_startup_removes_the_directory_of_a_deleted_tasks_killed_supervisor(
    client: TestClient, task: dict, claude: Path, tmp_path: Path
) -> None:
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    temporary = left_by(run)
    deleted(client, task["id"])
    assert stopping.alive() and temporary.is_dir()  # the record stays while it stops
    os.kill(stopping._pid, signal.SIGKILL)
    wait_until(lambda: not stopping.alive(), seconds=20)

    records.clean_up_after_all_supervisors()

    assert not temporary.exists()


def test_deleting_the_task_removes_the_directory_of_a_step_whose_supervisor_was_killed(
    client: TestClient, task: dict, claude: Path, tmp_path: Path
) -> None:
    run, _ = running(client, claude, tmp_path, task["id"])
    temporary = killed(client, run)

    directory = attempt_directory(run)

    deleted(client, task["id"])

    assert not temporary.exists()
    client.app.state.runs.look()  # which closes the scope it left, where it had one, first
    assert not directory.exists()


def test_a_running_steps_directory_survives_looking_and_startup_and_the_step_succeeds(
    client: TestClient, task: dict, claude: Path, tmp_path: Path
) -> None:
    release = tmp_path / "release"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
        linger_until=str(release),
    )
    run = dispatched(client, task["id"], "triage")
    temporary = left_by(run)

    client.app.state.runs.look()
    records.clean_up_after_all_supervisors()

    assert temporary.is_dir()
    release.touch()
    assert finished(client, run["id"])["state"] == "completed"
    assert not temporary.exists()


def a_dead_attempt(directory: Path, left: Path, pid: int | None = None) -> Path:
    """A record of an Attempt in the runs directory, with no Run, whose supervisor is gone."""
    if pid is None:
        ended = subprocess.Popen(["true"])
        ended.wait()
        pid = ended.pid
    record = records.runs_directory() / "99" / f"step-1-attempt-1-{directory.name}"
    record.mkdir(parents=True)
    status = {"format": 1, "pid": pid, "temporary_directory": str(left)}
    (record / "status.json").write_text(json.dumps(status))
    return record


@pytest.fixture
def left(claude: Path, tmp_path: Path) -> Path:
    """What a killed supervisor left, made in the test's own directory."""
    directory = tmp_path / f"{supervisor.TEMPORARY_PREFIX}left"
    directory.mkdir()
    (directory / "file").write_text("x")
    return directory


@pytest.mark.heavy
def test_only_what_a_record_names_is_removed(
    client: TestClient, left: Path, tmp_path: Path
) -> None:
    a_dead_attempt(tmp_path / "one", left)
    unnamed = tmp_path / f"{supervisor.TEMPORARY_PREFIX}unnamed"
    unnamed.mkdir()
    # Named by a record, but not as the supervisor names a step's directory.
    wrong_name = tmp_path / "precious"
    wrong_name.mkdir()
    a_dead_attempt(tmp_path / "two", wrong_name)

    records.clean_up_after_all_supervisors()

    assert not left.exists()
    assert unnamed.is_dir()
    assert wrong_name.is_dir()


@pytest.mark.heavy
def test_a_record_that_cannot_be_read_does_not_stop_the_others(
    client: TestClient, left: Path, tmp_path: Path
) -> None:
    broken = a_dead_attempt(tmp_path / "broken", left)
    (broken / "status.json").write_text("{not json")
    other = tmp_path / f"{supervisor.TEMPORARY_PREFIX}other"
    other.mkdir()
    a_dead_attempt(tmp_path / "ok", other)

    records.clean_up_after_all_supervisors()

    assert left.exists()
    assert not other.exists()


def test_a_missing_runs_directory_is_fine(client: TestClient) -> None:
    shutil.rmtree(records.runs_directory(), ignore_errors=True)

    records.clean_up_after_all_supervisors()


def test_the_observer_removes_what_was_left_before_it_started(
    tmp_path: Path, left: Path, claude: Path
) -> None:
    a_dead_attempt(tmp_path / "gone", left)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        run_observer_enabled=True,
        run_observer_interval_seconds=0.05,
    )

    with TestClient(create_app(settings, session_host=FakeSessionHost())):
        wait_until(lambda: not left.exists(), seconds=20)


def test_without_the_observer_nothing_is_removed_at_start(
    tmp_path: Path, left: Path, claude: Path
) -> None:
    a_dead_attempt(tmp_path / "gone", left)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        run_observer_enabled=False,
    )

    with TestClient(create_app(settings, session_host=FakeSessionHost())):
        time.sleep(0.3)

        assert left.exists()
