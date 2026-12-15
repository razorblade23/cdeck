"""One Card per Parent Task: Child Tasks have none outside Now, and what the Parent Card shows."""

from pathlib import Path

from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_child_tasks import project, read, set_parent
from test_desk import add_run
from test_tasks import board, make_task


def move(client: TestClient, task_id: int, column: str, **extra):
    return client.post(
        f"/api/tasks/{task_id}/move", json={"column": column, "position": 0, **extra}
    )


def ids(tasks: list[dict]) -> list[int]:
    return [t["id"] for t in tasks]


def test_child_tasks_outside_now_are_not_on_the_board(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "spec", column="next")
    open_one = make_task(client, pid, "open", parent_id=parent["id"])
    done_one = make_task(client, pid, "done", parent_id=parent["id"])
    assert move(client, done_one["id"], "done").status_code == 200
    lone = make_task(client, pid, "lone", column="next")

    shown = board(client, pid)

    assert ids(shown["next"]) == [parent["id"], lone["id"]]
    assert shown["later"] == [] and shown["done"] == []
    assert open_one["id"] not in ids(shown["next"])
    assert shown["next"][0]["child_progress"] == {"done": 1, "total": 2}


def test_a_child_task_in_now_has_a_card_naming_its_parent(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "the spec")
    child = make_task(client, pid, "ticket", parent_id=parent["id"])

    assert move(client, child["id"], "now").status_code == 200

    (card,) = board(client, pid)["now"]
    assert card["id"] == child["id"] and card["parent_title"] == "the spec"
    assert board(client, pid)["wip"]["count"] == 1


