"""Sync and Sessions: Sync never ends a Session, whatever its Task's Issue closed with."""

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from intake_helpers import sync_and_take_on
from test_sync import REPO, numbers
from test_sync_state import full_board
from test_tasks import board, titles


def task_ids(tasks: list[dict]) -> list[int]:
    return [t["id"] for t in tasks]


def live_task_ids(client: TestClient) -> list[int]:
    response = client.get("/api/sessions")
    assert response.status_code == 200, response.text
    return [s["task_id"] for s in response.json()]


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_a_task_closed_as_not_planned_moves_to_done_and_its_session_runs_on(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    reason: str,
    column: str,
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], column)
    session_host.open(task["id"])
    github.close_issue(REPO, 1, reason)

    first = sync_and_take_on(client, project["id"])
    second = sync_and_take_on(client, project["id"])

    assert first["last_error"] is second["last_error"] is None
    [done] = full_board(client, project["id"])["done"]
    assert (done["id"], done["has_session"]) == (task["id"], True)
    assert [label["name"] for label in done["labels"]] == ["wontfix"]
    assert live_task_ids(client) == [task["id"]]


def test_a_task_whose_issue_closed_as_completed_moves_to_done_and_its_session_runs_on(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], "now")
    session_host.open(task["id"])
    github.close_issue(REPO, 1, "completed")

    sync_and_take_on(client, project["id"])

    [done] = board(client, project["id"])["done"]
    assert (done["id"], done["has_session"]) == (task["id"], True)
    assert live_task_ids(client) == [task["id"]]


def test_while_sessions_cannot_be_queried_sync_applies_every_close(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    rejected, finished, edited, gone = open_and_sync(client, github, project, 1, 2, 3, 4)
    github.close_issue(REPO, 1, "not_planned")
    github.close_issue(REPO, 2, "completed")
    github.edit_issue(REPO, 3, title="edited")
    github.remove_issue(REPO, 4)
    github.open_issue(REPO, 5, "new")
    session_host.listing_failure = "tmux failed: permission denied"

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    assert status["last_synced_at"] is not None
    state = board(client, project["id"])
    assert sorted(task_ids(state["done"])) == sorted([rejected["id"], finished["id"]])
    assert titles(state["later"]) == ["edited", "issue 4", "new"]
    assert numbers(state["later"]) == [3, None, 5]
    assert task_ids(state["later"])[:2] == [edited["id"], gone["id"]]


def test_a_session_started_while_github_is_read_goes_on_with_its_task_in_done(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    started: list[int] = []
    github.during_fetch = lambda: started.append(
        client.post(f"/api/tasks/{task['id']}/start", json={}).status_code
    )

    sync_and_take_on(client, project["id"])

    assert started == [200]
    assert live_task_ids(client) == [task["id"]]
    assert task_ids(board(client, project["id"])["done"]) == [task["id"]]


def test_a_task_closed_as_not_planned_still_receives_its_issues_latest_text(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    session_host.open(task["id"])
    github.edit_issue(REPO, 1, title="Not doing this", body="Why not", labels=("wontfix",))
    github.close_issue(REPO, 1, "not_planned")

    sync_and_take_on(client, project["id"])

    [kept] = board(client, project["id"])["done"]
    assert (kept["title"], kept["body"]) == ("Not doing this", "Why not")
    assert [x["name"] for x in kept["labels"]] == ["wontfix"]

    github.edit_issue(REPO, 1, title="Still not doing this", labels=())
    sync_and_take_on(client, project["id"])

    [kept] = board(client, project["id"])["done"]
    assert kept["title"] == "Still not doing this"
    assert [x["name"] for x in kept["labels"]] == ["wontfix"]  # cdeck's, not the Issue's now
