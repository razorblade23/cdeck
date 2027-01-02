"""A Project's Runs, for the Workflows page: what needs you first, the Queue in the order its
Runs will start, and only the most recent finished Runs.
"""

from datetime import datetime
from pathlib import Path

import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import attempt_directory, dispatched, finished
from test_agent_step_runs import succeeds
from test_board_reads import queries_of
from test_gate_steps import GATE
from test_plan_hold import LOOK, hold, reporting_session
from test_projects import make_project
from test_tasks import make_task
from track_helpers import add_kinds, assess, project_of, rule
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


def test_a_running_run_sits_between_those_at_a_gate_and_the_queue(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    write_workflow(workflows, "gated", GATE)
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    running = dispatched(client, make_task(client, project["id"], "Busy")["id"], "look")
    gated = dispatched(client, make_task(client, project["id"], "Waits")["id"], "gated")
    reporting_session(client, session_host, project, five=90)
    hold(client, 80)
    queued = dispatched(client, make_task(client, project["id"], "Later")["id"], "look")

    found = project_runs(client, project["id"])

    assert [(r["run_id"], r["state"]) for r in found] == [
        (gated["id"], "at_gate"),
        (running["id"], "running"),
        (queued["id"], "queued"),
    ]
    assert found[1]["step_key"] == "look"
    assert found[1]["queue_position"] is None
    assert found[2]["queue_position"] == 1
    (attempt_directory(running) / "cancel").write_text("")


def test_runs_that_wait_for_no_place_stay_oldest_first_whatever_their_priority(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    older, newer = (make_task(client, project["id"], title) for title in ("Older", "Newer"))
    runs = [dispatched(client, task["id"], "gated")["id"] for task in (older, newer)]
    raised = client.put(f"/api/tasks/{newer['id']}/priority", json={"priority": "urgent"})
    assert raised.status_code == 200, raised.text

    assert [r["run_id"] for r in project_runs(client, project["id"])] == runs


def test_the_queue_position_follows_the_order_the_scheduler_starts_runs_in(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    succeeds(claude)
    # Tasks made in one order, dispatched in the other: the Run made first starts first.
    later, sooner = (make_task(client, project["id"], title) for title in ("Later", "Sooner"))
    reporting_session(client, session_host, project, five=90)
    hold(client, 80)
    first = dispatched(client, sooner["id"], "look")
    second = dispatched(client, later["id"], "look")

    found = project_runs(client, project["id"])

    assert [(r["run_id"], r["queue_position"]) for r in found] == [
        (first["id"], 1),
        (second["id"], 2),
    ]
    assert first["id"] < second["id"]  # Run.id is the start order (in_start_order)


def test_each_run_has_its_priority_in_the_same_queries_however_many_there_are(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    (tmp_path / "a").mkdir()
    project = make_project(client, tmp_path / "a", "mine")
    write_workflow(workflows, "gated", GATE)
    add_kinds(client, project["id"], recall="A product to call back.")
    rules = project_of(client, project["id"])["tracks"]
    hotline = rule("hotline", "human", kinds=["recall"], priority="urgent")
    body = {"tracks": [rules[0], hotline, rules[-1]]}
    assert client.patch(f"/api/projects/{project['id']}", json=body).status_code == 200

    def waiting(title: str, kind: str | None) -> int:
        task_id = make_task(client, project["id"], title)["id"]
        if kind is not None:
            assert assess(client, task_id, kind).status_code == 200
        return dispatched(client, task_id, "gated")["id"]

    urgent, untriaged = waiting("a", "recall"), waiting("b", None)
    path = f"/api/projects/{project['id']}/runs"
    queries = queries_of(client, path)

    assert {r["run_id"]: r["priority"] for r in project_runs(client, project["id"])} == {
        urgent: "urgent",
        untriaged: "normal",
    }
    for title in "cde":
        waiting(title, "recall")
    assert queries_of(client, path) == queries
