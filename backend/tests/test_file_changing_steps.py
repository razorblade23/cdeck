"""An Agent step that changes files runs in the Task's Worktree, one Agent step runs at a time
across cdeck, and a step waits for its Task's Session and is waited for by it (ADR-0011/0012).
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from run_helpers import GOOD_OUTPUT, dispatch, dispatched, finished, get_run
from test_projects import make_project
from test_resume import resume
from test_start import start, started
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import remove, switched_on, updated

BUILD = """\
version: 1
projects: [{projects}]
steps:
  - id: build
    type: agent
    prompt: Build it.
"""

LOOK = BUILD.replace("type: agent", "type: agent\n    changes_files: false")

BUILD_THEN_BUILD = (
    BUILD
    + """\
  - id: again
    type: agent
    prompt: Build it again.
"""
)


def script(claude: Path, tmp_path: Path, held: bool = False) -> Path:
    """A stand-in that succeeds, once the returned gate file exists if `held`."""
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
        wait_for=str(gate) if held else None,
    )
    return gate


def wait_until_called(claude: Path, times: int = 1) -> None:
    deadline = time.monotonic() + 10
    while len(stand_in_claude.calls(claude)) < times:
        assert time.monotonic() < deadline, "claude was not called"
        time.sleep(0.02)


def looked(client: TestClient) -> None:
    client.app.state.runs.look()


def state(client: TestClient, run_id: int) -> str:
    return get_run(client, run_id)["state"]


def two_tasks(client: TestClient, project: dict) -> tuple[dict, dict]:
    return make_task(client, project["id"], "first"), make_task(client, project["id"], "second")


@pytest.fixture
def parallel(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    return switched_on(client, git, tmp_path)


def test_a_step_that_changes_files_runs_in_the_tasks_worktree_made_for_it(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"], "Fix the thing")
    script(claude, tmp_path)

    run = finished(client, dispatched(client, task["id"], "build")["id"])

    assert run["state"] == "completed"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert stored["worktree_path"] is not None
    [call] = stand_in_claude.calls(claude)
    assert Path(call["cwd"]).resolve() == Path(stored["worktree_path"]).resolve()
    # The Worktree is the one a Session of the Task uses next.
    assert started(client, task["id"])["worktree_path"] == stored["worktree_path"]


def test_a_step_that_changes_files_uses_the_worktree_the_task_already_has(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    path = started(client, task["id"])["worktree_path"]
    session_host.end(task["id"])
    script(claude, tmp_path)

    finished(client, dispatched(client, task["id"], "build")["id"])

    [call] = stand_in_claude.calls(claude)
    assert Path(call["cwd"]).resolve() == Path(path).resolve()
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == path


def test_dispatch_is_refused_where_parallel_sessions_are_off_and_nothing_starts(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"])
    script(claude, tmp_path)

    response = dispatch(client, task["id"], "build")

    assert response.status_code == 409
    assert response.json()["reason"] == "workflow_unusable"
    assert "Parallel Sessions" in response.json()["message"]
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []
    assert stand_in_claude.calls(claude) == []


def test_a_later_step_that_changes_files_fails_if_parallel_sessions_go_off_mid_run(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "two", BUILD_THEN_BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    gate = script(claude, tmp_path, held=True)
    run = dispatched(client, task["id"], "two")
    wait_until_called(claude)
    updated(client, parallel["id"], parallel_sessions=False)
    gate.touch()

    done = finished(client, run["id"])

    assert done["state"] == "failed"
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("build", "succeeded"),
        ("again", "failed"),
    ]
    assert done["steps"][1]["failure_reason"] == "parallel_sessions_off"
    assert len(stand_in_claude.calls(claude)) == 1


# --- one Agent step at a time ----------------------------------------------------------------


def test_only_one_agent_step_runs_at_a_time_and_the_other_run_stays_queued(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    first, second = two_tasks(client, parallel)
    gate = script(claude, tmp_path, held=True)
    one = dispatched(client, first["id"], "build")
    wait_until_called(claude)

    two = dispatched(client, second["id"], "build")
    looked(client)

    assert (one["state"], two["state"]) == ("running", "queued")
    assert state(client, two["id"]) == "queued"
    assert len(stand_in_claude.calls(claude)) == 1
    assert get_run(client, two["id"])["steps"][0]["attempts"] == []

    gate.touch()
    first_done = finished(client, one["id"])
    second_done = finished(client, two["id"])

    assert (first_done["state"], second_done["state"]) == ("completed", "completed")
    assert len(stand_in_claude.calls(claude)) == 2


def test_the_cap_counts_read_only_steps_too_and_the_oldest_queued_run_goes_first(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    write_workflow(workflows, "look", LOOK, projects=parallel["name"])
    tasks = [make_task(client, parallel["id"], f"task {n}") for n in range(3)]
    gate = script(claude, tmp_path, held=True)
    first = dispatched(client, tasks[0]["id"], "look")
    wait_until_called(claude)
    second = dispatched(client, tasks[1]["id"], "build")
    third = dispatched(client, tasks[2]["id"], "look")
    assert [first["state"], second["state"], third["state"]] == ["running", "queued", "queued"]

    gate.touch()
    wait_until_called(claude, 1)
    while state(client, first["id"]) == "running":
        looked(client)
        time.sleep(0.02)

    # The place the first freed went to the older of the two waiting.
    assert state(client, third["id"]) == "queued"
    assert [finished(client, r["id"])["state"] for r in (first, second, third)] == ["completed"] * 3
    assert len(stand_in_claude.calls(claude)) == 3


def test_the_cap_is_a_setting(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    first, second = two_tasks(client, parallel)
    # Each Task has its Worktree already: a branch made for one while the other's step runs would
    # be a change of a branch, which fails that step (ADR-0013).
    for task in (first, second):
        started(client, task["id"])
        session_host.end(task["id"])
    gate = script(claude, tmp_path, held=True)
    client.app.state.runs._agent_step_limit = 2

    one = dispatched(client, first["id"], "build")
    two = dispatched(client, second["id"], "build")

    assert (one["state"], two["state"]) == ("running", "running")
    gate.touch()
    assert finished(client, one["id"])["state"] == "completed"
    assert finished(client, two["id"])["state"] == "completed"


# --- a step and a Session of one Task --------------------------------------------------------


def test_a_step_waits_while_the_task_has_a_session_and_never_stops_it(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    started(client, task["id"])
    script(claude, tmp_path)

    run = dispatched(client, task["id"], "build")
    looked(client)
    looked(client)

    assert run["state"] == "queued"
    assert state(client, run["id"]) == "queued"
    assert live_ids(session_host) == [task["id"]]
    assert stand_in_claude.calls(claude) == []

    session_host.end(task["id"])
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert len(stand_in_claude.calls(claude)) == 1


def test_a_read_only_step_waits_for_the_tasks_session_too(
    client: TestClient,
    tmp_path: Path,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    task = make_task(client, project["id"])
    started(client, task["id"])
    script(claude, tmp_path)

    run = dispatched(client, task["id"], "look")

    assert run["state"] == "queued"
    session_host.end(task["id"])
    assert finished(client, run["id"])["state"] == "completed"


def test_a_session_of_another_task_does_not_hold_a_step_up(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    busy, other = two_tasks(client, parallel)
    started(client, busy["id"])
    script(claude, tmp_path)

    run = dispatched(client, other["id"], "build")

    assert run["state"] == "running"
    assert finished(client, run["id"])["state"] == "completed"


def test_while_a_step_runs_no_session_can_be_started_or_resumed_on_its_task(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    started(client, task["id"])
    session_host.end(task["id"])
    gate = script(claude, tmp_path, held=True)
    run = dispatched(client, task["id"], "build")
    wait_until_called(claude)
    launches = len(session_host.launches)

    refused = [start(client, task["id"]), resume(client, task["id"])]

    assert [r.status_code for r in refused] == [409, 409]
    assert {r.json()["reason"] for r in refused} == {"task_has_step_running"}
    assert len(session_host.launches) == launches
    assert live_ids(session_host) == []

    gate.touch()
    finished(client, run["id"])

    started(client, task["id"])  # the step is over, so a Session can open
    assert live_ids(session_host) == [task["id"]]


def test_a_run_that_waits_does_not_block_opening_a_session(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    first, second = two_tasks(client, parallel)
    gate = script(claude, tmp_path, held=True)
    dispatched(client, first["id"], "build")
    wait_until_called(claude)
    waiting = dispatched(client, second["id"], "build")
    assert waiting["state"] == "queued"

    started(client, second["id"])

    assert live_ids(session_host) == [second["id"]]
    gate.touch()


def test_a_worktree_is_not_removed_while_a_step_runs_in_it(
    client: TestClient,
    parallel: dict,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    started(client, task["id"])
    session_host.end(task["id"])
    gate = script(claude, tmp_path, held=True)
    run = dispatched(client, task["id"], "build")
    wait_until_called(claude)

    response = remove(client, task["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "task_has_step_running"
    gate.touch()
    finished(client, run["id"])
    assert remove(client, task["id"]).status_code == 200
