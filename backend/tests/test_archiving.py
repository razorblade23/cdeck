from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import board, make_task


def archive(client: TestClient, project_id: int):
    return client.post(f"/api/projects/{project_id}/archive")


def unarchive(client: TestClient, project_id: int):
    return client.post(f"/api/projects/{project_id}/unarchive")


def names(client: TestClient, **params) -> list[str]:
    response = client.get("/api/projects", params=params)
    assert response.status_code == 200
    return [p["name"] for p in response.json()]


def test_archived_project_leaves_the_default_list_and_shows_in_the_archived_list(
    client: TestClient, tmp_path: Path
) -> None:
    keep = make_project(client, tmp_path, "keep")
    old = make_project(client, tmp_path, "old")

    response = archive(client, old["id"])

    assert response.status_code == 200
    assert response.json()["archived"] is True
    assert names(client) == ["keep"]
    assert names(client, archived="true") == ["old"]
    assert keep["archived"] is False


def test_archive_is_refused_while_a_task_is_in_now(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    make_task(client, project["id"], "busy", column="now")

    response = archive(client, project["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "project_has_task_in_now"
    assert names(client) == ["alpha"]


def test_archive_ignores_now_tasks_of_other_projects(client: TestClient, tmp_path: Path) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")
    make_task(client, other["id"], "busy", column="now")

    assert archive(client, mine["id"]).status_code == 200


def test_an_archived_projects_settings_can_still_be_saved(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    archive(client, project["id"])

    response = client.patch(f"/api/projects/{project['id']}", json={"name": "renamed"})

    assert response.status_code == 200
    assert response.json()["name"] == "renamed"
    assert response.json()["archived"] is True


def test_creating_a_task_in_an_archived_project_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    archive(client, project["id"])

    response = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "x"})

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"


def test_moving_a_task_in_an_archived_project_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "a", column="later")
    archive(client, project["id"])

    response = client.post(f"/api/tasks/{task['id']}/move", json={"column": "next", "position": 0})

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"


def test_unarchive_brings_back_the_project_and_its_tasks_unchanged(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    pid = project["id"]
    make_task(client, pid, "a", column="next")
    make_task(client, pid, "b", column="next")
    make_task(client, pid, "c", column="later")
    before = board(client, pid)
    archive(client, pid)

    response = unarchive(client, pid)

    assert response.status_code == 200
    assert response.json()["archived"] is False
    assert names(client) == ["alpha"]
    assert names(client, archived="true") == []
    assert board(client, pid) == before
    make_task(client, pid, "again")  # no longer frozen


def test_archive_and_unarchive_are_idempotent(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert unarchive(client, project["id"]).status_code == 200
    assert archive(client, project["id"]).status_code == 200
    assert archive(client, project["id"]).status_code == 200


def test_archiving_an_unknown_project_is_404(client: TestClient) -> None:
    assert archive(client, 999).status_code == 404
    assert unarchive(client, 999).status_code == 404


def test_board_of_an_archived_project_is_refused_until_unarchived(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    make_task(client, project["id"], "a", column="next")
    archive(client, project["id"])

    response = client.get(f"/api/projects/{project['id']}/board")

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"
    unarchive(client, project["id"])
    assert client.get(f"/api/projects/{project['id']}/board").status_code == 200


def test_reading_a_task_of_an_archived_project_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "a", column="later")
    archive(client, project["id"])

    response = client.get(f"/api/tasks/{task['id']}")

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"
    unarchive(client, project["id"])
    assert client.get(f"/api/tasks/{task['id']}").status_code == 200


def test_archiving_leaves_other_projects_boards_and_the_now_strip_alone(
    client: TestClient, tmp_path: Path
) -> None:
    old = make_project(client, tmp_path, "old")
    live = make_project(client, tmp_path, "live")
    make_task(client, old["id"], "hidden", column="later")
    make_task(client, live["id"], "busy", column="now")
    archive(client, old["id"])

    state = board(client, live["id"])

    assert [t["title"] for t in state["now"]] == ["busy"]
