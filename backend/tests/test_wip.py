from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import move
from installed_agents import installed_agents
from pydantic import ValidationError
from test_projects import make_project
from test_tasks import board, make_task, titles

from cdeck.config import Settings
from cdeck.main import create_app


def two_projects(client: TestClient, tmp_path: Path) -> tuple[int, int]:
    return (
        make_project(client, tmp_path, name="one")["id"],
        make_project(client, tmp_path, name="two")["id"],
    )


def full_now(client: TestClient, tmp_path: Path) -> tuple[int, int, dict, dict]:
    """Two Projects, with one Now Task in each."""
    p1, p2 = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")
    b = make_task(client, p2, "b", column="now")
    return p1, p2, a, b


def into_now(client: TestClient, task_id: int, **extra):
    return client.post(
        f"/api/tasks/{task_id}/move", json={"column": "now", "position": 99, **extra}
    )


def test_now_strip_shows_every_projects_now_tasks_with_project(
    client: TestClient, tmp_path: Path
) -> None:
    p1, p2, _, _ = full_now(client, tmp_path)

    for pid in (p1, p2):
        strip = board(client, pid)["now"]
        assert [(t["title"], t["project_id"], t["project_name"]) for t in strip] == [
            ("a", p1, "one"),
            ("b", p2, "two"),
        ]


def test_wip_status_counts_across_projects_and_flags_over_target(
    client: TestClient, tmp_path: Path
) -> None:
    p1, p2 = two_projects(client, tmp_path)
    assert board(client, p1)["wip"] == {"count": 0, "target": 1, "cap": 2, "over_target": False}

    make_task(client, p1, "a", column="now")
    assert board(client, p2)["wip"] == {"count": 1, "target": 1, "cap": 2, "over_target": False}

    make_task(client, p2, "b", column="now")
    assert board(client, p1)["wip"] == {"count": 2, "target": 1, "cap": 2, "over_target": True}


def test_now_order_is_global_for_creates_and_moves(client: TestClient, tmp_path: Path) -> None:
    p1, p2 = two_projects(client, tmp_path)
    make_task(client, p1, "a", column="now")
    x = make_task(client, p2, "x", column="next")
    assert move(client, x["id"], "now", 0).status_code == 200
    assert titles(board(client, p1)["now"]) == ["x", "a"]

    make_task(client, p2, "y", column="later")
    assert titles(board(client, p1)["later"]) == []
    # Creating into Now elsewhere appends at the global bottom (here Now is full, so swap).
    z = client.post(
        f"/api/projects/{p2}/tasks",
        json={"title": "z", "column": "now", "swap_out_task_id": x["id"]},
    )
    assert z.status_code == 201
    assert titles(board(client, p1)["now"]) == ["a", "z"]


def test_creating_a_third_now_task_is_refused_with_the_now_list(
    client: TestClient, tmp_path: Path
) -> None:
    p1, _, a, b = full_now(client, tmp_path)

    response = client.post(f"/api/projects/{p1}/tasks", json={"title": "c", "column": "now"})

    assert response.status_code == 409
    body = response.json()
    assert body["reason"] == "wip_limit_reached"
    assert [(t["id"], t["project_name"]) for t in body["now_tasks"]] == [
        (a["id"], "one"),
        (b["id"], "two"),
    ]
    assert titles(board(client, p1)["later"]) == []


