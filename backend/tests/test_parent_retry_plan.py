"""Which Child Runs a Retry of a Parent Run, cancelled At a Join, brings back and which stay
Cancelled and why (ADR-0024): the read the Retry form uses.
"""

from pathlib import Path

from creating_helpers import blocked_flow_items
from fastapi.testclient import TestClient
from run_helpers import get_run
from sqlmodel import Session, select
from task_numbers import rotate_numbers
from test_delegate_steps import (
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_join_steps import JOIN, at_a_join
from test_run_cancelling import wait_for_supervisor_to_end

from cdeck.board.models import Task
from cdeck.workflows.models import Run, Step


def cancelled_parent(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, plan: list | None = None
) -> tuple[dict, list[dict]]:
    """A Parent Run cancelled At a Join, with its three Child Runs, which were cancelled with it."""
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN, plan=plan)
    joined = at_a_join(client, run)
    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    return run, children_of(client, run)


def plan_of(client: TestClient, run: dict) -> dict:
    response = client.get(f"/api/runs/{run['id']}/parent-retry")
    assert response.status_code == 200, response.text
    return response.json()


def edited(client: TestClient, run_id: int, **fields) -> None:
    with Session(client.app.state.engine) as db:
        run = db.get(Run, run_id)
        for name, value in fields.items():
            setattr(run, name, value)
        db.add(run)
        db.commit()


def task_edited(client: TestClient, task_id: int, **fields) -> None:
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id)
        for name, value in fields.items():
            setattr(task, name, value)
        db.add(task)
        db.commit()


def cancelled_at(client: TestClient, run_id: int, key: str, type: str, **fields) -> None:
    """The Child Run, as if it was Cancelled at a Step of that key and type."""
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run_id, Step.state == "cancelled")).first()
        if step is None:
            step = Step(run_id=run_id, position=0, state="cancelled", key=key, type=type)
        step.key, step.type = key, type
        for name, value in fields.items():
            setattr(step, name, value)
        db.add(step)
        db.commit()


def excluded_by_task(shown: dict) -> dict[int, dict]:
    return {e["task_id"]: e["reason"] for e in shown["excluded"]}


def test_the_children_cancelled_with_their_parent_are_listed_as_returning_with_title_and_text(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, children = cancelled_parent(client, tmp_path, workflows, claude)
    with Session(client.app.state.engine) as db:
        number = rotate_numbers(client, db.get(Task, children[0]["task_id"]).project_id)

    shown = plan_of(client, run)

    assert [c["task_number"] for c in shown["returning"]] == [
        number[c["task_id"]] for c in children
    ]
    assert shown["offered"] is True
    assert shown["excluded"] == []
    assert [c["task_id"] for c in shown["returning"]] == [c["task_id"] for c in children]
    assert [c["title"] for c in shown["returning"]] == [
        "First piece",
        "Second piece",
        "Third piece",
    ]
    first = shown["returning"][0]["text"]
    assert (first["title"], first["body"]) == (
        "First piece",
        "Do the first piece.\n\n- [ ] it works",
    )


def test_a_child_the_user_cancelled_before_the_parent_is_not_listed_at_all(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)
    [first, second, third] = children_of(client, run)
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    shown = plan_of(client, run)

    assert get_run(client, first["id"])["cancelled_by"] == "user"
    assert [c["task_id"] for c in shown["returning"]] == [second["task_id"], third["task_id"]]
    assert shown["excluded"] == []


def test_children_whose_task_is_done_deleted_or_has_a_later_run_are_excluded_with_their_codes(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    task_edited(client, first["task_id"], column="done")
    with Session(client.app.state.engine) as db:
        later = Run(
            task_id=second["task_id"],
            workflow_id="child",
            workflow_name="Child",
            workflow={},
            task_title="Second piece",
            state="completed",
        )
        db.add(later)
        db.delete(db.get(Task, third["task_id"]))
        db.commit()

    shown = plan_of(client, run)

    assert shown["returning"] == []
    reasons = excluded_by_task(shown)
    assert reasons[first["task_id"]]["code"] == "task_done"
    assert reasons[second["task_id"]]["code"] == "later_run"
    assert reasons[third["task_id"]]["code"] == "task_deleted"
    assert all(r["message"] for r in reasons.values())


def test_a_child_stacked_on_one_that_stays_cancelled_is_excluded_as_building_on_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    plan = blocked_flow_items(None, 0, 1)
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude, plan)
    task_edited(client, first["task_id"], column="done")
    with Session(client.app.state.engine) as db:
        number = rotate_numbers(client, db.get(Task, first["task_id"]).project_id)

    shown = plan_of(client, run)

    for child in shown["excluded"]:
        assert child["task_number"] == number[child["task_id"]]
    built_on = excluded_by_task(shown)[second["task_id"]]
    assert built_on["blocker_task_number"] == number[first["task_id"]]

    assert shown["returning"] == []
    reasons = excluded_by_task(shown)
    assert reasons[first["task_id"]]["code"] == "task_done"
    assert reasons[second["task_id"]]["code"] == "builds_on_cancelled"
    assert reasons[second["task_id"]]["blocker_task_id"] == first["task_id"]
    assert "First piece" in reasons[second["task_id"]]["message"]
    assert reasons[third["task_id"]]["code"] == "builds_on_cancelled"
    assert reasons[third["task_id"]]["blocker_task_id"] == second["task_id"]


def test_children_at_the_track_gate_at_a_made_merge_or_with_a_moved_issue_are_excluded(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude)
    cancelled_at(client, first["id"], "cdeck:track", "gate")
    cancelled_at(client, second["id"], "merge", "merge", output={"merge_commit": "abc"})
    edited(client, third["id"], issue_number=7)

    shown = plan_of(client, run)

    assert shown["returning"] == []
    reasons = excluded_by_task(shown)
    assert reasons[first["task_id"]]["code"] == "track_change_gate"
    assert reasons[second["task_id"]]["code"] == "merge_made"
    assert reasons[third["task_id"]]["code"] == "issue_moved"


def test_a_stacked_chain_of_blocker_cancelled_children_whose_blockers_all_return_is_listed_whole(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    plan = blocked_flow_items(None, 0, 1)
    run, (first, second, third) = cancelled_parent(client, tmp_path, workflows, claude, plan)
    edited(client, second["id"], cancelled_by="blocker_cancelled")
    edited(client, third["id"], cancelled_by="blocker_cancelled")

    shown = plan_of(client, run)

    assert [c["task_id"] for c in shown["returning"]] == [
        first["task_id"],
        second["task_id"],
        third["task_id"],
    ]
    assert shown["excluded"] == []


def test_a_parent_at_a_join_with_no_parent_cancelled_child_is_not_offered_a_retry(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, children = cancelled_parent(client, tmp_path, workflows, claude)
    for child in children:
        edited(client, child["id"], cancelled_by="user")

    shown = plan_of(client, run)

    assert shown["offered"] is False
    assert shown["returning"] == []
    assert shown["excluded"] == []
