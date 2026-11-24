from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_moves import move
from test_projects import make_project
from test_tasks import board, make_task, titles

T0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    """Set the time the board module sees, so no test depends on the real clock."""
    now = {"value": T0}
    monkeypatch.setattr("cdeck.board.tasks.utcnow", lambda: now["value"])

    def set_time(value: datetime) -> None:
        now["value"] = value

    return set_time


def finished(client: TestClient, task_id: int) -> datetime | None:
    value = client.get(f"/api/tasks/{task_id}").json()["finished_at"]
    return None if value is None else datetime.fromisoformat(value).replace(tzinfo=UTC)


def test_entering_done_sets_finish_time_and_leaving_clears_it(
    client: TestClient, tmp_path: Path, clock
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "a", column="next")
    assert finished(client, task["id"]) is None

    move(client, task["id"], "done", 0)
    assert finished(client, task["id"]) == T0

    move(client, task["id"], "later", 0)
    assert finished(client, task["id"]) is None


def test_creating_a_task_straight_into_done_records_finish_time(
    client: TestClient, tmp_path: Path, clock
) -> None:
    pid = make_project(client, tmp_path)["id"]

    task = make_task(client, pid, "a", column="done")

    assert finished(client, task["id"]) == T0


def test_done_is_newest_first_and_ignores_reordering(
    client: TestClient, tmp_path: Path, clock
) -> None:
    pid = make_project(client, tmp_path)["id"]
    tasks = {name: make_task(client, pid, name, column="next") for name in "abc"}
    for i, name in enumerate("abc"):
        clock(T0 + timedelta(hours=i))
        move(client, tasks[name]["id"], "done", 0)

    assert titles(board(client, pid)["done"]) == ["c", "b", "a"]

    # A reorder within Done is accepted but changes nothing, nor the finish time.
    clock(T0 + timedelta(days=1))
    response = move(client, tasks["a"]["id"], "done", 0)
    assert response.status_code == 200
    assert titles(board(client, pid)["done"]) == ["c", "b", "a"]
    assert finished(client, tasks["a"]["id"]) == T0


def test_done_shows_last_14_days_by_default_and_everything_on_request(
    client: TestClient, tmp_path: Path, clock
) -> None:
    pid = make_project(client, tmp_path)["id"]
    old = make_task(client, pid, "old", column="next")
    edge = make_task(client, pid, "edge", column="next")
    recent = make_task(client, pid, "recent", column="next")
    clock(T0 - timedelta(days=20))
    move(client, old["id"], "done", 0)
    clock(T0 - timedelta(days=14) + timedelta(minutes=1))
    move(client, edge["id"], "done", 0)
    clock(T0 - timedelta(days=1))
    move(client, recent["id"], "done", 0)
    clock(T0)

    assert titles(board(client, pid)["done"]) == ["recent", "edge"]
    everything = client.get(f"/api/projects/{pid}/board", params={"all_done": "true"}).json()
    assert titles(everything["done"]) == ["recent", "edge", "old"]

    # As time passes, tasks age out of the default window.
    clock(T0 + timedelta(days=1))
    assert titles(board(client, pid)["done"]) == ["recent"]


def test_reopening_a_done_task_into_a_full_now_is_refused(
    client: TestClient, tmp_path: Path, clock
) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "a", column="now")
    make_task(client, pid, "b", column="now")
    done = make_task(client, pid, "old", column="done")

    response = move(client, done["id"], "now", 0)

    assert response.status_code == 409
    assert response.json()["reason"] == "wip_limit_reached"
    state = board(client, pid)
    assert titles(state["done"]) == ["old"]
    assert state["done"][0]["finished_at"] is not None


def test_reopening_moves_the_task_out_of_done(client: TestClient, tmp_path: Path, clock) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "a", column="done")

    response = move(client, task["id"], "next", 0)

    assert response.status_code == 200
    assert response.json()["finished_at"] is None
    state = board(client, pid)
    assert titles(state["next"]) == ["a"]
    assert state["done"] == []
