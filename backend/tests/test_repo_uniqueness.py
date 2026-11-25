"""A GitHub repo belongs to at most one Project, so an Issue never has two Tasks."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import sync_later_by_number
from test_archiving import archive
from test_dismissal import delete
from test_projects import make_project
from test_sync import numbers, sync
from test_tasks import board


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("repo", ["octo/alpha", "Octo/ALPHA"])
def test_creating_a_project_with_a_taken_repo_is_refused(
    client: TestClient, tmp_path: Path, archived: bool, repo: str
) -> None:
    owner = make_project(client, tmp_path, "alpha", github_repo="octo/alpha")
    if archived:
        archive(client, owner["id"])

    response = client.post(
        "/api/projects",
        json={"name": "beta", "working_dir": str(tmp_path), "github_repo": repo},
    )

    assert response.status_code == 422
    assert response.json()["reason"] == "github_repo_taken"
    assert "beta" not in [p["name"] for p in client.get("/api/projects").json()]


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("repo", ["octo/alpha", "Octo/ALPHA"])
@pytest.mark.parametrize("own_repo", ["octo/beta", None])
def test_changing_to_a_taken_repo_is_refused_and_changes_nothing(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    archived: bool,
    repo: str,
    own_repo: str | None,
) -> None:
    owner = make_project(client, tmp_path, "alpha", github_repo="octo/alpha")
    if archived:
        archive(client, owner["id"])
    project = make_project(client, tmp_path, "beta", github_repo=own_repo)
    if own_repo is not None:
        github.open_issue(own_repo, 1)
        github.open_issue(own_repo, 2)
        delete(client, sync_later_by_number(client, project["id"])[1]["id"])
    projects = client.get("/api/projects").json()
    before = board(client, project["id"])

    response = client.patch(
        f"/api/projects/{project['id']}", json={"name": "renamed", "github_repo": repo}
    )

    assert response.status_code == 422
    assert response.json()["reason"] == "github_repo_taken"
    assert client.get("/api/projects").json() == projects
    assert board(client, project["id"]) == before
    if own_repo is not None:  # the dismissal still holds
        sync(client, project["id"])
        assert numbers(board(client, project["id"])["later"]) == [2]


def test_a_repo_is_free_again_once_its_project_gives_it_up(
    client: TestClient, tmp_path: Path
) -> None:
    owner = make_project(client, tmp_path, "alpha", github_repo="octo/alpha")
    client.patch(f"/api/projects/{owner['id']}", json={"github_repo": None})

    taker = make_project(client, tmp_path, "beta", github_repo="Octo/Alpha")

    assert taker["github_repo"] == "Octo/Alpha"


def test_a_project_may_change_the_capitalisation_of_its_own_repo(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo="octo/alpha")

    response = client.patch(f"/api/projects/{project['id']}", json={"github_repo": "Octo/Alpha"})

    assert response.status_code == 200
    assert response.json()["github_repo"] == "Octo/Alpha"
