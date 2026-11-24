from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import board, make_task, titles


def move(client: TestClient, task_id: int, column: str, position: int):
    return client.post(f"/api/tasks/{task_id}/move", json={"column": column, "position": position})


def test_move_within_column_reorders_and_persists(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a", column="next")
    make_task(client, pid, "b", column="next")
    make_task(client, pid, "c", column="next")

    response = move(client, a["id"], "next", 2)

    assert response.status_code == 200
    assert response.json()["column"] == "next"
    assert titles(board(client, pid)["next"]) == ["b", "c", "a"]
    assert titles(board(client, pid)["next"]) == ["b", "c", "a"]


def test_move_up_within_column(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "a", column="later")
    make_task(client, pid, "b", column="later")
    c = make_task(client, pid, "c", column="later")

    move(client, c["id"], "later", 0)

    assert titles(board(client, pid)["later"]) == ["c", "a", "b"]


def test_move_between_columns_inserts_and_closes_gap(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "n1", column="next")
    n2 = make_task(client, pid, "n2", column="next")
    make_task(client, pid, "n3", column="next")
    make_task(client, pid, "l1", column="later")
    make_task(client, pid, "l2", column="later")

    response = move(client, n2["id"], "later", 1)

    assert response.status_code == 200
    assert response.json()["column"] == "later"
    state = board(client, pid)
    assert titles(state["next"]) == ["n1", "n3"]
    assert titles(state["later"]) == ["l1", "n2", "l2"]
    # Further moves still land in the right place after the renumbering.
    move(client, state["next"][0]["id"], "later", 0)
    assert titles(board(client, pid)["later"]) == ["n1", "l1", "n2", "l2"]
    # New Tasks still go to the bottom.
    make_task(client, pid, "new", column="later")
    assert titles(board(client, pid)["later"])[-1] == "new"


def test_position_past_the_end_means_the_bottom(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a", column="next")
    make_task(client, pid, "b", column="next")
    make_task(client, pid, "x", column="later")

    move(client, a["id"], "later", 99)
    assert titles(board(client, pid)["later"]) == ["x", "a"]

    move(client, board(client, pid)["next"][0]["id"], "next", 99)
    assert titles(board(client, pid)["next"]) == ["b"]


def test_move_into_empty_column(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a", column="next")

    move(client, a["id"], "later", 0)

    state = board(client, pid)
    assert titles(state["later"]) == ["a"]
    assert state["next"] == []


def test_move_unknown_task_is_404(client: TestClient) -> None:
    assert move(client, 999, "next", 0).status_code == 404


def test_move_with_unknown_column_or_negative_position_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a")

    assert move(client, a["id"], "nowhere", 0).status_code == 422
    assert move(client, a["id"], "next", -1).status_code == 422


def test_move_does_not_disturb_other_projects(client: TestClient, tmp_path: Path) -> None:
    p1 = make_project(client, tmp_path, name="one")["id"]
    p2 = make_project(client, tmp_path, name="two")["id"]
    a = make_task(client, p1, "a", column="next")
    make_task(client, p1, "b", column="next")
    make_task(client, p2, "x", column="next")
    make_task(client, p2, "y", column="next")

    move(client, a["id"], "next", 1)

    assert titles(board(client, p1)["next"]) == ["b", "a"]
    assert titles(board(client, p2)["next"]) == ["x", "y"]
