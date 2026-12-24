"""`task.number`, which `T-42` means: stored beside the id and given with it (T-1011, slice 1)."""

from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from project_draft_helpers import INDEXING, TRACKS, make_almanac, submitted, summary_of
from sqlmodel import Session
from task_numbers import rotate_numbers
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task
from track_helpers import assess
from workflow_helpers import minimal
from worktree_helpers import updated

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


def test_the_choices_of_parent_and_blocker_and_an_edited_note_give_the_number(
    client: TestClient, atlas: dict
) -> None:
    make_task(client, atlas["id"], "other")
    task = make_task(client, atlas["id"], "task")
    number = rotate_numbers(client, atlas["id"])
    others = {(i, n) for i, n in number.items() if i != task["id"]}

    for choices in ("parent-choices", "blocker-choices"):
        found = read(client, f"/api/tasks/{task['id']}/{choices}")
        assert {(c["id"], c["number"]) for c in found} == others
    note = client.post(f"/api/tasks/{task['id']}/notes", json={"text": "north"}).json()
    edited = client.patch(f"/api/notes/{note['id']}", json={"text": "south"})

    assert edited.status_code == 200, edited.text
    assert edited.json()["task_number"] == number[task["id"]]


def test_a_link_to_the_run_of_a_deleted_task_has_no_number(client: TestClient, atlas: dict) -> None:
    parent = make_task(client, atlas["id"], "parent")
    child = make_task(client, atlas["id"], "child")
    number = rotate_numbers(client, atlas["id"])
    run_id = add_run(client, parent["id"], state="failed")
    add_run(client, child["id"], state="failed", parent_run_id=run_id)

    [link] = read(client, f"/api/runs/{run_id}")["children"]
    assert (link["task_id"], link["task_number"]) == (child["id"], number[child["id"]])

    with Session(client.app.state.engine) as db:
        db.delete(db.get(Task, child["id"]))
        db.commit()
    [link] = read(client, f"/api/runs/{run_id}")["children"]
    assert (link["task_id"], link["task_number"]) == (child["id"], None)


def test_live_sessions_and_the_busy_refusal_give_the_number(
    client: TestClient, session_host: FakeSessionHost, atlas: dict
) -> None:
    updated(client, atlas["id"], parallel_sessions=False)
    holder = make_task(client, atlas["id"], "holder")
    wanted = make_task(client, atlas["id"], "wanted")
    number = rotate_numbers(client, atlas["id"])
    session_host.open(holder["id"])

    [live] = read(client, "/api/sessions")
    refused = client.post(f"/api/tasks/{wanted['id']}/start", json={})

    assert (live["task_id"], live["task_number"]) == (holder["id"], number[holder["id"]])
    assert refused.status_code == 409, refused.text
    [held] = refused.json()["holding_tasks"]
    assert (held["id"], held["number"]) == (holder["id"], number[holder["id"]])


def test_a_projects_draft_and_what_it_moves_give_the_number(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    almanac = make_almanac(client, tmp_path, workflows)
    author = make_task(client, almanac["id"], "Sort out the rules")
    moving = make_task(client, almanac["id"], "Index the sources")
    assert assess(client, moving["id"], kind="research", areas=["index"]).status_code == 200
    number = rotate_numbers(client, almanac["id"])
    headers = {"X-Cdeck-Author": "agent", "X-Cdeck-Session": str(author["id"])}
    tracks = [TRACKS[0], INDEXING, TRACKS[1], TRACKS[3]]

    draft = submitted(client, almanac, headers, tracks=tracks)

    assert (draft["task_id"], draft["task_number"]) == (author["id"], number[author["id"]])
    [move] = summary_of(client, almanac)["moves"]
    assert (move["task_id"], move["task_number"]) == (moving["id"], number[moving["id"]])


def test_a_workflows_draft_gives_the_number(
    client: TestClient, atlas: dict, workflows: Path
) -> None:
    make_task(client, atlas["id"], "other")
    author = make_task(client, atlas["id"], "author")
    number = rotate_numbers(client, atlas["id"])
    headers = {"X-Cdeck-Author": "agent", "X-Cdeck-Session": str(author["id"])}

    minimal(workflows, "dig", "atlas")
    text = (workflows / "dig.yaml").read_text() + "# changed\n"
    response = client.post(
        "/api/workflow-drafts",
        json={"id": "fresh", "text": text, "reason": "Because."},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    draft = response.json()
    assert (draft["task_id"], draft["task_number"]) == (author["id"], number[author["id"]])


def test_the_plans_of_run_next_and_run_children_give_the_numbers(
    client: TestClient, atlas: dict, workflows: Path
) -> None:
    minimal(workflows, "tri", "atlas")
    parent = make_task(client, atlas["id"], "parent", column="next")
    first = make_task(client, atlas["id"], "first", parent_id=parent["id"])
    second = make_task(client, atlas["id"], "second", parent_id=parent["id"])
    for child in (first, second):
        label = {"name": "ready-for-agent"}
        assert client.post(f"/api/tasks/{child['id']}/labels", json=label).status_code == 200
    add_blocker(client, second["id"], first["id"])
    number = rotate_numbers(client, atlas["id"])

    children = read(client, f"/api/tasks/{parent['id']}/run-children")
    queue = read(client, f"/api/projects/{atlas['id']}/run-next")

    assert (children["task_id"], children["task_number"]) == (parent["id"], number[parent["id"]])
    listed = {c["task_id"]: c for c in children["children"]}
    assert {i: c["task_number"] for i, c in listed.items()} == {
        t["id"]: number[t["id"]] for t in (first, second)
    }
    assert listed[second["id"]]["blocked_by_numbers"] == [number[first["id"]]]
    [left] = queue["left_out"]
    assert (left["task_id"], left["task_number"]) == (parent["id"], number[parent["id"]])
