"""Retrying a Parent Run cancelled At a Join brings back the Child Runs its Cancel took with it, and
the Parent waits At the Join for them again (ADR-0024).
"""

from pathlib import Path

import stand_in_claude
from creating_helpers import blocked_flow_items
from fastapi.testclient import TestClient
from run_helpers import approved_text, get_run, retry_run
from sqlmodel import Session, select
from test_delegate_steps import (
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_join_steps import BROKEN, BUILT, JOIN, at_a_join, output_of, settle
from test_parent_retry_plan import (
    cancelled_at,
    cancelled_parent,
    edited,
    plan_of,
    task_edited,
)
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_tasks import make_task

from cdeck.board.models import Task
from cdeck.workflows.models import Run, Step


def build_from_now_on(claude: Path) -> None:
    """Every call of the stand-in Agent from now on builds what it is asked for."""
    stand_in_claude.script(claude, lines=BUILT["lines"])


def retry_parent(client: TestClient, run: dict, children: dict | None = None):
    """Retry the Parent as its page does: approving the text of each child that comes back."""
    if children is None:
        shown = plan_of(client, run)
        children = {str(c["task_id"]): c["text"] for c in shown["returning"]}
    return retry_run(client, run["id"], {"children": children})


def states(client: TestClient, run: dict) -> list[str]:
    return [c["state"] for c in children_of(client, run)]


def test_retrying_the_parent_brings_its_children_back_and_the_join_completes_once_they_do(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, children = cancelled_parent(client, tmp_path, workflows, claude)
    build_from_now_on(claude)

    response = retry_parent(client, run)

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "at_join"
    assert get_run(client, run["id"])["finished_at"] is None
    for child in children_of(client, run):
        assert child["cancelled_by"] is None
        assert child["finished_at"] is None
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait") == {"outcome": "completed", "summaries": ["built"] * 3}
    assert states(client, run) == ["completed"] * 3
    first = get_run(client, children[0]["id"])
    assert [a["number"] for a in first["steps"][0]["attempts"]] == [1, 2]
    assert [c["id"] for c in children_of(client, run)] == [c["id"] for c in children]


def test_a_child_cancelled_while_queued_goes_back_to_queued_and_a_stacked_chain_comes_back_whole(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    plan = blocked_flow_items(None, 0, 1)
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude, plan)
    stand_in_claude.script(claude, sequence=[hang(), BUILT, BUILT])

    assert retry_parent(client, run).status_code == 200

    assert get_run(client, run["id"])["state"] == "at_join"
    assert get_run(client, first["id"])["state"] == "running"
    for child in (second, third):
        waiting = get_run(client, child["id"])
        assert waiting["state"] == "queued"
        assert waiting["queued_for"] == "blocker"
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)


def test_a_stacked_chain_runs_in_turn_once_it_is_back(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    plan = blocked_flow_items(None, 0, 1)
    run, _ = cancelled_parent(client, tmp_path, workflows, claude, plan)
    build_from_now_on(claude)

    assert retry_parent(client, run).status_code == 200

    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "completed"
    assert states(client, run) == ["completed"] * 3


def test_a_child_that_ended_with_no_step_goes_back_to_queued_and_begins_its_first_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    with Session(client.app.state.engine) as db:
        for step in db.exec(select(Step).where(Step.run_id == third["id"])):
            db.delete(step)
        db.commit()
    build_from_now_on(claude)

    assert retry_parent(client, run).status_code == 200

    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "completed"
    assert states(client, run) == ["completed"] * 3


def test_a_child_the_user_cancelled_before_the_parent_stays_cancelled_and_the_join_says_so(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)
    first, *_ = children_of(client, run)
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    build_from_now_on(claude)

    response = retry_parent(client, run)

    assert response.status_code == 200, response.text
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait") == {"outcome": "some_cancelled", "summaries": ["built"] * 2}
    assert states(client, run) == ["cancelled", "completed", "completed"]
    assert get_run(client, first["id"])["cancelled_by"] == "user"


def test_children_that_cannot_return_stay_cancelled_with_those_stacked_on_them(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    plan = blocked_flow_items(None, 0, 1)
    run, (first, *_) = cancelled_parent(client, tmp_path, workflows, claude, plan)
    task_edited(client, first["task_id"], column="done")
    assert plan_of(client, run)["returning"] == []

    response = retry_parent(client, run)

    assert response.status_code == 200, response.text
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait") == {"outcome": "some_cancelled", "summaries": []}
    assert states(client, run) == ["cancelled"] * 3


def test_a_child_with_a_later_run_or_a_deleted_task_stays_cancelled_while_the_rest_return(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    with Session(client.app.state.engine) as db:
        db.add(
            Run(
                task_id=second["task_id"],
                workflow_id="child",
                workflow_name="Child",
                workflow={},
                task_title="Second piece",
                state="completed",
            )
        )
        db.delete(db.get(Task, third["task_id"]))
        db.commit()
    build_from_now_on(claude)

    response = retry_parent(client, run)

    assert response.status_code == 200, response.text
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "some_cancelled"
    assert get_run(client, first["id"])["state"] == "completed"
    assert get_run(client, second["id"])["state"] == "cancelled"


def test_a_child_at_the_track_gate_stays_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, *_) = cancelled_parent(client, tmp_path, workflows, claude)
    cancelled_at(client, first["id"], "cdeck:track", "gate")
    build_from_now_on(claude)

    assert retry_parent(client, run).status_code == 200

    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "some_cancelled"
    assert states(client, run) == ["cancelled", "completed", "completed"]


def test_a_changed_child_text_refuses_the_whole_retry_and_restores_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    shown = plan_of(client, run)
    children = {str(c["task_id"]): c["text"] for c in shown["returning"]}
    task_edited(client, third["task_id"], body="Changed since you saw it.")

    response = retry_parent(client, run, children)

    assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")
    assert get_run(client, run["id"])["state"] == "cancelled"
    assert states(client, run) == ["cancelled"] * 3


def test_children_that_are_not_the_returning_set_are_refused_as_issue_changed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, *_) = cancelled_parent(client, tmp_path, workflows, claude)
    shown = plan_of(client, run)
    children = {str(c["task_id"]): c["text"] for c in shown["returning"]}

    fewer = retry_parent(client, run, dict(list(children.items())[1:]))
    more = retry_parent(client, run, {**children, "99999": approved_text("Another")})
    none = retry_run(client, run["id"])

    for response in (fewer, more, none):
        assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")
    assert get_run(client, run["id"])["state"] == "cancelled"
    assert states(client, run) == ["cancelled"] * 3


def test_a_child_that_meanwhile_has_another_unfinished_run_refuses_the_whole_retry(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    shown = plan_of(client, run)
    children = {str(c["task_id"]): c["text"] for c in shown["returning"]}
    with Session(client.app.state.engine) as db:
        db.add(
            Run(
                task_id=third["task_id"],
                workflow_id="child",
                workflow_name="Child",
                workflow={},
                task_title="Third piece",
                state="running",
            )
        )
        db.commit()

    response = retry_parent(client, run, children)

    assert response.status_code == 409
    assert get_run(client, run["id"])["state"] == "cancelled"
    assert states(client, run) == ["cancelled"] * 3


def test_a_parent_with_no_child_cancelled_with_it_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, children = cancelled_parent(client, tmp_path, workflows, claude)
    for child in children:
        edited(client, child["id"], cancelled_by="user")

    response = retry_parent(client, run, {})

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert get_run(client, run["id"])["state"] == "cancelled"


def test_a_cancelled_child_is_refused_on_its_own(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, (first, *_) = cancelled_parent(client, tmp_path, workflows, claude)

    response = retry_run(client, first["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")


def test_a_failed_childs_retry_is_refused_while_its_parent_is_cancelled_and_allowed_once_back(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, BROKEN, hang(), after=JOIN)
    joined = at_a_join(client, run)
    first, *_ = children_of(client, run)
    settle(client, first["id"], "failed")
    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    refused = retry_run(client, first["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "run_not_retryable")
    build_from_now_on(claude)
    assert retry_parent(client, run).status_code == 200
    assert get_run(client, run["id"])["state"] == "at_join"
    assert retry_run(client, first["id"]).status_code == 200
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "completed"


def test_a_run_cancelled_with_no_step_is_still_refused_on_its_own(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "alone")
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task["id"],
            workflow_id="flow",
            workflow_name="Flow",
            workflow={"steps": []},
            task_title="alone",
            state="cancelled",
            cancelled_by="user",
        )
        db.add(run)
        db.commit()
        run_id = run.id

    response = retry_run(client, run_id, {"approved": approved_text("alone")})

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
