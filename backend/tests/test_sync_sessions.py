"""Sync and Sessions: Sync never ends a Session, nor removes the Task one is working on."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from test_sync import REPO, make_synced_project, numbers, sync
from test_sync_state import CLOSED_AT, RECLOSED_AT, full_board
from test_sync_timer import wait_until
from test_tasks import board, titles

from cdeck.config import Settings
from cdeck.main import create_app


def task_ids(tasks: list[dict]) -> list[int]:
    return [t["id"] for t in tasks]


def live_task_ids(client: TestClient) -> list[int]:
    response = client.get("/api/sessions")
    assert response.status_code == 200, response.text
    return [s["task_id"] for s in response.json()]


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_a_task_that_would_be_removed_stays_while_its_session_is_live(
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
    before = full_board(client, project["id"])
    github.close_issue(REPO, 1, reason)

    first = sync(client, project["id"])
    second = sync(client, project["id"])

    assert first["last_error"] is second["last_error"] is None
    assert full_board(client, project["id"]) == before
    assert live_task_ids(client) == [task["id"]]


@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_a_sync_after_the_session_ends_removes_the_task(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    reason: str,
) -> None:
    task, other = open_and_sync(client, github, project, 1, 2)
    session_host.open(task["id"])
    github.close_issue(REPO, 1, reason)
    sync(client, project["id"])
    session_host.end(task["id"])

    sync(client, project["id"])  # nothing about the Issue has changed

    later = board(client, project["id"])["later"]
    assert [(t["id"], t["position"]) for t in later] == [(other["id"], 0)]
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404


def test_a_task_whose_issue_closed_as_completed_moves_to_done_and_its_session_runs_on(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], "now")
    session_host.open(task["id"])
    github.close_issue(REPO, 1, "completed")

    sync(client, project["id"])

    [done] = board(client, project["id"])["done"]
    assert (done["id"], done["has_session"]) == (task["id"], True)
    assert live_task_ids(client) == [task["id"]]


def test_a_live_session_keeps_only_its_own_task_from_being_removed(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    running, idle = open_and_sync(client, github, project, 1, 2)
    session_host.open(running["id"])
    github.close_issue(REPO, 1, "not_planned")
    github.close_issue(REPO, 2, "not_planned")

    sync(client, project["id"])

    assert task_ids(board(client, project["id"])["later"]) == [running["id"]]
    assert client.get(f"/api/tasks/{idle['id']}").status_code == 404


def test_while_sessions_cannot_be_queried_sync_skips_removals_and_applies_the_rest(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    rejected, finished, edited, gone = open_and_sync(client, github, project, 1, 2, 3, 4)
    github.close_issue(REPO, 1, "not_planned")
    github.close_issue(REPO, 2, "completed")
    github.edit_issue(REPO, 3, title="edited")
    github.remove_issue(REPO, 4)
    github.open_issue(REPO, 5, "new")
    session_host.listing_failure = "tmux failed: permission denied"

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert status["last_synced_at"] is not None
    state = board(client, project["id"])
    assert task_ids(state["done"]) == [finished["id"]]
    assert titles(state["later"]) == ["issue 1", "edited", "issue 4", "new"]
    assert numbers(state["later"]) == [1, 3, None, 5]
    assert task_ids(state["later"])[:3] == [rejected["id"], edited["id"], gone["id"]]

    session_host.listing_failure = None
    sync(client, project["id"])

    assert titles(board(client, project["id"])["later"]) == ["edited", "issue 4", "new"]


def test_a_session_started_while_github_is_read_keeps_its_task(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    started: list[int] = []
    github.during_fetch = lambda: started.append(
        client.post(f"/api/tasks/{task['id']}/start", json={}).status_code
    )

    sync(client, project["id"])

    assert started == [200]
    assert task_ids(board(client, project["id"])["now"]) == [task["id"]]
    assert live_task_ids(client) == [task["id"]]


def test_automatic_sync_keeps_a_task_until_its_session_ends(
    github: FakeGitHub, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    # A database file, so the timer's Syncs and the requests don't share a connection.
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        sync_timer_enabled=False,
    )
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        project = make_synced_project(client, tmp_path)
        [task] = open_and_sync(client, github, project, 1)
    session_host.open(task["id"])
    github.close_issue(REPO, 1, "not_planned")
    github.open_issue(REPO, 2, "shows that the timer has synced")

    settings = settings.model_copy(
        update={"sync_timer_enabled": True, "sync_interval_seconds": 0.05}
    )
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        wait_until(lambda: 2 in numbers(board(client, project["id"])["later"]))
        assert numbers(board(client, project["id"])["later"]) == [1, 2]
        assert live_task_ids(client) == [task["id"]]

        session_host.end(task["id"])

        wait_until(lambda: numbers(board(client, project["id"])["later"]) == [2])


def test_a_task_kept_for_its_session_still_receives_its_issues_latest_text(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    session_host.open(task["id"])
    github.edit_issue(REPO, 1, title="Not doing this", body="Why not", labels=("wontfix",))
    github.close_issue(REPO, 1, "not_planned")

    sync(client, project["id"])

    [kept] = board(client, project["id"])["later"]
    assert (kept["title"], kept["body"]) == ("Not doing this", "Why not")
    assert kept["issue_labels"] == ["wontfix"]

    github.edit_issue(REPO, 1, title="Still not doing this", labels=())
    sync(client, project["id"])

    [kept] = board(client, project["id"])["later"]
    assert (kept["title"], kept["issue_labels"]) == ("Still not doing this", [])


@pytest.mark.parametrize("unreadable", [False, True], ids=["live", "can't be queried"])
def test_a_task_reclosed_as_not_planned_is_removed_once_no_session_holds_it(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    unreadable: bool,
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync(client, project["id"])
    moved(client, task["id"], "next")
    session_host.open(task["id"])
    if unreadable:
        session_host.listing_failure = "tmux failed: permission denied"
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, "not_planned", RECLOSED_AT)

    sync(client, project["id"])
    sync(client, project["id"])

    session_host.listing_failure = None
    assert task_ids(board(client, project["id"])["next"]) == [task["id"]]

    session_host.end(task["id"])
    sync(client, project["id"])  # nothing about the Issue has changed

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
