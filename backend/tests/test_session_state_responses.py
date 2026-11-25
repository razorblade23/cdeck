"""The Session state as the API reports it, of Sessions on the fake Session host."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from test_projects import make_project
from test_sessions import listed
from test_start import started
from test_tasks import board, make_task

SINCE = datetime(2026, 3, 4, 5, 6, 7, 800000, tzinfo=UTC)


def state_of(response: dict) -> tuple[str | None, datetime | None]:
    """The Session state a response shows, and the time it began."""
    since = response["session_state_since"]
    return response["session_state"], None if since is None else datetime.fromisoformat(since)


def read(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("state", ["working", "needs_input", "ready"])
def test_responses_show_a_sessions_state_and_when_it_began(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, state: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    started(client, task["id"])

    session_host.report(task["id"], state, SINCE)

    [on_board] = board(client, pid)["now"]
    [live] = listed(client)
    renamed = client.patch(f"/api/tasks/{task['id']}", json={"title": "u"}).json()
    for response in (read(client, task["id"]), on_board, live, renamed):
        assert state_of(response) == (state, SINCE)


def test_the_state_shows_in_every_column_and_never_moves_a_task(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    started(client, task["id"])
    for column in ("next", "later", "done"):
        moved(client, task["id"], column)

        for state in ("working", "needs_input", "ready"):
            session_host.report(task["id"], state, SINCE)

            [on_board] = board(client, pid)[column]
            assert state_of(on_board) == (state, SINCE)


def test_a_session_that_has_reported_nothing_has_no_state(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    response = started(client, task["id"])

    [on_board] = board(client, pid)["now"]
    [live] = listed(client)
    assert state_of(response) == state_of(on_board) == state_of(live) == (None, None)
    assert on_board["has_session"] is True


def test_a_task_has_no_state_before_a_session_or_after_it_ends(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    created = make_task(client, pid)
    assert state_of(created) == (None, None)
    started(client, created["id"])
    session_host.report(created["id"], "ready", SINCE)

    session_host.end(created["id"])

    assert state_of(read(client, created["id"])) == (None, None)


def test_no_state_shows_while_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    started(client, task["id"])
    session_host.report(task["id"], "working", SINCE)

    session_host.listing_failure = "tmux did not answer"

    assert state_of(read(client, task["id"])) == (None, None)
