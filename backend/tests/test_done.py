from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import move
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


@pytest.fixture
def finish(client: TestClient, clock) -> Callable[..., dict]:
    """Make a Task and finish it, `minutes` after T0."""

    def make(project_id: int, title: str, minutes: int, **extra) -> dict:
        task = make_task(client, project_id, title, column="later", **extra)
        clock(T0 + timedelta(minutes=minutes))
        assert move(client, task["id"], "done", 0).status_code == 200
        return task

    return make


def read(client: TestClient, project_id: int, **asked: bool) -> dict:
    response = client.get(f"/api/projects/{project_id}/board", params=asked)
    assert response.status_code == 200, response.text
    return response.json()


def names(numbers: Iterable[int]) -> list[str]:
    return [f"t{n}" for n in numbers]


def test_done_shows_the_last_20_and_everything_on_request(
    client: TestClient, tmp_path: Path, finish
) -> None:
    pid = make_project(client, tmp_path)["id"]
    for n in range(21):
        finish(pid, f"t{n}", n)

    state = read(client, pid)
    assert titles(state["done"]) == names(range(20, 0, -1))
    assert state["done_total"] == 21

    everything = read(client, pid, all_done=True)
    assert titles(everything["done"]) == names(range(20, -1, -1))
    assert everything["done_total"] == 21


def test_the_board_says_how_many_cards_done_shows(
    client: TestClient, tmp_path: Path, finish, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cdeck.board.tasks.DONE_LIMIT", 3)
    pid = make_project(client, tmp_path)["id"]
    for n in range(5):
        finish(pid, f"t{n}", n)

    state = read(client, pid)
    assert titles(state["done"]) == names([4, 3, 2])
    assert state["done_total"] == 5
    assert state["done_limit"] == 3

    everything = read(client, pid, all_done=True)
    assert titles(everything["done"]) == names(range(4, -1, -1))
    assert everything["done_limit"] == 3


def test_up_to_20_tasks_show_in_done_however_old_they_are(
    client: TestClient, tmp_path: Path, clock, finish
) -> None:
    pid = make_project(client, tmp_path)["id"]
    assert read(client, pid)["done_total"] == 0
    for n in range(20):
        finish(pid, f"t{n}", n)
    clock(T0 + timedelta(days=400))

    state = read(client, pid)

    assert titles(state["done"]) == names(range(19, -1, -1))
    assert state["done_total"] == 20


def test_of_tasks_finished_at_once_the_last_made_are_the_newest(
    client: TestClient, tmp_path: Path, finish
) -> None:
    pid = make_project(client, tmp_path)["id"]
    for n in range(22):
        finish(pid, f"t{n}", 0)

    assert titles(read(client, pid)["done"]) == names(range(21, 1, -1))
    assert titles(read(client, pid, with_children=True)["done"]) == names(range(21, 1, -1))


def test_child_tasks_take_none_of_the_20_places_in_done(
    client: TestClient, tmp_path: Path, finish
) -> None:
    pid = make_project(client, tmp_path)["id"]
    parent = make_task(client, pid, "parent", column="next")
    finish(pid, "t0", 0)
    finish(pid, "old child", 1, parent_id=parent["id"])
    for n in range(1, 21):
        finish(pid, f"t{n}", n * 10)
    finish(pid, "new child", 11, parent_id=parent["id"])
    finish(pid, "newest child", 500, parent_id=parent["id"])

    cards = names(range(20, 0, -1))
    state = read(client, pid)
    assert titles(state["done"]) == cards
    assert state["done_total"] == 21

    # With the Child Tasks, the same Cards, and those finished since the last of them.
    state = read(client, pid, with_children=True)
    assert titles(state["done"]) == ["newest child", *cards[:-1], "new child", "t1"]
    assert state["done_total"] == 21

    state = read(client, pid, all_done=True, with_children=True)
    assert titles(state["done"])[-3:] == ["t1", "old child", "t0"]
    assert len(state["done"]) == 24
    assert state["done_total"] == 21


def test_every_child_task_in_done_is_given_while_all_its_cards_are(
    client: TestClient, tmp_path: Path, finish
) -> None:
    pid = make_project(client, tmp_path)["id"]
    parent = make_task(client, pid, "parent", column="next")
    finish(pid, "child", 0, parent_id=parent["id"])
    for n in range(20):
        finish(pid, f"t{n}", n + 1)

    state = read(client, pid, with_children=True)

    assert titles(state["done"]) == [*names(range(19, -1, -1)), "child"]
    assert state["done_total"] == 20


def test_done_counts_no_other_projects_tasks(client: TestClient, tmp_path: Path, finish) -> None:
    (tmp_path / "other").mkdir()
    pid = make_project(client, tmp_path)["id"]
    other = make_project(client, tmp_path / "other", name="other")["id"]
    finish(pid, "mine", 0)
    for n in range(21):
        finish(other, f"t{n}", n + 1)

    state = read(client, pid)

    assert titles(state["done"]) == ["mine"]
    assert state["done_total"] == 1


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
