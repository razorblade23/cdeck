from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project


def make_task(client: TestClient, project_id: int, title: str = "t", **extra) -> dict:
    response = client.post(f"/api/projects/{project_id}/tasks", json={"title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def board(client: TestClient, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/board")
    assert response.status_code == 200, response.text
    return response.json()


def titles(tasks: list[dict]) -> list[str]:
    return [t["title"] for t in tasks]


def test_fresh_board_has_four_empty_columns(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    state = board(client, project["id"])
    assert {k: state[k] for k in ("now", "next", "later", "done")} == {
        "now": [],
        "next": [],
        "later": [],
        "done": [],
    }


def test_board_of_unknown_project_is_404(client: TestClient) -> None:
    assert client.get("/api/projects/999/board").status_code == 404


def test_create_task_with_title_and_body(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    task = make_task(client, project["id"], "Write docs", body="# Notes", column="next")

    assert task["title"] == "Write docs"
    assert task["body"] == "# Notes"
    assert task["column"] == "next"
    assert task["project_id"] == project["id"]


def test_body_is_optional_and_column_defaults_to_later(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    task = make_task(client, project["id"], "x")

    assert task["body"] is None
    assert task["column"] == "later"


def test_new_tasks_land_at_the_bottom_of_their_column(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    pid = project["id"]

    make_task(client, pid, "first", column="next")
    make_task(client, pid, "second", column="next")
    make_task(client, pid, "other", column="later")
    make_task(client, pid, "third", column="next")

    data = board(client, pid)
    assert titles(data["next"]) == ["first", "second", "third"]
    assert titles(data["later"]) == ["other"]


def test_board_groups_tasks_in_all_four_columns(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    pid = project["id"]
    for column in ("now", "next", "later", "done"):
        make_task(client, pid, column, column=column)

    data = board(client, pid)

    for column in ("now", "next", "later", "done"):
        assert titles(data[column]) == [column]


def test_board_only_shows_its_own_projects_tasks(client: TestClient, tmp_path: Path) -> None:
    a = make_project(client, tmp_path, "a")
    b = make_project(client, tmp_path, "b")
    make_task(client, a["id"], "in a")

    assert board(client, b["id"])["later"] == []


def test_empty_title_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    for title in ("", "   "):
        response = client.post(f"/api/projects/{project['id']}/tasks", json={"title": title})
        assert response.status_code == 422


def test_missing_title_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert client.post(f"/api/projects/{project['id']}/tasks", json={}).status_code == 422


def test_unknown_column_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = client.post(
        f"/api/projects/{project['id']}/tasks", json={"title": "x", "column": "soon"}
    )

    assert response.status_code == 422


def test_create_task_in_unknown_project_is_404(client: TestClient) -> None:
    assert client.post("/api/projects/999/tasks", json={"title": "x"}).status_code == 404


def test_fetch_task(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "x", body="b")

    fetched = client.get(f"/api/tasks/{task['id']}")

    assert fetched.status_code == 200
    assert fetched.json() == task


def test_fetch_unknown_task_is_404(client: TestClient) -> None:
    assert client.get("/api/tasks/999").status_code == 404


def test_update_title_and_body(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "old", body="old body")

    response = client.patch(f"/api/tasks/{task['id']}", json={"title": "new", "body": "new body"})

    assert response.status_code == 200
    assert response.json()["title"] == "new"
    assert client.get(f"/api/tasks/{task['id']}").json()["body"] == "new body"


def test_update_only_body_keeps_title_and_can_clear_body(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "keep", body="b")

    client.patch(f"/api/tasks/{task['id']}", json={"body": None})

    fetched = client.get(f"/api/tasks/{task['id']}").json()
    assert fetched["title"] == "keep"
    assert fetched["body"] is None


def test_update_to_empty_title_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "keep")

    assert client.patch(f"/api/tasks/{task['id']}", json={"title": " "}).status_code == 422
    assert client.get(f"/api/tasks/{task['id']}").json()["title"] == "keep"


def test_update_unknown_task_is_404(client: TestClient) -> None:
    assert client.patch("/api/tasks/999", json={"title": "x"}).status_code == 404


def test_update_keeps_column_and_order(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    pid = project["id"]
    first = make_task(client, pid, "first", column="next")
    make_task(client, pid, "second", column="next")

    client.patch(f"/api/tasks/{first['id']}", json={"title": "renamed"})

    assert titles(board(client, pid)["next"]) == ["renamed", "second"]


def test_project_cannot_be_changed_by_update(client: TestClient, tmp_path: Path) -> None:
    a = make_project(client, tmp_path, "a")
    b = make_project(client, tmp_path, "b")
    task = make_task(client, a["id"], "stay")

    client.patch(f"/api/tasks/{task['id']}", json={"title": "still", "project_id": b["id"]})

    assert client.get(f"/api/tasks/{task['id']}").json()["project_id"] == a["id"]
    assert board(client, b["id"])["later"] == []
    assert titles(board(client, a["id"])["later"]) == ["still"]


def test_delete_task_for_good(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    pid = project["id"]
    keep = make_task(client, pid, "keep")
    gone = make_task(client, pid, "gone")

    response = client.delete(f"/api/tasks/{gone['id']}")

    assert response.status_code == 204
    assert client.get(f"/api/tasks/{gone['id']}").status_code == 404
    assert titles(board(client, pid)["later"]) == [keep["title"]]
    assert client.delete(f"/api/tasks/{gone['id']}").status_code == 404
