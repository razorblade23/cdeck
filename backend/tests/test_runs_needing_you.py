"""The Runs that need you, across all Projects, for the header's `◆ n`."""

from pathlib import Path

from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import TRIAGE_LOCAL, dispatched, finished
from test_agent_step_runs import succeeds
from test_gate_steps import GATE
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow


def needing(client: TestClient) -> list[dict]:
    response = client.get("/api/runs-needing-you")
    assert response.status_code == 200, response.text
    return response.json()


def test_nothing_needs_you_before_any_run(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "mine")

    assert needing(client) == []


def test_runs_at_a_gate_or_failed_are_listed_across_projects_and_others_are_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = make_project(client, tmp_path / "a", "first")
    second = make_project(client, tmp_path / "b", "second")
    write_workflow(workflows, "gated", GATE.replace("[mine]", "[first, second]"))
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="first, second")
    gated = make_task(client, first["id"], "Waits")
    failing = make_task(client, second["id"], "Breaks")
    fine = make_task(client, second["id"], "Fine")
    gate_run = dispatched(client, gated["id"], "gated")
    succeeds(claude, {"outcome": "shrug", "comment": "x"})
    failed_run = finished(client, dispatched(client, failing["id"], "triage")["id"])
    succeeds(claude)
    finished(client, dispatched(client, fine["id"], "triage")["id"])

    found = needing(client)

    assert {r["run_id"]: (r["task_title"], r["workflow_name"], r["state"]) for r in found} == {
        gate_run["id"]: ("Waits", gate_run["workflow_name"], "at_gate"),
        failed_run["id"]: ("Breaks", failed_run["workflow_name"], "failed"),
    }
    assert {r["project_id"] for r in found} == {first["id"], second["id"]}


def test_a_cancelled_run_needs_you_only_if_something_other_than_you_cancelled_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    mine, theirs = (
        make_task(client, project["id"], "I cancel"),
        make_task(client, project["id"], "Done"),
    )
    mine_run = dispatched(client, mine["id"], "gated")
    theirs_run = dispatched(client, theirs["id"], "gated")
    assert len(needing(client)) == 2

    client.post(f"/api/runs/{mine_run['id']}/cancel")
    assert [r["run_id"] for r in needing(client)] == [theirs_run["id"]]

    moved(client, theirs["id"], "done")  # which Cancels its Run, not at your bidding
    found = needing(client)
    assert [(r["run_id"], r["state"]) for r in found] == [(theirs_run["id"], "cancelled")]


def test_a_failed_run_stops_needing_you_once_the_task_has_a_newer_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude, {"outcome": "shrug", "comment": "x"})
    finished(client, dispatched(client, task["id"], "triage")["id"])
    assert len(needing(client)) == 1
    succeeds(claude)

    finished(client, dispatched(client, task["id"], "triage")["id"])

    assert needing(client) == []
