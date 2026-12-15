from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def make_project(client: TestClient, tmp_path: Path, name: str = "alpha", **extra) -> dict:
    response = client.post(
        "/api/projects", json={"name": name, "working_dir": str(tmp_path), **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_project_without_github_repo(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert project["name"] == "alpha"
    assert project["working_dir"] == str(tmp_path)
    assert project["github_repo"] is None
    assert project["archived"] is False


def test_create_project_with_github_repo(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo="razorblade23/cdeck")

    assert project["github_repo"] == "razorblade23/cdeck"


def test_list_is_empty_on_fresh_install(client: TestClient) -> None:
    assert client.get("/api/projects").json() == []


def test_list_returns_created_projects(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "alpha")
    make_project(client, tmp_path, "beta")

    names = [p["name"] for p in client.get("/api/projects").json()]

    assert sorted(names) == ["alpha", "beta"]


@pytest.mark.parametrize("bad", ["relative/dir", "", "~/x"])
def test_relative_working_dir_is_refused(client: TestClient, bad: str) -> None:
    response = client.post("/api/projects", json={"name": "p", "working_dir": bad})

    assert response.status_code == 422


def test_missing_working_dir_is_refused(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/projects", json={"name": "p", "working_dir": str(tmp_path / "nope")}
    )

    assert response.status_code == 422


def test_working_dir_that_is_a_file_is_refused(client: TestClient, tmp_path: Path) -> None:
    file = tmp_path / "f.txt"
    file.write_text("x")

    response = client.post("/api/projects", json={"name": "p", "working_dir": str(file)})

    assert response.status_code == 422


@pytest.mark.parametrize("bad", ["cdeck", "a/b/c", "/name", "owner/", "ow ner/name", ""])
def test_malformed_github_repo_is_refused(client: TestClient, tmp_path: Path, bad: str) -> None:
    response = client.post(
        "/api/projects", json={"name": "p", "working_dir": str(tmp_path), "github_repo": bad}
    )

    assert response.status_code == 422


def test_empty_name_is_refused(client: TestClient, tmp_path: Path) -> None:
    response = client.post("/api/projects", json={"name": "  ", "working_dir": str(tmp_path)})

    assert response.status_code == 422


def test_duplicate_name_is_refused(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "alpha")

    response = client.post("/api/projects", json={"name": "alpha", "working_dir": str(tmp_path)})

    assert response.status_code == 422
    assert len(client.get("/api/projects").json()) == 1


def test_edit_project(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    other = tmp_path / "moved"
    other.mkdir()

    response = client.patch(
        f"/api/projects/{project['id']}",
        json={"name": "renamed", "working_dir": str(other), "github_repo": "o/n"},
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["working_dir"], body["github_repo"]) == (
        "renamed",
        str(other),
        "o/n",
    )
    assert client.get("/api/projects").json()[0]["name"] == "renamed"


def test_edit_can_clear_github_repo(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo="o/n")

    response = client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})

    assert response.json()["github_repo"] is None


def test_edit_leaves_omitted_fields_alone(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo="o/n")

    response = client.patch(f"/api/projects/{project['id']}", json={"name": "x"})

    assert response.json()["github_repo"] == "o/n"
    assert response.json()["working_dir"] == str(tmp_path)


def test_edit_validates_like_create(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "alpha")
    make_project(client, tmp_path, "beta")
    url = f"/api/projects/{project['id']}"

    assert client.patch(url, json={"working_dir": "relative"}).status_code == 422
    assert client.patch(url, json={"working_dir": str(tmp_path / "nope")}).status_code == 422
    assert client.patch(url, json={"github_repo": "bad"}).status_code == 422
    assert client.patch(url, json={"name": "beta"}).status_code == 422


def test_edit_keeping_own_name_is_fine(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "alpha")

    response = client.patch(f"/api/projects/{project['id']}", json={"name": "alpha"})

    assert response.status_code == 200


def test_edit_unknown_project_is_404(client: TestClient) -> None:
    assert client.patch("/api/projects/999", json={"name": "x"}).status_code == 404


def test_new_project_has_no_colour(client: TestClient, tmp_path: Path) -> None:
    assert make_project(client, tmp_path)["colour"] is None


def test_colour_is_set_and_read_back_through_the_list(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = client.patch(f"/api/projects/{project['id']}", json={"colour": "#12abef"})

    assert response.status_code == 200, response.text
    assert response.json()["colour"] == "#12abef"
    assert [p["colour"] for p in client.get("/api/projects").json()] == ["#12abef"]


def test_colour_is_stored_in_lowercase(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = client.patch(f"/api/projects/{project['id']}", json={"colour": "#ABCDEF"})

    assert response.json()["colour"] == "#abcdef"


@pytest.mark.parametrize("colour", ["red", "#fff", "#12345g", "", "#1234567", "#123456\n"])
def test_a_bad_colour_is_rejected(client: TestClient, tmp_path: Path, colour: str) -> None:
    project = make_project(client, tmp_path)
    client.patch(f"/api/projects/{project['id']}", json={"colour": "#112233"})

    response = client.patch(f"/api/projects/{project['id']}", json={"colour": colour})

    assert response.status_code == 422
    assert client.get("/api/projects").json()[0]["colour"] == "#112233"


def test_other_edits_leave_the_colour_alone(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    client.patch(f"/api/projects/{project['id']}", json={"colour": "#112233"})

    for body in ({"name": "beta"}, {"colour": None}):
        response = client.patch(f"/api/projects/{project['id']}", json=body)
        assert response.json()["colour"] == "#112233"
