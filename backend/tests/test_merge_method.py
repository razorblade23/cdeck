"""A Project's Merge method (ADR-0042), through the HTTP API with the fake GitHub."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_projects import make_project

REPOSITORY = "razorblade23/cdeck"


def patch(client: TestClient, project: dict, **fields):
    return client.patch(f"/api/projects/{project['id']}", json=fields)


def test_a_new_project_merges_by_merge_commit(client: TestClient, tmp_path: Path) -> None:
    assert make_project(client, tmp_path)["merge_method"] == "merge"


@pytest.mark.parametrize("method", ["squash", "rebase", "merge"])
def test_the_method_is_set_and_read_back(client: TestClient, tmp_path: Path, method: str) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    response = patch(client, project, merge_method=method)

    assert response.status_code == 200, response.text
    assert response.json()["merge_method"] == method
    assert client.get("/api/projects").json()[0]["merge_method"] == method


def test_another_edit_leaves_the_method_alone(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    patch(client, project, merge_method="squash")

    assert patch(client, project, name="renamed").json()["merge_method"] == "squash"


def test_a_method_that_is_none_of_the_three_is_refused_with_a_reason(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    response = patch(client, project, merge_method="fast-forward")

    assert response.status_code == 422
    assert response.json()["reason"] == "merge_method_unknown"
    assert patch(client, project).json()["merge_method"] == "merge"


def test_the_method_is_refused_for_a_project_without_a_github_repo(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    response = patch(client, project, merge_method="squash")

    assert response.status_code == 422
    assert response.json()["reason"] == "project_without_repo"
    assert "no GitHub repo" in response.json()["message"]


def test_clearing_the_repo_leaves_the_saved_method(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    patch(client, project, merge_method="rebase")

    cleared = patch(client, project, github_repo=None)

    assert (cleared.json()["github_repo"], cleared.json()["merge_method"]) == (None, "rebase")


def test_an_agent_may_not_set_the_method(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    response = client.patch(
        f"/api/projects/{project['id']}",
        json={"merge_method": "squash"},
        headers={"X-Cdeck-Author": "agent"},
    )

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"


def test_the_methods_read_gives_those_the_repository_allows(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    github.allowed_methods[REPOSITORY] = ("squash", "rebase")

    found = client.get(f"/api/projects/{project['id']}/merge-methods").json()

    assert found == {
        "available": True,
        "unavailable_reason": None,
        "methods": ["squash", "rebase"],
        "asked": True,
    }


def test_the_methods_read_gives_all_three_when_github_cannot_be_asked(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    github.methods_failure = "rate limited"

    response = client.get(f"/api/projects/{project['id']}/merge-methods")

    assert response.status_code == 200
    assert response.json()["methods"] == ["merge", "squash", "rebase"]
    assert response.json()["asked"] is False
    assert response.json()["available"] is True


def test_the_methods_read_says_why_a_project_without_a_repo_has_none(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    found = client.get(f"/api/projects/{project['id']}/merge-methods").json()

    assert found["available"] is False
    assert "no GitHub repo" in found["unavailable_reason"]


def test_reading_or_saving_a_project_does_not_ask_github_for_methods(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    github.methods_failure = "down"

    assert client.get("/api/projects").status_code == 200
    assert patch(client, project, merge_method="squash").status_code == 200
