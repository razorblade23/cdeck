"""Listing the live Sessions and stopping them."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from httpx2 import Response
from test_projects import make_project
from test_start import started
from test_tasks import board, make_task, titles

from cdeck.session_host import LimitUse, Usage


def stop(client: TestClient, task_id: int) -> Response:
    return client.post(f"/api/tasks/{task_id}/stop")


def stopped(client: TestClient, task_id: int) -> dict:
    """Stop the Task's Session, which must succeed."""
    response = stop(client, task_id)
    assert response.status_code == 200, response.text
    return response.json()


def listed(client: TestClient) -> list[dict]:
    """The live Sessions, which must be listable."""
    response = client.get("/api/sessions")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_live_sessions_of_all_projects_are_listed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    one = make_project(client, tmp_path, "one")["id"]
    two = make_project(client, tmp_path, "two")["id"]
    a = make_task(client, one, "a")
    b = make_task(client, two, "b")
    make_task(client, two, "never started")
    started(client, a["id"])
    started(client, b["id"])

    first, second = listed(client)

    assert {k: v for k, v in first.items() if k != "started_at"} == {
        "task_id": a["id"],
        "task_number": a["number"],
        "task_title": "a",
        "project_id": one,
        "project_name": "one",
        "attach_command": f"fake attach task-{a['id']}",
        "attach_blocked": None,
        "session_state": None,
        "session_state_since": None,
        "usage": None,
        "agent": "claude-code",
        # `conftest.py` turns the Session watch off.
        "continue_fresh": {
            "available": False,
            "refusal": {
                "code": "watch_off",
                "message": "The Session watch is off, so cdeck can't follow this Session.",
            },
            "progress": None,
        },
    }
    assert (second["task_title"], second["project_name"]) == ("b", "two")
    assert datetime.fromisoformat(first["started_at"]) == session_host.started_at(a["id"])


def test_a_session_is_listed_with_the_usage_it_has_reported(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "a")
    started(client, task["id"])
    five_hour = LimitUse(23, resets_at=day(3), reported_at=day(2))
    session_host.report_usage(task["id"], Usage(8, five_hour=five_hour, model="Opus 4.1"))

    [session] = listed(client)

    assert session["usage"] == {
        "context_percentage": 8,
        "five_hour": {
            "used_percentage": 23,
            "resets_at": "2026-01-03T00:00:00Z",
            "reported_at": "2026-01-02T00:00:00Z",
        },
        "seven_day": None,
        "model": "Opus 4.1",
    }


def test_nothing_is_listed_when_nothing_runs(client: TestClient) -> None:
    assert listed(client) == []


def day(number: int) -> datetime:
    return datetime(2026, 1, number, tzinfo=UTC)


def test_sessions_waiting_on_you_are_listed_first(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    # Started, and in their state, in the opposite order to the one they are to be listed in.
    for number, state in enumerate([None, "working", "ready", "needs_input"], start=1):
        project = make_project(client, tmp_path, f"project {number}")["id"]
        task = make_task(client, project, state or "running")
        session_host.open(task["id"], day(number))
        if state is not None:
            session_host.report(task["id"], state, day(number))

    assert [s["task_title"] for s in listed(client)] == [
        "needs_input",
        "ready",
        "working",
        "running",
    ]


@pytest.mark.parametrize("state", ["needs_input", "ready", "working"])
def test_the_session_longest_in_a_state_is_listed_first_among_those_in_it(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, state: str
) -> None:
    # The one longest in the state is the one that started last.
    for title, started_on, since in [("shorter", 1, 4), ("longer", 2, 3)]:
        project = make_project(client, tmp_path, title)["id"]
        task = make_task(client, project, title)
        session_host.open(task["id"], day(started_on))
        session_host.report(task["id"], state, day(since))

    assert [s["task_title"] for s in listed(client)] == ["longer", "shorter"]


def test_sessions_that_have_reported_nothing_are_listed_oldest_first(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    older = make_task(client, make_project(client, tmp_path, "one")["id"], "older")
    newer = make_task(client, make_project(client, tmp_path, "two")["id"], "newer")
    session_host.open(newer["id"], datetime.fromisoformat("2026-01-02T00:00:00+00:00"))
    session_host.open(older["id"], datetime.fromisoformat("2026-01-01T00:00:00+00:00"))

    assert [s["task_title"] for s in listed(client)] == ["older", "newer"]


def test_a_session_that_has_ended_disappears_from_the_list(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "a")
    started(client, task["id"])

    session_host.end(task["id"])

    assert listed(client) == []


def test_a_tmux_session_of_no_existing_task_is_not_listed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "a")
    started(client, task["id"])
    session_host.open(task["id"] + 100)

    assert [s["task_id"] for s in listed(client)] == [task["id"]]


def test_a_failing_listing_says_what_is_wrong(
    client: TestClient, session_host: FakeSessionHost
) -> None:
    session_host.listing_failure = "tmux failed: permission denied"

    response = client.get("/api/sessions")

    assert response.status_code == 502, response.text
    assert response.json() == {
        "reason": "sessions_unreadable",
        "message": "Could not list the Sessions: tmux failed: permission denied",
    }


def test_stopping_ends_the_tasks_session_and_a_new_start_is_allowed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "a")
    started(client, task["id"])

    result = stopped(client, task["id"])

    assert (result["has_session"], result["attach_command"]) == (False, None)
    assert board(client, pid)["now"][0]["has_session"] is False
    assert listed(client) == []
    assert started(client, task["id"])["has_session"] is True
    assert len(session_host.launches) == 2


def test_stopping_one_session_leaves_the_others_running(client: TestClient, tmp_path: Path) -> None:
    a = make_task(client, make_project(client, tmp_path, "one")["id"], "a")
    b = make_task(client, make_project(client, tmp_path, "two")["id"], "b")
    started(client, a["id"])
    started(client, b["id"])

    stopped(client, a["id"])

    assert [s["task_id"] for s in listed(client)] == [b["id"]]


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
def test_stopping_leaves_the_tasks_column_and_position(
    client: TestClient, tmp_path: Path, column: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task, other = make_task(client, pid, "a"), make_task(client, pid, "b")
    started(client, task["id"])
    moved(client, other["id"], column, 0)
    moved(client, task["id"], column, 1)  # not at the top, so a re-placement would show
    before = client.get(f"/api/tasks/{task['id']}").json()
    order = titles(board(client, pid)[column])

    result = stopped(client, task["id"])

    for field in ("column", "position", "finished_at", "updated_at"):
        assert result[field] == before[field], field
    assert titles(board(client, pid)[column]) == order


def test_stopping_a_session_that_has_ended_is_not_an_error(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "a")
    started(client, task["id"])
    session_host.end(task["id"])

    assert stopped(client, task["id"])["has_session"] is False
    assert stopped(client, task["id"])["has_session"] is False


def test_stopping_an_unknown_task_is_refused(
    client: TestClient, session_host: FakeSessionHost
) -> None:
    session_host.open(41)  # a tmux session of that name, which cdeck did not create

    response = stop(client, 41)

    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "task_not_found"
    assert live_ids(session_host) == [41]


def test_a_session_that_cannot_be_stopped_is_reported(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "a")
    started(client, task["id"])
    session_host.stop_failure = "tmux did not answer within 5 s."

    response = stop(client, task["id"])

    assert response.status_code == 502, response.text
    assert response.json() == {
        "reason": "stop_failed",
        "message": "Could not stop the Session: tmux did not answer within 5 s.",
    }
    assert [s["task_id"] for s in listed(client)] == [task["id"]]
