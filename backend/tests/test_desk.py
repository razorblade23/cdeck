"""The Desk's Needs you section: what waits on you, across all Projects."""

from pathlib import Path

from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import TRIAGE_LOCAL, dispatched, finished
from test_agent_step_runs import succeeds
from test_asking import asking_run
from test_gate_steps import GATE
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow


def desk(client: TestClient) -> list[dict]:
    response = client.get("/api/desk")
    assert response.status_code == 200, response.text
    return response.json()["needs_you"]


def needing(client: TestClient) -> list[dict]:
    """The Run items of Needs you."""
    return [item for item in desk(client) if item["kind"] == "run"]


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

    assert {r["run_id"]: (r["task_title"], r["project_name"], r["state"]) for r in found} == {
        gate_run["id"]: ("Waits", "first", "at_gate"),
        failed_run["id"]: ("Breaks", "second", "failed"),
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


def test_a_run_item_names_its_track_current_step_and_whether_it_has_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    task = make_task(client, project["id"], "Waits")
    run = dispatched(client, task["id"], "gated")

    [item] = needing(client)

    assert item["run_id"] == run["id"]
    assert item["task_id"] == task["id"]
    assert item["track"] == run["track"]
    assert item["step_key"] == run["steps"][-1]["key"]
    assert item["has_questions"] is False
    assert item["parent_run_id"] is None


def test_an_asking_run_has_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    [item] = needing(client)

    assert (item["run_id"], item["state"], item["has_questions"]) == (run["id"], "asking", True)


def test_a_session_in_needs_input_or_ready_is_listed_and_a_working_one_is_not(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    project = make_project(client, tmp_path, "mine")
    asks, done, busy, quiet = (make_task(client, project["id"], t) for t in "abcd")
    for task, state in ((asks, "needs_input"), (done, "ready"), (busy, "working")):
        session_host.open(task["id"])
        session_host.report(task["id"], state)
    session_host.open(quiet["id"])  # has reported nothing

    sessions = [i for i in desk(client) if i["kind"] == "session"]

    assert {(i["task_id"], i["session_state"]) for i in sessions} == {
        (asks["id"], "needs_input"),
        (done["id"], "ready"),
    }
    assert {(i["project_name"], i["task_title"]) for i in sessions} == {
        ("mine", "a"),
        ("mine", "b"),
    }


def test_the_old_endpoint_for_runs_needing_you_is_gone(client: TestClient) -> None:
    assert client.get("/api/runs-needing-you").status_code == 404