def test_moving_a_third_task_into_now_is_refused_across_projects(
    client: TestClient, tmp_path: Path
) -> None:
    _, p2, _, _ = full_now(client, tmp_path)
    c = make_task(client, p2, "c", column="next")

    response = into_now(client, c["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "wip_limit_reached"
    assert titles(board(client, p2)["next"]) == ["c"]


def test_reordering_within_a_full_now_is_allowed(client: TestClient, tmp_path: Path) -> None:
    p1, _, _, b = full_now(client, tmp_path)

    assert move(client, b["id"], "now", 0).status_code == 200

    assert titles(board(client, p1)["now"]) == ["b", "a"]


def test_swap_on_move_sends_the_outgoing_task_to_the_top_of_next_in_its_own_project(
    client: TestClient, tmp_path: Path
) -> None:
    p1, p2, a, _ = full_now(client, tmp_path)
    make_task(client, p1, "n1", column="next")
    c = make_task(client, p2, "c", column="later")

    response = into_now(client, c["id"], swap_out_task_id=a["id"])

    assert response.status_code == 200
    state = board(client, p2)
    assert titles(state["now"]) == ["b", "c"]
    assert state["wip"]["count"] == 2
    # a belongs to project one, so it lands in one's Next, ahead of n1.
    assert titles(board(client, p1)["next"]) == ["a", "n1"]
    assert titles(state["next"]) == []
    assert titles(state["later"]) == []


def test_swap_on_move_to_a_chosen_column(client: TestClient, tmp_path: Path) -> None:
    p1, _, a, _ = full_now(client, tmp_path)
    make_task(client, p1, "l1", column="later")
    make_task(client, p1, "n1", column="next")
    c = make_task(client, p1, "c", column="next")

    response = into_now(client, c["id"], swap_out_task_id=a["id"], swap_destination="later")

    assert response.status_code == 200
    state = board(client, p1)
    assert titles(state["later"]) == ["a", "l1"]
    assert titles(state["next"]) == ["n1"]
    assert titles(state["now"]) == ["b", "c"]


def test_swap_on_create(client: TestClient, tmp_path: Path) -> None:
    p1, p2, _, b = full_now(client, tmp_path)

    response = client.post(
        f"/api/projects/{p2}/tasks",
        json={"title": "c", "column": "now", "swap_out_task_id": b["id"]},
    )

    assert response.status_code == 201
    assert titles(board(client, p1)["now"]) == ["a", "c"]
    assert titles(board(client, p2)["next"]) == ["b"]


def test_swap_on_create_to_a_chosen_column(client: TestClient, tmp_path: Path) -> None:
    p1, p2, a, _ = full_now(client, tmp_path)

    response = client.post(
        f"/api/projects/{p2}/tasks",
        json={
            "title": "c",
            "column": "now",
            "swap_out_task_id": a["id"],
            "swap_destination": "later",
        },
    )

    assert response.status_code == 201
    assert titles(board(client, p1)["later"]) == ["a"]
    assert titles(board(client, p1)["next"]) == []


def test_swap_out_task_must_be_in_now_and_nothing_changes(
    client: TestClient, tmp_path: Path
) -> None:
    p1, _, _, _ = full_now(client, tmp_path)
    stray = make_task(client, p1, "stray", column="next")
    c = make_task(client, p1, "c", column="later")

    refused = into_now(client, c["id"], swap_out_task_id=stray["id"])
    assert refused.status_code == 422
    assert refused.json()["reason"] == "swap_out_not_in_now"

    created = client.post(
        f"/api/projects/{p1}/tasks",
        json={"title": "d", "column": "now", "swap_out_task_id": stray["id"]},
    )
    assert created.status_code == 422

    state = board(client, p1)
    assert titles(state["now"]) == ["a", "b"]
    assert titles(state["later"]) == ["c"]
    assert titles(state["next"]) == ["stray"]


def test_unknown_swap_out_task_is_404(client: TestClient, tmp_path: Path) -> None:
    p1, _, _, _ = full_now(client, tmp_path)
    c = make_task(client, p1, "c")

    assert into_now(client, c["id"], swap_out_task_id=999).status_code == 404


def test_swapping_a_task_out_to_done_records_its_finish_time(
    client: TestClient, tmp_path: Path
) -> None:
    p1, _, a, _ = full_now(client, tmp_path)
    c = make_task(client, p1, "c")

    response = into_now(client, c["id"], swap_out_task_id=a["id"], swap_destination="done")

    assert response.status_code == 200
    done = board(client, p1)["done"]
    assert titles(done) == ["a"]
    assert done[0]["finished_at"] is not None


def test_swap_destination_cannot_be_now(client: TestClient, tmp_path: Path) -> None:
    p1, _, a, _ = full_now(client, tmp_path)
    c = make_task(client, p1, "c")

    response = into_now(client, c["id"], swap_out_task_id=a["id"], swap_destination="now")

    assert response.status_code == 422
    assert titles(board(client, p1)["now"]) == ["a", "b"]


def test_swap_out_task_is_ignored_while_now_has_room(client: TestClient, tmp_path: Path) -> None:
    p1, p2 = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")
    b = make_task(client, p2, "b", column="later")
    c = make_task(client, p2, "c", column="later")

    moved = into_now(client, b["id"], swap_out_task_id=a["id"])
    assert moved.status_code == 200
    assert titles(board(client, p1)["now"]) == ["a", "b"]

    # Now is full again: the same request now does swap.
    swapped = into_now(client, c["id"], swap_out_task_id=a["id"])
    assert swapped.status_code == 200
    assert titles(board(client, p1)["now"]) == ["b", "c"]


def test_create_with_swap_out_task_is_ignored_while_now_has_room(
    client: TestClient, tmp_path: Path
) -> None:
    p1, _ = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")

    response = client.post(
        f"/api/projects/{p1}/tasks",
        json={"title": "b", "column": "now", "swap_out_task_id": a["id"]},
    )

    assert response.status_code == 201
    state = board(client, p1)
    assert titles(state["now"]) == ["a", "b"]
    assert state["next"] == []


def create_in_now(client: TestClient, project_id: int, title: str):
    return client.post(f"/api/projects/{project_id}/tasks", json={"title": title, "column": "now"})


@pytest.mark.parametrize("wip_limit", [3])
def test_a_higher_limit_takes_more_tasks_and_moves_the_target(
    client: TestClient, tmp_path: Path
) -> None:
    p1, p2 = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")
    make_task(client, p2, "b", column="now")
    assert board(client, p1)["wip"] == {"count": 2, "target": 2, "cap": 3, "over_target": False}
    make_task(client, p1, "c", column="now")
    assert board(client, p1)["wip"] == {"count": 3, "target": 2, "cap": 3, "over_target": True}
    d = make_task(client, p2, "d", column="next")

    refused = into_now(client, d["id"])

    assert refused.status_code == 409
    body = refused.json()
    assert (body["reason"], body["cap"], body["target"]) == ("wip_limit_reached", 3, 2)
    assert into_now(client, d["id"], swap_out_task_id=a["id"]).status_code == 200
    assert titles(board(client, p1)["now"]) == ["b", "c", "d"]


@pytest.mark.parametrize("wip_limit", [1])
def test_with_a_limit_of_one_a_single_task_is_not_over_target(
    client: TestClient, tmp_path: Path
) -> None:
    p1, _ = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")
    assert board(client, p1)["wip"] == {"count": 1, "target": 1, "cap": 1, "over_target": False}

    refused = create_in_now(client, p1, "b")

    body = refused.json()
    assert (body["reason"], body["cap"], body["target"]) == ("wip_limit_reached", 1, 1)
    assert [t["id"] for t in body["now_tasks"]] == [a["id"]]


@pytest.mark.parametrize("wip_limit", [1])
@pytest.mark.parametrize("path", ["start", "new-session"])
def test_opening_a_session_keeps_the_limit(client: TestClient, tmp_path: Path, path: str) -> None:
    p1, _ = two_projects(client, tmp_path)
    make_task(client, p1, "a", column="now")
    b = make_task(client, p1, "b", column="next")
    url = f"/api/tasks/{b['id']}/start" if path == "start" else f"/api/projects/{p1}/new-session"

    refused = client.post(url, json={})

    body = refused.json()
    assert (refused.status_code, body["reason"], body["cap"]) == (409, "wip_limit_reached", 1)


@contextmanager
def restarted(database_file: Path, tmp_path: Path, wip_limit: int) -> Iterator[TestClient]:
    """cdeck started again on the same database, with another WIP limit."""
    settings = Settings(
        database_url=f"sqlite:///{database_file}",
        frontend_dist=tmp_path / "no-dist",
        wip_limit=wip_limit,
    )
    with TestClient(
        create_app(settings, session_host=FakeSessionHost(), agents=installed_agents(settings))
    ) as client:
        yield client


@pytest.mark.parametrize("wip_limit", [3])
def test_lowering_the_limit_keeps_now_and_refuses_only_new_entries(
    client: TestClient, tmp_path: Path, database_file: Path
) -> None:
    p1, p2 = two_projects(client, tmp_path)
    a = make_task(client, p1, "a", column="now")
    b = make_task(client, p2, "b", column="now")
    make_task(client, p1, "c", column="now")
    d = make_task(client, p2, "d", column="next")

    with restarted(database_file, tmp_path, wip_limit=1) as lowered:
        assert titles(board(lowered, p1)["now"]) == ["a", "b", "c"]
        assert board(lowered, p1)["wip"] == {
            "count": 3,
            "target": 1,
            "cap": 1,
            "over_target": True,
        }
        refusals = [
            into_now(lowered, d["id"]),
            into_now(lowered, d["id"], swap_out_task_id=a["id"]),
            create_in_now(lowered, p1, "e"),
            lowered.post(f"/api/tasks/{d['id']}/start", json={}),
        ]
        for refused in refusals:
            body = refused.json()
            assert (refused.status_code, body["reason"]) == (409, "now_over_limit")
            assert (body["cap"], body["target"]) == (1, 1)
            assert body["message"] == (
                "Now holds 3 Tasks, more than the WIP limit of 1. Move Tasks out of Now first."
            )
        assert titles(board(lowered, p1)["now"]) == ["a", "b", "c"]

        assert move(lowered, a["id"], "later", 0).status_code == 200
        assert move(lowered, b["id"], "later", 0).status_code == 200
        full = into_now(lowered, d["id"])
        assert full.json()["reason"] == "wip_limit_reached"
        swap_out = full.json()["now_tasks"][0]["id"]
        assert into_now(lowered, d["id"], swap_out_task_id=swap_out).status_code == 200
        assert titles(board(lowered, p2)["now"]) == ["d"]


@pytest.mark.parametrize("value", [0, -1, 1.5])
def test_a_limit_below_one_or_not_whole_is_refused_at_startup(value: float) -> None:
    with pytest.raises(ValidationError, match="wip_limit"):
        Settings(wip_limit=value)


@pytest.mark.parametrize("value", ["0", "-1", "two"])
def test_the_environment_variable_is_checked_at_startup(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("CDECK_WIP_LIMIT", value)
    with pytest.raises(ValidationError, match="wip_limit"):
        Settings()


def test_the_environment_variable_sets_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CDECK_WIP_LIMIT", "5")
    assert Settings().wip_limit == 5
