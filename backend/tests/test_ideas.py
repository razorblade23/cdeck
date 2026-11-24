from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import board


def capture(client: TestClient, text: str = "an idea", **extra) -> dict:
    response = client.post("/api/ideas", json={"text": text, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def inbox(client: TestClient, **params) -> list[dict]:
    response = client.get("/api/ideas", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def texts(ideas: list[dict]) -> list[str]:
    return [i["text"] for i in ideas]


def test_capture_works_with_no_projects_at_all(client: TestClient) -> None:
    idea = capture(client, "first thought")

    assert idea["text"] == "first thought"
    assert idea["project_id"] is None
    assert idea["state"] == "open"
    assert texts(inbox(client)) == ["first thought"]


def test_capture_multiline_text_and_project(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    idea = capture(client, "line one\nline two", project_id=project["id"])

    assert idea["text"] == "line one\nline two"
    assert idea["project_id"] == project["id"]


def test_empty_text_is_refused(client: TestClient) -> None:
    assert client.post("/api/ideas", json={"text": ""}).status_code == 422
    assert client.post("/api/ideas", json={"text": "  \n "}).status_code == 422
    assert inbox(client) == []


def test_capture_for_unknown_project_is_404(client: TestClient) -> None:
    assert client.post("/api/ideas", json={"text": "x", "project_id": 999}).status_code == 404


def test_inbox_is_newest_first(client: TestClient) -> None:
    capture(client, "old")
    capture(client, "middle")
    capture(client, "new")

    assert texts(inbox(client)) == ["new", "middle", "old"]


def test_inbox_filters_by_project_and_by_no_project(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = make_project(client, tmp_path / "a", "a")
    b = make_project(client, tmp_path / "b", "b")
    capture(client, "in a", project_id=a["id"])
    capture(client, "in b", project_id=b["id"])
    capture(client, "loose")

    assert texts(inbox(client)) == ["loose", "in b", "in a"]
    assert texts(inbox(client, project_id=a["id"])) == ["in a"]
    assert texts(inbox(client, no_project="true")) == ["loose"]


def test_ideas_carry_project_name_and_archived_flag(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "alpha")
    capture(client, "tied", project_id=project["id"])
    capture(client, "loose")

    tied = inbox(client, project_id=project["id"])[0]
    assert tied["project_name"] == "alpha"
    assert tied["project_archived"] is False
    loose = inbox(client, no_project="true")[0]
    assert loose["project_name"] is None
    assert loose["project_archived"] is None


def test_update_text_and_project(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "draft")

    updated = client.patch(
        f"/api/ideas/{idea['id']}", json={"text": "final", "project_id": project["id"]}
    )

    assert updated.status_code == 200
    assert updated.json()["text"] == "final"
    assert updated.json()["project_id"] == project["id"]
    assert updated.json()["project_name"] == "alpha"


def test_update_can_clear_the_project(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "tied", project_id=project["id"])

    cleared = client.patch(f"/api/ideas/{idea['id']}", json={"project_id": None})

    assert cleared.status_code == 200
    assert cleared.json()["project_id"] is None
    assert cleared.json()["text"] == "tied"


def test_update_refuses_empty_text_and_unknown_things(client: TestClient) -> None:
    idea = capture(client)

    assert client.patch(f"/api/ideas/{idea['id']}", json={"text": " "}).status_code == 422
    assert client.patch(f"/api/ideas/{idea['id']}", json={"project_id": 999}).status_code == 404
    assert client.patch("/api/ideas/999", json={"text": "x"}).status_code == 404


def test_drop_removes_the_idea_from_the_inbox(client: TestClient) -> None:
    keep = capture(client, "keep")
    drop = capture(client, "drop me")

    response = client.post(f"/api/ideas/{drop['id']}/drop")

    assert response.status_code == 200
    assert response.json()["state"] == "dropped"
    assert [i["id"] for i in inbox(client)] == [keep["id"]]


def test_dropping_a_dropped_idea_is_409(client: TestClient) -> None:
    idea = capture(client)
    client.post(f"/api/ideas/{idea['id']}/drop")

    response = client.post(f"/api/ideas/{idea['id']}/drop")

    assert response.status_code == 409
    assert response.json()["reason"] == "idea_not_open"


def test_dropping_an_unknown_idea_is_404(client: TestClient) -> None:
    assert client.post("/api/ideas/999/drop").status_code == 404


def test_board_counts_open_ideas_tied_to_the_project(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = make_project(client, tmp_path / "a", "a")
    b = make_project(client, tmp_path / "b", "b")
    assert board(client, a["id"])["open_idea_count"] == 0

    capture(client, "one", project_id=a["id"])
    dropped = capture(client, "two", project_id=a["id"])
    capture(client, "three", project_id=a["id"])
    capture(client, "elsewhere", project_id=b["id"])
    capture(client, "loose")
    client.post(f"/api/ideas/{dropped['id']}/drop")

    assert board(client, a["id"])["open_idea_count"] == 2
    assert board(client, b["id"])["open_idea_count"] == 1