def test_a_child_task_in_now_that_has_children_is_a_card_like_any_other(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    top = make_task(client, pid)
    middle = make_task(client, pid, "middle", parent_id=top["id"])
    make_task(client, pid, "bottom", parent_id=middle["id"])
    move(client, middle["id"], "now")

    (card,) = board(client, pid)["now"]

    assert card["id"] == middle["id"] and card["child_progress"] == {"done": 0, "total": 1}


def test_leaving_now_puts_a_child_task_back_in_its_parent(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, column="next")
    child = make_task(client, pid, parent_id=parent["id"])
    move(client, child["id"], "now")

    moved = move(client, child["id"], "next")

    assert moved.status_code == 200 and moved.json()["column"] == "later"
    shown = board(client, pid)
    assert shown["now"] == [] and ids(shown["next"]) == [parent["id"]]


def test_a_swap_puts_the_child_task_it_pushes_out_back_in_its_parent(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, column="next")
    child = make_task(client, pid, parent_id=parent["id"])
    other = make_task(client, pid, "other")
    move(client, child["id"], "now")
    second = make_task(client, pid, "second", column="now")
    assert second["column"] == "now"

    swapped = move(client, other["id"], "now", swap_out_task_id=child["id"])

    assert swapped.status_code == 200, swapped.text
    assert read(client, child["id"])["column"] == "later"
    assert child["id"] not in ids(board(client, pid)["next"] + board(client, pid)["later"])


def test_an_open_child_task_cannot_be_put_in_next_or_later_by_itself(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, column="next")
    child = make_task(client, pid, parent_id=parent["id"])

    for column in ("next", "later"):
        refused = move(client, child["id"], column)
        assert refused.status_code == 409
        assert refused.json()["reason"] == "child_place_is_parents"
    assert read(client, child["id"])["column"] == "later"


def test_a_done_child_task_is_reopened_as_open_or_started(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    child = make_task(client, pid, parent_id=parent["id"])
    move(client, child["id"], "done")

    assert move(client, child["id"], "next").status_code == 200
    assert read(client, child["id"])["column"] == "later"  # open: stored as Later
    assert move(client, child["id"], "now").status_code == 200


def test_a_child_task_is_not_created_in_next(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)

    refused = client.post(
        f"/api/projects/{pid}/tasks",
        json={"title": "t", "column": "next", "parent_id": parent["id"]},
    )

    assert refused.status_code == 409
    assert refused.json()["reason"] == "child_place_is_parents"


def test_a_task_put_under_a_parent_leaves_the_board_and_closes_the_gap(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent", column="later")
    a = make_task(client, pid, "a", column="next")
    b = make_task(client, pid, "b", column="next")
    c = make_task(client, pid, "c", column="next")

    set_parent(client, b["id"], parent["id"])

    shown = board(client, pid)
    assert ids(shown["next"]) == [a["id"], c["id"]]
    assert [t["position"] for t in shown["next"]] == [0, 1]
    assert ids(shown["later"]) == [parent["id"]]
    assert read(client, b["id"])["column"] == "later"


def test_a_task_in_now_or_done_keeps_its_place_when_put_under_a_parent(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    in_now = make_task(client, pid, column="now")
    in_done = make_task(client, pid, column="done")

    set_parent(client, in_now["id"], parent["id"])
    set_parent(client, in_done["id"], parent["id"])

    assert read(client, in_now["id"])["column"] == "now"
    assert read(client, in_done["id"])["column"] == "done"


def test_a_task_taken_out_of_its_parent_goes_to_the_parents_column_or_later(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    in_next = make_task(client, pid, "in next", column="next")
    existing = make_task(client, pid, "existing", column="next")
    in_later = make_task(client, pid, "in later", column="later")
    in_now = make_task(client, pid, "in now", column="now")
    kids = [make_task(client, pid, f"k{i}") for i in range(4)]
    for kid, parent in zip(kids, (in_next, in_later, in_now, in_next), strict=True):
        set_parent(client, kid["id"], parent["id"])
    move(client, kids[3]["id"], "done")

    for kid in kids[:3]:
        assert set_parent(client, kid["id"], None).status_code == 200

    shown = board(client, pid)
    assert ids(shown["next"]) == [in_next["id"], existing["id"], kids[0]["id"]]
    assert ids(shown["later"]) == [in_later["id"], kids[1]["id"], kids[2]["id"]]
    assert [t["position"] for t in shown["next"]] == [0, 1, 2]
    # One in Done stays there when taken out.
    set_parent(client, kids[3]["id"], None)
    assert ids(board(client, pid)["done"]) == [kids[3]["id"]]


def test_the_children_of_a_deleted_parent_come_onto_the_board(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, column="next")
    child = make_task(client, pid, parent_id=parent["id"])

    assert client.delete(f"/api/tasks/{parent['id']}").status_code == 204

    assert ids(board(client, pid)["next"]) == [child["id"]]


def test_the_parent_card_counts_what_needs_you_at_every_level(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    middle = make_task(client, pid, "middle", parent_id=parent["id"])
    deep = make_task(client, pid, "deep", parent_id=middle["id"])
    busy = make_task(client, pid, "busy", parent_id=middle["id"])
    quiet = make_task(client, pid, "quiet", parent_id=parent["id"])
    session_host.open(deep["id"])
    session_host.report(deep["id"], "needs_input")
    session_host.open(busy["id"])
    session_host.report(busy["id"], "working")
    add_run(client, quiet, "running", ("build", "agent"))

    card = board(client, pid)["later"][0]

    assert card["inside"] == {"needs_you": 1, "live_sessions": 2, "runs_in_progress": 1}
    assert read(client, middle["id"])["inside"] == {
        "needs_you": 1,
        "live_sessions": 2,
        "runs_in_progress": 0,
    }
    assert read(client, deep["id"])["inside"] is None


def test_a_run_at_a_gate_below_needs_you(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid)
    child = make_task(client, pid, parent_id=parent["id"])
    add_run(client, child, "at_gate", ("go", "gate"))

    assert read(client, parent["id"])["inside"]["needs_you"] == 1


def test_a_task_with_nothing_below_it_has_no_markers(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    task = make_task(client, pid)

    assert board(client, pid)["later"][0]["inside"] is None
    assert task["inside"] is None


def test_the_desk_names_the_parent_of_a_child_task(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "the spec")
    child = make_task(client, pid, "ticket", parent_id=parent["id"])
    lone = make_task(client, pid, "lone")
    for task in (child, lone):
        session_host.open(task["id"])
        session_host.report(task["id"], "needs_input")
    run_task = make_task(client, pid, "running one", parent_id=parent["id"])
    add_run(client, run_task, "running", ("build", "agent"))

    shown = client.get("/api/desk").json()

    assert {i["task_id"]: i["parent_title"] for i in shown["needs_you"]} == {
        child["id"]: "the spec",
        lone["id"]: None,
    }
    assert [i["parent_title"] for i in shown["in_progress"]] == ["the spec"]
