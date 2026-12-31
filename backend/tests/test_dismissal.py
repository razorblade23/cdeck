"""Deleting a Linked Task dismisses its Issue: Sync never brings it back."""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import sync_later_by_number
from intake_helpers import sync_and_take_on
from test_sync import REPO, make_synced_project, numbers
from test_tasks import board, make_task


def delete(client: TestClient, task_id: int) -> None:
    assert client.delete(f"/api/tasks/{task_id}").status_code == 204


def test_a_deleted_linked_task_is_not_brought_back_by_later_syncs(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "tracker")
    github.open_issue(REPO, 2, "real work")
    tasks = sync_later_by_number(client, project["id"])

    delete(client, tasks[1]["id"])
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, title="tracker, renamed")
    sync_and_take_on(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["later"]) == [2]
    assert state["now"] == state["next"] == state["done"] == []


def test_a_dismissed_issue_stays_off_the_board_when_closed_and_reopened(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "tracker")
    github.open_issue(REPO, 2, "real work")
    delete(client, sync_later_by_number(client, project["id"])[1]["id"])

    github.close_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 1, "tracker")
    sync_and_take_on(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["later"]) == [2]
    assert state["now"] == state["next"] == state["done"] == []


def test_an_issue_dismissed_while_a_sync_was_fetching_is_not_recreated(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    task = sync_later_by_number(client, project["id"])[1]
    github.open_issue(REPO, 2)
    github.during_fetch = lambda: delete(client, task["id"])

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    assert numbers(board(client, project["id"])["later"]) == [2]


def test_a_dismissal_applies_only_to_its_own_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    alpha = make_synced_project(client, tmp_path)
    beta = make_synced_project(client, tmp_path, "beta", github_repo="octo/beta")
    github.open_issue(REPO, 1)
    github.open_issue("octo/beta", 1)
    delete(client, sync_later_by_number(client, alpha["id"])[1]["id"])

    sync_and_take_on(client, beta["id"])
    sync_and_take_on(client, alpha["id"])

    assert numbers(board(client, beta["id"])["later"]) == [1]
    assert board(client, alpha["id"])["later"] == []


def test_deleting_a_local_task_dismisses_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    local = make_task(client, project["id"], "mine")

    delete(client, local["id"])
    github.open_issue(REPO, local["id"])  # even an Issue sharing the Task's id still arrives
    sync_and_take_on(client, project["id"])

    assert numbers(board(client, project["id"])["later"]) == [local["id"]]
