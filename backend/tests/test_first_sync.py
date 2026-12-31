"""Setting or changing a Project's repo runs that Project's first Sync right after the save."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_archiving import archive, unarchive
from test_projects import make_project
from test_sync import (
    NEVER_SYNCED,
    REPO,
    make_synced_project,
    numbers,
    refuse_to_save_sync_errors,
)
from test_tasks import board

from cdeck.github import GitHubError


def edit(client: TestClient, project_id: int, **changes) -> dict:
    response = client.patch(f"/api/projects/{project_id}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()


def test_creating_a_project_with_a_repo_fills_its_board(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    github.open_issue(REPO, 1)

    project = make_synced_project(client, tmp_path)

    state = board(client, project["id"])
    assert numbers(state["intake"]) == [1]
    assert state["sync_status"]["last_synced_at"] is not None


@pytest.mark.parametrize("old_repo", [None, "octo/old"])
def test_setting_or_changing_the_repo_on_edit_runs_a_first_sync(
    client: TestClient, github: FakeGitHub, tmp_path: Path, old_repo: str | None
) -> None:
    project = make_project(client, tmp_path, github_repo=old_repo)
    github.open_issue(REPO, 1)

    edit(client, project["id"], github_repo=REPO)

    assert numbers(board(client, project["id"])["intake"]) == [1]


@pytest.mark.parametrize(
    "changes", [{"name": "renamed"}, {"github_repo": REPO}, {"github_repo": "Octo/Alpha"}]
)
def test_an_edit_that_does_not_change_the_repo_runs_no_sync(
    client: TestClient, github: FakeGitHub, tmp_path: Path, changes: dict
) -> None:
    project = make_synced_project(client, tmp_path)
    before = board(client, project["id"])
    github.open_issue(REPO, 1)
    github.open_issue("Octo/Alpha", 1)

    edit(client, project["id"], **changes)

    assert board(client, project["id"]) == before


def test_an_archived_projects_new_repo_is_not_synced(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    archive(client, project["id"])
    github.open_issue(REPO, 1)

    edit(client, project["id"], github_repo=REPO)

    unarchive(client, project["id"])
    state = board(client, project["id"])
    assert state["intake"] == []
    assert state["sync_status"] == NEVER_SYNCED


@pytest.mark.parametrize("save", ["create", "edit"])
@pytest.mark.parametrize(
    ("failure", "shown"),
    [
        (GitHubError("gh is not logged in."), "gh is not logged in."),
        (
            RuntimeError("boom"),
            "Sync failed unexpectedly (RuntimeError). The server log has the details.",
        ),
    ],
)
def test_the_save_succeeds_when_the_first_sync_fails(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    save: str,
    failure: Exception,
    shown: str,
) -> None:
    github.crashes[REPO] = failure

    if save == "create":
        saved = make_synced_project(client, tmp_path)
    else:
        project = make_project(client, tmp_path)
        saved = edit(client, project["id"], github_repo=REPO)

    assert saved["github_repo"] == REPO
    assert client.get("/api/projects").json() == [saved]
    assert board(client, saved["id"])["sync_status"] == {
        "last_synced_at": None,
        "last_error": shown,
    }


def test_the_save_succeeds_when_even_the_first_syncs_failure_cannot_be_saved(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    github.crashes[REPO] = RuntimeError("boom")
    refuse_to_save_sync_errors(client)

    project = make_synced_project(client, tmp_path)

    assert board(client, project["id"])["sync_status"] == NEVER_SYNCED
