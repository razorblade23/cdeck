"""Blockers: setting them, the rules, what is Blocked and when, and what a Blocked Task refuses
(ADR-0036).
"""

from pathlib import Path

from fastapi.testclient import TestClient
from helpers import moved
from test_projects import make_project
from test_tasks import board, make_task

AGENT = {"X-Cdeck-Author": "agent"}


def block(client: TestClient, task_id: int, blocker_id: int, **kwargs):
    return client.post(f"/api/tasks/{task_id}/blockers", json={"blocker_id": blocker_id}, **kwargs)


def unblock(client: TestClient, task_id: int, blocker_id: int, **kwargs):
    return client.request("DELETE", f"/api/tasks/{task_id}/blockers/{blocker_id}", **kwargs)


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def project(client: TestClient, tmp_path: Path, name: str = "p") -> int:
    return make_project(client, tmp_path, name=name)["id"]


def pair(client: TestClient, tmp_path: Path) -> tuple[int, int, int]:
    """A Project with a blocker and a Task it blocks."""
    pid = project(client, tmp_path)
    blocker, task = make_task(client, pid, "first"), make_task(client, pid, "second")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    return pid, task["id"], blocker["id"]


def test_a_task_has_no_blockers_at_first(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, project(client, tmp_path))

    assert task["blocked_by"] == [] and task["blocks"] == []
    assert task["blocked"] is False


def test_a_blocker_blocks_until_it_is_in_done(client: TestClient, tmp_path: Path) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)

    shown = read(client, task_id)
    assert shown["blocked"] is True
    assert shown["blocked_by"] == [
        {
            "id": blocker_id,
            "number": blocker_id,
            "title": "first",
            "column": "later",
            "parent_id": None,
            "parent_number": None,
            "wontfix": False,
            "in_intake": False,
        }
    ]
    assert [b["id"] for b in read(client, blocker_id)["blocks"]] == [task_id]

    moved(client, blocker_id, "done")
    assert read(client, task_id)["blocked"] is False
    assert [b["id"] for b in read(client, task_id)["blocked_by"]] == [blocker_id]  # kept, not gone


def test_a_blocker_that_leaves_done_blocks_again(client: TestClient, tmp_path: Path) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    moved(client, blocker_id, "done")

    moved(client, blocker_id, "next")

    assert read(client, task_id)["blocked"] is True


def test_every_blocker_must_be_in_done(client: TestClient, tmp_path: Path) -> None:
    pid, task_id, first = pair(client, tmp_path)
    second = make_task(client, pid, "third")["id"]
    block(client, task_id, second)

    moved(client, first, "done")
    assert read(client, task_id)["blocked"] is True
    moved(client, second, "done")
    assert read(client, task_id)["blocked"] is False


def test_a_blocker_is_removed(client: TestClient, tmp_path: Path) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)

    shown = unblock(client, task_id, blocker_id).json()

    assert shown["blocked_by"] == [] and shown["blocked"] is False
    assert read(client, blocker_id)["blocks"] == []
    assert unblock(client, task_id, blocker_id).status_code == 200  # nothing to remove


def test_adding_a_blocker_twice_keeps_one(client: TestClient, tmp_path: Path) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)

    assert block(client, task_id, blocker_id).status_code == 200

    assert len(read(client, task_id)["blocked_by"]) == 1


