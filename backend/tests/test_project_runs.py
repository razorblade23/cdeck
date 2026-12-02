"""A Project's Runs, for the Workflows page: what needs you first, the Queue in the order its
Runs will start, and only the most recent finished Runs.
"""

from datetime import datetime
from pathlib import Path

from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_agent_step_runs import succeeds
from test_gate_steps import GATE
from test_plan_hold import LOOK, hold, reporting_session
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.routers.project_runs import FINISHED_LIMIT


def project_runs(client: TestClient, project_id: int) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/runs")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_project_without_runs_lists_none(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")

    assert project_runs(client, project["id"]) == []


def test_an_unknown_project_is_not_found(client: TestClient) -> None:
    assert client.get("/api/projects/999/runs").status_code == 404


def test_runs_carry_what_the_tab_shows_and_the_queue_says_its_order_and_when_limits_reset(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    project = make_project(client, tmp_path / "a", "mine")
    other = make_project(client, tmp_path / "b", "other")
    write_workflow(workflows, "look", LOOK, projects="mine, other")
    write_workflow(workflows, "gated", GATE)
    succeeds(claude)
    task = make_task(client, project["id"], "Done")
    done = finished(client, dispatched(client, task["id"], "look")["id"])
    gated = dispatched(client, make_task(client, project["id"], "Waits")["id"], "gated")
    resets = reporting_session(client, session_host, project, five=90)
    hold(client, 80)
    first = dispatched(client, make_task(client, project["id"], "First")["id"], "look")
    second = dispatched(client, make_task(client, project["id"], "Second")["id"], "look")
    dispatched(client, make_task(client, other["id"], "Elsewhere")["id"], "look")

    found = project_runs(client, project["id"])

    # At a Gate, Running, Queued (in the order they will run), then the finished.
    assert [(r["run_id"], r["state"]) for r in found] == [
        (gated["id"], "at_gate"),
        (first["id"], "queued"),
        (second["id"], "queued"),
        (done["id"], "completed"),
    ]
    by_id = {r["run_id"]: r for r in found}
    assert by_id[first["id"]]["task_title"] == "First"
    assert by_id[first["id"]]["workflow_name"] == first["workflow_name"]
    assert by_id[first["id"]]["step_key"] == "look"
    assert by_id[gated["id"]]["step_key"] == "ask"
    assert by_id[done["id"]]["finished_at"] is not None
    assert by_id[done["id"]]["task_id"] == task["id"]
    assert [by_id[r["id"]]["queue_position"] for r in (first, second)] == [1, 2]
    assert by_id[first["id"]]["queued_for"] == "plan_limit"
    assert datetime.fromisoformat(by_id[first["id"]]["queued_reset"]) == resets
    assert by_id[gated["id"]]["queue_position"] is None
    assert by_id[done["id"]]["queued_for"] is None


def test_only_the_most_recent_finished_runs_are_listed_but_every_unfinished_one_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    write_workflow(workflows, "gated", GATE)
    succeeds(claude)
    ids = []
    for n in range(FINISHED_LIMIT + 2):
        task = make_task(client, project["id"], f"Task {n}")
        ids.append(finished(client, dispatched(client, task["id"], "look")["id"])["id"])
    gated = dispatched(client, make_task(client, project["id"], "Waits")["id"], "gated")

    found = project_runs(client, project["id"])

    assert [r["run_id"] for r in found] == [gated["id"], *reversed(ids[2:])]
