from pathlib import Path

from fastapi.testclient import TestClient
from test_moves import move
from test_projects import make_project
from test_tasks import board, make_task, titles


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
