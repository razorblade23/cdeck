"""`task.number`, which `T-42` means: stored beside the id and given with it (T-1011, slice 1)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session
from task_numbers import rotate_numbers
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task

from cdeck.board import claims
from cdeck.board.models import Task
from cdeck.workflows import task_creating
from cdeck.workflows.models import Run


@pytest.fixture
def atlas(client: TestClient, tmp_path: Path) -> dict:
    return make_project(client, tmp_path, "atlas")


def read(client: TestClient, path: str):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def add_run(client: TestClient, task_id: int, **fields) -> int:
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task_id,
            workflow_id="chart",
            workflow_name="Chart",
            workflow={"steps": []},
            task_title="Draw the map",
            **fields,
        )
        db.add(run)
        db.commit()
        return run.id


def add_blocker(client: TestClient, task_id: int, blocker_id: int) -> None:
    response = client.post(f"/api/tasks/{task_id}/blockers", json={"blocker_id": blocker_id})
    assert response.status_code < 300, response.text


def test_a_new_task_is_numbered_by_its_id(client: TestClient, atlas: dict) -> None:
    task = make_task(client, atlas["id"])

    assert task["number"] == task["id"]
    assert read(client, f"/api/tasks/{task['id']}")["number"] == task["id"]


def test_a_task_sync_adds_is_numbered_by_its_id(client: TestClient, github, tmp_path: Path) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 7, "from GitHub")

    assert client.post(f"/api/projects/{project['id']}/sync").status_code == 200

    [task] = board(client, project["id"])["later"]
    assert task["number"] == task["id"]


def test_a_task_a_runs_step_makes_is_numbered_by_its_id(client: TestClient, atlas: dict) -> None:
    make_task(client, atlas["id"], "other")
    parent = make_task(client, atlas["id"], "parent")
    number = rotate_numbers(client, atlas["id"])
    items = [task_creating.Item("Draw the coast", "", ())]

    with Session(client.app.state.engine) as db:
        task = db.get(Task, parent["id"])
        [made] = task_creating.write(db, 1, task, "split", {}, items)
        db.commit()

    child = read(client, f"/api/tasks/{made['task_id']}")
    assert child["number"] == child["id"]
    assert (child["parent_id"], child["parent_number"]) == (parent["id"], number[parent["id"]])


def test_a_task_is_found_by_its_number(client: TestClient, atlas: dict) -> None:
    first = make_task(client, atlas["id"], "first")
    second = make_task(client, atlas["id"], "second")
    rotate_numbers(client, atlas["id"])

    found = read(client, f"/api/projects/{atlas['id']}/tasks/by-number/{first['id']}")

    assert (found["id"], found["number"]) == (second["id"], first["id"])


def test_an_unknown_number_is_never_read_as_an_id(
    client: TestClient, atlas: dict, tmp_path: Path
) -> None:
    other = make_project(client, tmp_path, "borealis")
    mine = make_task(client, atlas["id"], "mine")
    theirs = make_task(client, other["id"], "theirs")
    with client.app.state.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE task SET number = 900 WHERE id = ?", (mine["id"],))

    # The id of a Task of this Project, and the number of one of another.
    for number in (mine["id"], theirs["id"]):
        response = client.get(f"/api/projects/{atlas['id']}/tasks/by-number/{number}")
        assert response.status_code == 404, response.text
        assert response.json()["reason"] == "task_not_found"


def test_the_tasks_a_task_names_come_with_their_numbers(client: TestClient, atlas: dict) -> None:
    parent = make_task(client, atlas["id"], "parent")
    child = make_task(client, atlas["id"], "child", parent_id=parent["id"])
    blocker = make_task(client, atlas["id"], "blocker", parent_id=parent["id"])
    add_blocker(client, child["id"], blocker["id"])
    number = rotate_numbers(client, atlas["id"])

    top = read(client, f"/api/tasks/{parent['id']}")
    below = read(client, f"/api/tasks/{child['id']}")

    assert [(c["id"], c["number"]) for c in top["children"]] == [
        (t["id"], number[t["id"]]) for t in (child, blocker)
    ]
    assert top["blocked_child_numbers"] == [number[child["id"]]]
    assert below["number"] == number[child["id"]]
    assert below["parent_number"] == number[parent["id"]]
    assert below["ancestor_numbers"] == [number[parent["id"]]]
    assert [a["number"] for a in below["ancestors"]] == [number[parent["id"]]]
    [held] = below["blocked_by"]
    assert (held["number"], held["parent_number"]) == (
        number[blocker["id"]],
        number[parent["id"]],
    )
    assert read(client, f"/api/tasks/{blocker['id']}")["blocks"][0]["number"] == number[child["id"]]


def test_a_claim_names_its_holder_by_number_too(client: TestClient, atlas: dict) -> None:
    holder = make_task(client, atlas["id"], "holder")
    held = make_task(client, atlas["id"], "held")
    number = rotate_numbers(client, atlas["id"])
    with Session(client.app.state.engine) as db:
        db.add(claims.TaskClaim(task_id=held["id"], holder_task_id=holder["id"], session_key="k"))
        db.commit()

        claim = claims.read_claims(db, [held["id"]], None)[held["id"]]

    assert claim.holder_task_number == number[holder["id"]]


def test_notes_runs_and_the_desk_give_the_number(client: TestClient, atlas: dict) -> None:
    make_task(client, atlas["id"], "other")
    task = make_task(client, atlas["id"], "Draw the map")
    number = rotate_numbers(client, atlas["id"])
    expected = (task["id"], number[task["id"]])
    note = client.post(f"/api/tasks/{task['id']}/notes", json={"text": "north first"})
    run_id = add_run(client, task["id"], state="failed")

    def pair(found: dict) -> tuple[int, int]:
        return found["task_id"], found["task_number"]

    assert pair(note.json()) == expected
    assert pair(read(client, f"/api/tasks/{task['id']}/notes")[0]) == expected
    assert pair(read(client, f"/api/runs/{run_id}")) == expected
    assert pair(read(client, f"/api/projects/{atlas['id']}/runs")[0]) == expected
    assert pair(read(client, f"/api/projects/{atlas['id']}/run-summaries")[0]) == expected
    assert pair(read(client, "/api/desk")["needs_you"][0]) == expected
    picks = read(client, f"/api/projects/{atlas['id']}/track-picks")
    assert {pair(p) for p in picks} == set(number.items())


def test_a_refusal_gives_the_numbers_of_the_tasks_it_names(client: TestClient, atlas: dict) -> None:
    parent = make_task(client, atlas["id"], "parent")
    child = make_task(client, atlas["id"], "child", parent_id=parent["id"])
    number = rotate_numbers(client, atlas["id"])

    refused = client.post(f"/api/tasks/{parent['id']}/move", json={"column": "done", "position": 0})

    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert (body["task_id"], body["task_number"]) == (parent["id"], number[parent["id"]])
    [listed] = body["children"]
    assert (listed["id"], listed["number"]) == (child["id"], number[child["id"]])
    assert read(client, f"/api/tasks/{child['id']}")["column"] == "later"


def test_a_dropped_blocker_keeps_its_number_once_deleted(client: TestClient, atlas: dict) -> None:
    blocker = make_task(client, atlas["id"], "blocker")
    waiting = make_task(client, atlas["id"], "waiting")
    add_blocker(client, waiting["id"], blocker["id"])
    number = rotate_numbers(client, atlas["id"])
    run_id = add_run(client, waiting["id"])
    client.post(f"/api/tasks/{blocker['id']}/labels", json={"name": "wontfix"})
    move = {"column": "done", "position": 0}

    refused = client.post(f"/api/tasks/{blocker['id']}/move", json=move)

    assert refused.status_code == 409, refused.text
    [named] = refused.json()["runs"]
    assert (named["task_id"], named["task_number"]) == (waiting["id"], number[waiting["id"]])
    moved = client.post(
        f"/api/tasks/{blocker['id']}/move", json={**move, "runs_answered": [run_id]}
    )
    assert moved.status_code == 200, moved.text
    assert client.delete(f"/api/tasks/{blocker['id']}").status_code == 204
    run = read(client, f"/api/runs/{run_id}")
    assert (run["dropped_blocker_id"], run["dropped_blocker_number"]) == (
        blocker["id"],
        number[blocker["id"]],
    )
    assert read(client, f"/api/tasks/{waiting['id']}")["number"] == number[waiting["id"]]
