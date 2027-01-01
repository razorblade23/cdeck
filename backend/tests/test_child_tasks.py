"""Parent Tasks and Child Tasks: setting a parent, the rules, the tree, and deletion (ADR-0036)."""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session
from test_projects import make_project
from test_tasks import board, make_task

from cdeck.workflows.models import Run, RunState

AGENT = {"X-Cdeck-Author": "agent"}


def set_parent(client: TestClient, task_id: int, parent_id: int | None, **kwargs):
    return client.put(f"/api/tasks/{task_id}/parent", json={"parent_id": parent_id}, **kwargs)


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def project(client: TestClient, tmp_path: Path, name: str = "p") -> int:
    return make_project(client, tmp_path, name=name)["id"]


def test_a_task_has_no_parent_or_children_at_first(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, project(client, tmp_path))

    assert task["parent_id"] is None
    assert task["ancestor_ids"] == [] and task["children"] == []
    assert task["child_progress"] is None


def test_a_task_is_put_under_a_parent_and_listed_with_its_column(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "spec")
    child = make_task(client, pid, "ticket", column="next")

    assert set_parent(client, child["id"], parent["id"]).json()["parent_id"] == parent["id"]

    shown = read(client, parent["id"])
    assert shown["children"] == [
        {
            "id": child["id"],
            "number": child["number"],
            "title": "ticket",
            "column": "later",
            "latest_run_state": None,
            "take_on": None,
        }
    ]
    assert shown["child_progress"] == {"done": 0, "total": 1}
    assert read(client, child["id"])["ancestor_ids"] == [parent["id"]]


