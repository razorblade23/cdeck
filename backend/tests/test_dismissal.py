"""Deleting a Linked Task dismisses its Issue: Sync never brings it back."""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_sync import REPO, make_synced_project, numbers, sync
from test_tasks import board, make_task


def import_issues(client: TestClient, project_id: int) -> dict[int, dict]:
    """Sync, then the Tasks in Later by issue number."""
    sync(client, project_id)
    return {t["issue_number"]: t for t in board(client, project_id)["later"]}


def delete(client: TestClient, task_id: int) -> None:
    assert client.delete(f"/api/tasks/{task_id}").status_code == 204


def test_a_deleted_linked_task_is_not_brought_back_by_later_syncs(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "tracker")
    github.open_issue(REPO, 2, "real work")
    tasks = import_issues(client, project["id"])

    delete(client, tasks[1]["id"])
    sync(client, project["id"])
    github.edit_issue(REPO, 1, title="tracker, renamed")
    sync(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["later"]) == [2]
    assert state["now"] == state["next"] == state["done"] == []


def test_a_dismissed_issue_stays_off_the_board_when_closed_and_reopened(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "tracker")
    github.open_issue(REPO, 2, "real work")
    delete(client, import_issues(client, project["id"])[1]["id"])

    github.close_issue(REPO, 1)
    sync(client, project["id"])
    github.open_issue(REPO, 1, "tracker")
    sync(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["later"]) == [2]
    assert state["now"] == state["next"] == state["done"] == []


def test_an_issue_dismissed_while_a_sync_was_fetching_is_not_recreated(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    task = import_issues(client, project["id"])[1]
    github.open_issue(REPO, 2)
    github.during_fetch = lambda: delete(client, task["id"])

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert numbers(board(client, project["id"])["later"]) == [2]


def test_a_dismissal_applies_only_to_its_own_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    alpha = make_synced_project(client, tmp_path)
    beta = make_synced_project(client, tmp_path, "beta", github_repo="octo/beta")
    github.open_issue(REPO, 1)
    github.open_issue("octo/beta", 1)
    delete(client, import_issues(client, alpha["id"])[1]["id"])

    sync(client, beta["id"])
    sync(client, alpha["id"])

    assert numbers(board(client, beta["id"])["later"]) == [1]
    assert board(client, alpha["id"])["later"] == []


def test_deleting_a_local_task_dismisses_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    local = make_task(client, project["id"], "mine")

    delete(client, local["id"])
    github.open_issue(REPO, local["id"])  # even an Issue sharing the Task's id still arrives
    sync(client, project["id"])

    assert numbers(board(client, project["id"])["later"]) == [local["id"]]
