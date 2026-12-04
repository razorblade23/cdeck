"""A Run or Step id is given out again once its Task is deleted, while the record of the Attempt
that had it may still be there, even with its supervisor writing to it.
"""

from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import attempt_directory, dispatched, get_run
from test_stopping_steps import a_project, running, stopping_of
from test_sync_timer import wait_until
from test_tasks import make_task
from worktree_helpers import deleted

from cdeck.workflows import records


def hanging(claude: Path) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)


@pytest.mark.parametrize("cap", [1, 5])
def test_a_run_reusing_the_id_of_one_deleted_while_its_agent_goes_on_has_a_record_of_its_own(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, cap: int
) -> None:
    client.app.state.runs._agent_step_limit = cap
    project = a_project(client, tmp_path, workflows)
    task, other = make_task(client, project["id"]), make_task(client, project["id"], "other")
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    old = attempt_directory(run)
    old_request = (old / "request.json").read_text()
    deleted(client, task["id"])
    hanging(claude)

    again = dispatched(client, other["id"], "triage")

    assert again["id"] == run["id"]
    assert again["state"] == ("queued" if cap == 1 else "running"), again
    if cap > 1:
        assert stopping.alive()

    stopping.stop()
    client.app.state.runs.look()

    again = get_run(client, again["id"])
    assert again["state"] == "running", again
    new = attempt_directory(again)
    assert new != old
    assert (old / "request.json").read_text() == old_request
    assert (old / "outcome.json").exists()  # what the old supervisor says stays its own
    assert not (new / "outcome.json").exists()
    assert not (new / "cancel").exists()


def test_a_run_reusing_the_id_of_one_deleted_whose_agent_has_ended_starts(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task, other = make_task(client, project["id"]), make_task(client, project["id"], "other")
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    old = attempt_directory(run)
    deleted(client, task["id"])
    stopping.stop()
    assert old.exists()  # left behind
    hanging(claude)

    again = dispatched(client, other["id"], "triage")

    assert again["id"] == run["id"]
    assert again["state"] == "running", again
    assert attempt_directory(again) != old


def test_a_record_left_under_the_old_naming_does_not_stop_a_run_from_starting(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    left = records.runs_directory() / "1" / "step-1-attempt-1"
    records.write_request(left, {"left": True})
    hanging(claude)

    run = dispatched(client, task["id"], "triage")

    [step] = run["steps"]
    assert (run["id"], step["id"]) == (1, 1)
    assert run["state"] == "running", run


def test_deleting_a_run_leaves_the_record_an_earlier_one_of_its_id_is_still_writing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    client.app.state.runs._agent_step_limit = 5
    project = a_project(client, tmp_path, workflows)
    task, other = make_task(client, project["id"]), make_task(client, project["id"], "other")
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    old = attempt_directory(run)
    deleted(client, task["id"])
    hanging(claude)
    again = dispatched(client, other["id"], "triage")
    assert again["id"] == run["id"]
    new = attempt_directory(again)
    cancelled = stopping_of(client, again, release)
    client.post(f"/api/runs/{again['id']}/cancel")
    wait_until(lambda: not cancelled.alive(), seconds=20)

    deleted(client, other["id"])

    assert not new.exists()
    assert stopping.alive()
    assert (old / "request.json").exists()
    stopping.stop()