def test_progress_counts_the_child_tasks_in_done(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    kids = [make_task(client, pid, f"k{i}", parent_id=parent["id"]) for i in range(3)]
    client.post(
        f"/api/tasks/{kids[0]['id']}/move",
        json={"column": "done", "position": 0},
    )

    assert read(client, parent["id"])["child_progress"] == {"done": 1, "total": 3}


def test_a_new_task_is_created_under_a_parent(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)

    child = make_task(client, pid, parent_id=parent["id"])

    assert child["parent_id"] == parent["id"]
    assert [c["id"] for c in read(client, parent["id"])["children"]] == [child["id"]]


def test_a_task_is_moved_to_another_parent_and_taken_out(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    one, two = make_task(client, pid, "one"), make_task(client, pid, "two")
    child = make_task(client, pid, parent_id=one["id"])

    set_parent(client, child["id"], two["id"])
    assert read(client, one["id"])["children"] == []
    assert [c["id"] for c in read(client, two["id"])["children"]] == [child["id"]]

    assert set_parent(client, child["id"], None).json()["parent_id"] is None
    assert read(client, two["id"])["children"] == []


def test_the_path_shows_every_level_above_with_the_top_one_first(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    top = make_task(client, pid)
    middle = make_task(client, pid, parent_id=top["id"])
    bottom = make_task(client, pid, parent_id=middle["id"])

    assert read(client, bottom["id"])["ancestor_ids"] == [top["id"], middle["id"]]
    assert read(client, middle["id"])["child_progress"] == {"done": 0, "total": 1}
    # The board gives the same, for a Card and for the Now strip alike.
    tasks = {t["id"]: t for t in board(client, pid)["later"]}
    assert [c["id"] for c in tasks[top["id"]]["children"]] == [middle["id"]]
    assert set(tasks) == {top["id"]}  # the others are inside it


def test_the_now_strip_carries_the_tree_too(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    child = make_task(client, pid, column="now", parent_id=parent["id"])

    (card,) = board(client, pid)["now"]

    assert card["id"] == child["id"]
    assert card["parent_id"] == parent["id"] and card["ancestor_ids"] == [parent["id"]]


def test_a_parent_from_another_project_is_refused_with_the_reason(
    client: TestClient, tmp_path: Path
) -> None:
    here, there = project(client, tmp_path, "here"), project(client, tmp_path, "there")
    task, other = make_task(client, here), make_task(client, there)

    refused = set_parent(client, task["id"], other["id"])

    assert refused.status_code == 422
    assert refused.json()["reason"] == "parent_other_project"
    assert "own Project" in refused.json()["message"]
    created = client.post(
        f"/api/projects/{here}/tasks", json={"title": "t", "parent_id": other["id"]}
    )
    assert created.status_code == 422
    assert board(client, here)["later"][0]["id"] == task["id"]
    assert len(board(client, here)["later"]) == 1


def test_loops_are_refused(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    top = make_task(client, pid)
    middle = make_task(client, pid, parent_id=top["id"])
    bottom = make_task(client, pid, parent_id=middle["id"])

    for task, parent in (
        (top["id"], top["id"]),
        (top["id"], bottom["id"]),
        (top["id"], middle["id"]),
    ):
        refused = set_parent(client, task, parent)
        assert refused.status_code == 422
        assert refused.json()["reason"] == "parent_loop"
    assert read(client, top["id"])["parent_id"] is None


def test_a_missing_parent_is_refused(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, project(client, tmp_path))

    assert set_parent(client, task["id"], 9999).status_code == 404
    assert set_parent(client, 9999, None).status_code == 404


def test_an_agent_may_set_parents(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent, child = make_task(client, pid), make_task(client, pid)

    assert set_parent(client, child["id"], parent["id"], headers=AGENT).status_code == 200


def test_deleting_a_parent_passes_its_children_to_its_own_parent(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    middle = make_task(client, pid, parent_id=parent["id"])
    leaf = make_task(client, pid, parent_id=middle["id"])

    assert client.delete(f"/api/tasks/{middle['id']}").status_code == 204

    assert read(client, leaf["id"])["parent_id"] == parent["id"]
    assert [c["id"] for c in read(client, parent["id"])["children"]] == [leaf["id"]]


def under_a_task_in_done(client: TestClient, pid: int) -> tuple[dict, dict]:
    """A Parent Task in Done and a Child Task of it, finished before it, that is open again."""
    parent = make_task(client, pid, "parent")
    child = make_task(client, pid, "child", parent_id=parent["id"])
    for task, column in ((child, "done"), (parent, "done"), (child, "now"), (child, "later")):
        move = {"column": column, "position": 0}
        assert client.post(f"/api/tasks/{task['id']}/move", json=move).status_code == 200
    return parent, child


def test_an_open_task_is_not_created_or_moved_under_a_parent_in_done(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    open_task = make_task(client, pid, "open")
    finished = make_task(client, pid, "finished")
    for task in (parent, finished):
        client.post(f"/api/tasks/{task['id']}/move", json={"column": "done", "position": 0})

    for headers in ({}, AGENT):
        created = client.post(
            f"/api/projects/{pid}/tasks",
            json={"title": "new", "parent_id": parent["id"]},
            headers=headers,
        )
        moved = set_parent(client, open_task["id"], parent["id"], headers=headers)
        assert (created.status_code, moved.status_code) == (422, 422)
        assert created.json()["reason"] == moved.json()["reason"] == "parent_in_done"
    assert read(client, open_task["id"])["parent_id"] is None
    assert len(client.get(f"/api/projects/{pid}/tasks").json()) == 3
    # One in Done may go under it.
    assert set_parent(client, finished["id"], parent["id"]).status_code == 200


def test_the_parents_in_done_are_not_offered(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    open_task = make_task(client, pid, "open")
    client.post(f"/api/tasks/{parent['id']}/move", json={"column": "done", "position": 0})

    offered = client.get(f"/api/tasks/{open_task['id']}/parent-choices").json()

    assert parent["id"] not in [c["id"] for c in offered]


def test_an_open_child_task_of_a_parent_in_done_has_a_card_in_later(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent, child = under_a_task_in_done(client, pid)

    shown = board(client, pid)

    assert [t["id"] for t in shown["later"]] == [child["id"]]
    assert shown["later"][0]["parent_id"] == parent["id"]
    assert shown["later"][0]["parent_title"] == "parent"
    assert [t["id"] for t in shown["done"]] == [parent["id"]]


def test_you_may_move_a_child_task_out_of_done_and_it_is_stored_as_open(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    for column in ("later", "next"):
        child = make_task(client, pid, "child", parent_id=parent["id"])
        client.post(f"/api/tasks/{child['id']}/move", json={"column": "done", "position": 0})

        reopened = client.post(
            f"/api/tasks/{child['id']}/move", json={"column": column, "position": 0}
        )

        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["column"] == "later"
        assert reopened.json()["finished_at"] is None
    assert [t["id"] for t in board(client, pid)["later"]] == [parent["id"]]


def add_run(client: TestClient, task_id: int, state: RunState) -> None:
    """Store a Run of the Task in this state, as the latest one."""
    with Session(client.app.state.engine) as db:
        db.add(
            Run(
                task_id=task_id,
                workflow_id="w",
                workflow_name="Work",
                workflow={},
                state=state,
                task_title="The task",
            )
        )
        db.commit()


def child_with_runs(client: TestClient, pid: int, parent_id: int, *states: RunState) -> int:
    child = make_task(client, pid, column="later", parent_id=parent_id)["id"]
    for state in states:
        add_run(client, child, state)
    return child


def test_each_child_task_is_listed_with_the_state_of_its_latest_run(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)["id"]
    expected = {
        child_with_runs(client, pid, parent): None,
        child_with_runs(client, pid, parent, "asking"): "asking",
        child_with_runs(client, pid, parent, "failed", "running"): "running",
        child_with_runs(client, pid, parent, "completed"): "completed",
    }

    listed = read(client, parent)["children"]

    assert {c["id"]: c["latest_run_state"] for c in listed} == expected
    on_board = client.get(f"/api/projects/{pid}/tasks").json()
    [from_list] = [t for t in on_board if t["id"] == parent]
    assert from_list["children"] == listed


def test_listing_tasks_reads_no_more_for_more_child_tasks(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)["id"]
    child_with_runs(client, pid, parent, "running")
    statements: list[str] = []

    def count() -> int:
        def seen(conn, cursor, statement: str, *args) -> None:
            statements.append(statement)

        statements.clear()
        event.listen(client.app.state.engine, "after_cursor_execute", seen)
        try:
            assert read(client, parent)["children"]
        finally:
            event.remove(client.app.state.engine, "after_cursor_execute", seen)
        return len(statements)

    with_one = count()
    for _ in range(4):
        child_with_runs(client, pid, parent, "failed", "queued")

    assert count() == with_one