def test_an_agent_may_set_and_remove_blockers(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    one, two = make_task(client, pid), make_task(client, pid)

    assert block(client, two["id"], one["id"], headers=AGENT).status_code == 200
    assert read(client, two["id"])["blocked"] is True
    assert unblock(client, two["id"], one["id"], headers=AGENT).status_code == 200
    assert read(client, two["id"])["blocked"] is False


def test_a_task_cannot_block_itself(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, project(client, tmp_path))

    response = block(client, task["id"], task["id"])

    assert response.status_code == 422
    assert response.json()["reason"] == "blocker_self"


def test_a_blocker_from_another_project_is_refused(client: TestClient, tmp_path: Path) -> None:
    one = make_task(client, project(client, tmp_path, "one"))
    two = make_task(client, project(client, tmp_path, "two"))

    response = block(client, one["id"], two["id"])

    assert response.status_code == 422
    assert response.json()["reason"] == "blocker_other_project"


def test_a_missing_blocker_is_refused(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, project(client, tmp_path))

    assert block(client, task["id"], 9999).status_code == 404


def test_a_loop_is_refused_directly_and_through_others(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    a, b, c = (make_task(client, pid, name)["id"] for name in "abc")
    assert block(client, b, a).status_code == 200  # b waits on a
    assert block(client, c, b).status_code == 200  # c waits on b

    direct = block(client, a, b)
    through = block(client, a, c)

    assert direct.status_code == through.status_code == 422
    assert direct.json()["reason"] == "blocker_loop"
    assert through.json()["reason"] == "blocker_loop"


def waiting_through_the_tree(client: TestClient, tmp_path: Path) -> tuple[int, dict, dict, dict]:
    """Project, a Parent Task, its Child Task and an outside Task that is Blocked by the parent."""
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    child = make_task(client, pid, "child", parent_id=parent["id"])
    outside = make_task(client, pid, "outside")
    assert block(client, outside["id"], parent["id"]).status_code == 200
    return pid, parent, child, outside


def test_a_loop_through_the_tree_is_refused_for_a_blocker(
    client: TestClient, tmp_path: Path
) -> None:
    _, _, child, outside = waiting_through_the_tree(client, tmp_path)

    response = block(client, child["id"], outside["id"])  # the parent waits for the child

    assert response.status_code == 422
    assert response.json()["reason"] == "blocker_loop"


def test_a_loop_through_a_deeper_tree_is_refused(client: TestClient, tmp_path: Path) -> None:
    pid, _, child, outside = waiting_through_the_tree(client, tmp_path)
    grandchild = make_task(client, pid, "grandchild", parent_id=child["id"])

    response = block(client, grandchild["id"], outside["id"])

    assert response.json()["reason"] == "blocker_loop"


def test_a_parent_that_closes_a_loop_through_the_tree_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    pid, parent, _, outside = waiting_through_the_tree(client, tmp_path)
    waiting = make_task(client, pid, "waiting")
    assert block(client, waiting["id"], outside["id"]).status_code == 200

    response = client.put(f"/api/tasks/{waiting['id']}/parent", json={"parent_id": parent["id"]})

    assert response.status_code == 422
    assert response.json()["reason"] == "blocker_loop"
    assert read(client, waiting["id"])["parent_id"] is None


def test_a_new_task_that_closes_a_loop_through_the_tree_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    pid, parent, _, outside = waiting_through_the_tree(client, tmp_path)

    response = client.post(
        f"/api/projects/{pid}/tasks",
        json={"title": "new", "parent_id": parent["id"], "blocked_by": [outside["id"]]},
    )

    assert response.status_code == 422
    assert response.json()["reason"] == "blocker_loop"
    assert len(client.get(f"/api/projects/{pid}/tasks").json()) == 3


def test_a_parent_sibling_or_any_other_task_may_block(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    one = make_task(client, pid, "one", parent_id=parent["id"])
    two = make_task(client, pid, "two", parent_id=parent["id"])
    elsewhere = make_task(client, pid, "elsewhere")
    uncle_child = make_task(client, pid, "nephew", parent_id=elsewhere["id"])

    assert block(client, two["id"], one["id"]).status_code == 200
    assert block(client, two["id"], elsewhere["id"]).status_code == 200
    assert block(client, two["id"], uncle_child["id"]).status_code == 200


def test_an_ancestor_or_descendant_may_not_block(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    top = make_task(client, pid, "top")
    middle = make_task(client, pid, "middle", parent_id=top["id"])
    bottom = make_task(client, pid, "bottom", parent_id=middle["id"])

    for task, blocker in [
        (bottom, top),
        (bottom, middle),
        (top, bottom),
        (middle, top),
        (top, middle),
    ]:
        response = block(client, task["id"], blocker["id"])
        assert response.status_code == 422, (task["title"], blocker["title"])
        assert response.json()["reason"] == "blocker_in_tree"


def test_a_parent_that_would_put_a_blocker_above_or_below_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent, task, blocker = (make_task(client, pid, n) for n in ("parent", "task", "blocker"))
    block(client, task["id"], blocker["id"])

    under_blocker = client.put(f"/api/tasks/{task['id']}/parent", json={"parent_id": blocker["id"]})
    blocker_under = client.put(f"/api/tasks/{blocker['id']}/parent", json={"parent_id": task["id"]})

    assert under_blocker.status_code == blocker_under.status_code == 422
    assert under_blocker.json()["reason"] == "parent_blocker"
    assert read(client, task["id"])["parent_id"] is None
    # Beside it, or under another Task, is fine.
    ok = client.put(f"/api/tasks/{task['id']}/parent", json={"parent_id": parent["id"]})
    assert ok.status_code == 200


def test_a_parent_that_makes_a_blocker_of_a_descendant_an_ancestor_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    task, child, blocker = (make_task(client, pid, n) for n in ("task", "child", "blocker"))
    client.put(f"/api/tasks/{child['id']}/parent", json={"parent_id": task["id"]})
    block(client, child["id"], blocker["id"])

    response = client.put(f"/api/tasks/{task['id']}/parent", json={"parent_id": blocker["id"]})

    assert response.status_code == 422
    assert response.json()["reason"] == "parent_blocker"


def test_the_board_shows_what_is_blocked_and_blocked_child_tasks(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "spec")
    free = make_task(client, pid, "free", parent_id=parent["id"])
    first = make_task(client, pid, "first", parent_id=parent["id"])
    waiting = make_task(client, pid, "waiting", parent_id=parent["id"])
    block(client, waiting["id"], first["id"])

    cards = {t["id"]: t for t in board(client, pid)["later"]}

    assert cards[parent["id"]]["blocked_child_ids"] == [waiting["id"]]
    assert read(client, waiting["id"])["blocked"] is True  # the Child Tasks have no Card here
    assert read(client, free["id"])["blocked"] is False


def test_a_blocker_in_done_as_wontfix_frees_the_task_and_says_so(
    client: TestClient, tmp_path: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    client.post(f"/api/tasks/{blocker_id}/labels", json={"name": "wontfix"})
    assert read(client, task_id)["freed_by_wontfix"] == []  # not in Done yet

    moved(client, blocker_id, "done")

    shown = read(client, task_id)
    assert shown["blocked"] is False
    assert shown["freed_by_wontfix"] == [blocker_id]
    assert shown["blocked_by"][0]["wontfix"] is True


def test_a_deleted_blocker_no_longer_blocks_and_a_deleted_task_leaves_no_rows(
    client: TestClient, tmp_path: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    other = make_task(client, pid, "third")["id"]
    block(client, other, task_id)

    assert client.delete(f"/api/tasks/{blocker_id}").status_code == 204
    assert read(client, task_id)["blocked_by"] == []
    assert read(client, task_id)["blocked"] is False

    assert client.delete(f"/api/tasks/{task_id}").status_code == 204
    assert read(client, other)["blocked_by"] == []


# --- what a Blocked Task refuses ------------------------------------------------------------


def choices_of(client: TestClient, task_id: int) -> list[int]:
    response = client.get(f"/api/tasks/{task_id}/blocker-choices")
    assert response.status_code == 200, response.text
    return [c["id"] for c in response.json()]


def test_the_choices_of_blockers_are_what_the_rules_accept_child_tasks_included(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    parent = make_task(client, pid, "parent")
    one = make_task(client, pid, "one", parent_id=parent["id"])
    two = make_task(client, pid, "two", parent_id=parent["id"])
    held = make_task(client, pid, "held")
    elsewhere = make_task(client, pid, "elsewhere")
    other_project = make_task(client, project(client, tmp_path, "other"), "theirs")
    block(client, two["id"], held["id"])

    assert choices_of(client, two["id"]) == [one["id"], elsewhere["id"]]
    assert other_project["id"] not in choices_of(client, one["id"])
    assert parent["id"] not in choices_of(client, one["id"])  # above it


def test_the_choices_of_blockers_leave_out_those_that_would_loop(
    client: TestClient, tmp_path: Path
) -> None:
    pid, parent, child, outside = waiting_through_the_tree(client, tmp_path)
    blocked_by_child = make_task(client, pid, "later")
    block(client, blocked_by_child["id"], child["id"])

    assert outside["id"] not in choices_of(client, child["id"])  # through the tree
    assert blocked_by_child["id"] not in choices_of(client, child["id"])  # directly
    assert choices_of(client, outside["id"]) == [child["id"], blocked_by_child["id"]]


def test_the_choices_of_blockers_are_the_open_tasks_without_the_task_itself(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    task = make_task(client, pid, "task")["id"]
    placed = {c: make_task(client, pid, c)["id"] for c in ("now", "next", "later", "done")}
    for column, task_id in placed.items():
        moved(client, task_id, column)

    offered = choices_of(client, task)

    assert offered == [placed["now"], placed["next"], placed["later"]]
    assert task not in offered
    # Only not offered: the rules still accept a blocker in Done.
    assert block(client, task, placed["done"]).status_code == 200


def test_the_choices_of_blockers_offer_open_child_tasks_and_not_those_in_done(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    task = make_task(client, pid, "task")["id"]
    parent = make_task(client, pid, "parent")["id"]
    still_open = make_task(client, pid, "open", parent_id=parent)["id"]
    finished = make_task(client, pid, "finished", parent_id=parent)["id"]
    moved(client, finished, "done")

    assert choices_of(client, task) == [parent, still_open]


def test_a_task_moved_out_of_done_is_offered_as_a_blocker_again(
    client: TestClient, tmp_path: Path
) -> None:
    pid = project(client, tmp_path)
    task, other = make_task(client, pid, "task")["id"], make_task(client, pid, "other")["id"]
    moved(client, other, "done")
    assert choices_of(client, task) == []

    moved(client, other, "next")

    assert choices_of(client, task) == [other]


def test_the_board_counts_the_blocked_tasks_not_in_done(client: TestClient, tmp_path: Path) -> None:
    pid = project(client, tmp_path)
    other = project(client, tmp_path, name="other")
    first, second, third = (make_task(client, pid, name) for name in ("first", "second", "third"))
    parent = make_task(client, pid, "parent")
    child = client.post(
        f"/api/projects/{pid}/tasks", json={"title": "child", "parent_id": parent["id"]}
    ).json()
    assert board(client, pid)["blocked_total"] == 0

    # Two blockers make one Blocked Task, and a Child Task without a Card counts too.
    for blocker in (first, second):
        block(client, third["id"], blocker["id"])
    block(client, child["id"], first["id"])
    assert board(client, pid)["blocked_total"] == 2
    assert board(client, other)["blocked_total"] == 0

    # Still Blocked by the second one.
    moved(client, first["id"], "done")
    assert board(client, pid)["blocked_total"] == 1

    # A Blocked Task in Done waits for nothing.
    moved(client, third["id"], "done")
    assert board(client, pid)["blocked_total"] == 0
