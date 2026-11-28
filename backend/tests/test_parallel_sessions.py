"""The Parallel Sessions switch of a Project."""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from httpx2 import Response
from test_projects import make_project
from test_start import started
from test_tasks import make_task


def update(client: TestClient, project_id: int, **changes) -> Response:
    return client.patch(f"/api/projects/{project_id}", json=changes)


def updated(client: TestClient, project_id: int, **changes) -> dict:
    """Edit a Project, which must succeed."""
    response = update(client, project_id, **changes)
    assert response.status_code == 200, response.text
    return response.json()


def shown(client: TestClient, project_id: int) -> dict:
    """The Project as the API lists it."""
    [project] = [p for p in client.get("/api/projects").json() if p["id"] == project_id]
    return project


def test_parallel_sessions_is_off_for_a_new_project(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert project["parallel_sessions"] is False
    assert shown(client, project["id"])["parallel_sessions"] is False


def test_parallel_sessions_can_be_switched_on_and_off_in_a_git_repository(
    client: TestClient, git: FakeGit, tmp_path: Path
) -> None:
    git.make_repository(tmp_path)
    pid = make_project(client, tmp_path)["id"]

    assert updated(client, pid, parallel_sessions=True)["parallel_sessions"] is True
    assert shown(client, pid)["parallel_sessions"] is True
    assert updated(client, pid, parallel_sessions=False)["parallel_sessions"] is False
    assert shown(client, pid)["parallel_sessions"] is False


def test_switching_parallel_sessions_on_outside_a_git_repository_is_refused_and_changes_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    refusal = update(client, project["id"], parallel_sessions=True, name="renamed")

    assert refusal.status_code == 422, refusal.text
    assert refusal.json()["reason"] == "not_git_repository"
    assert "not a git repository" in refusal.json()["message"]
    assert shown(client, project["id"]) == project


def switched_on(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on, in a repository of its own."""
    repository = tmp_path / "repository"
    git.make_repository(repository)
    project = make_project(client, repository)
    return updated(client, project["id"], parallel_sessions=True)


def test_with_the_switch_on_a_working_directory_outside_a_git_repository_is_refused(
    client: TestClient, git: FakeGit, tmp_path: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()

    refusal = update(client, project["id"], working_dir=str(plain), parallel_sessions=True)

    assert refusal.status_code == 422, refusal.text
    assert refusal.json()["reason"] == "not_git_repository"
    assert "needs Parallel Sessions switched off" in refusal.json()["message"]
    assert shown(client, project["id"]) == project

    changed = updated(client, project["id"], working_dir=str(plain), parallel_sessions=False)
    assert (changed["working_dir"], changed["parallel_sessions"]) == (str(plain), False)


def test_with_the_switch_on_the_working_directory_can_change_to_another_repository(
    client: TestClient, git: FakeGit, tmp_path: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    other = tmp_path / "other"
    git.make_repository(other)

    assert updated(client, project["id"], working_dir=str(other))["working_dir"] == str(other)


def test_other_edits_are_not_refused_once_the_repository_is_gone(
    client: TestClient, git: FakeGit, tmp_path: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    git.remove_repository(Path(project["working_dir"]))

    # The edit form sends every field, changed or not.
    changed = updated(
        client,
        project["id"],
        name="renamed",
        working_dir=project["working_dir"],
        parallel_sessions=True,
    )

    assert changed["name"] == "renamed"
    assert updated(client, project["id"], parallel_sessions=False)["parallel_sessions"] is False


@pytest.mark.parametrize("on", [True, False], ids=["switched on", "switched off"])
def test_the_switch_can_be_changed_with_sessions_left_running(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    on: bool,
) -> None:
    project = switched_on(client, git, tmp_path)
    if on:
        updated(client, project["id"], parallel_sessions=False)
    task = make_task(client, project["id"])
    started(client, task["id"])

    changed = updated(client, project["id"], parallel_sessions=on)

    assert changed["parallel_sessions"] is on
    assert live_ids(session_host) == [task["id"]]


def availability(client: TestClient, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/parallel-sessions")
    assert response.status_code == 200, response.text
    return response.json()


def test_parallel_sessions_is_available_only_for_a_project_in_a_git_repository(
    client: TestClient, git: FakeGit, tmp_path: Path
) -> None:
    in_git = switched_on(client, git, tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()
    outside = make_project(client, plain, "plain")

    assert availability(client, in_git["id"]) == {"available": True, "unavailable_reason": None}
    answer = availability(client, outside["id"])
    assert answer["available"] is False
    assert "not a git repository" in answer["unavailable_reason"]


def test_availability_of_a_missing_project_is_not_found(client: TestClient) -> None:
    assert client.get("/api/projects/99/parallel-sessions").status_code == 404
