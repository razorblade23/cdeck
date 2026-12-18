"""Removing a blocker link that would start a Queued Run, or giving a Task in Done `wontfix` when
that Cancels the Runs waiting for it, is refused with `queued_runs` until you answer, and refused
an Agent outright (ADR-0039).
"""

from pathlib import Path

from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatched, get_run
from test_blockers import block, pair, read, unblock
from test_tasks import make_task
from workflow_helpers import write_workflow

GATE = (
    "version: 1\nprojects: [p]\nsteps:\n  - id: ask\n    type: gate\n    message: Go?\n"
    "    answers: [go, no]\n"
)
AGENT = {"X-Cdeck-Author": "agent"}


def blockers_of(client: TestClient, task_id: int) -> list[int]:
    return [b["id"] for b in read(client, task_id)["blocked_by"]]


def held(client: TestClient, run_id: int) -> list[int]:
    run = get_run(client, run_id)
    assert run["state"] == "queued" and run["queued_for"] == "task_blocked", run
    return [h["id"] for h in run["held_by"]]


def freed(client: TestClient, run_id: int) -> bool:
    client.app.state.runs.look()
    return get_run(client, run_id)["state"] == "at_gate"


def unblock_answering(client: TestClient, task_id: int, blocker_id: int, answered: list[int]):
    return unblock(client, task_id, blocker_id, json={"runs_answered": answered})


def add_label(client: TestClient, task_id: int, name: str = "wontfix", **kwargs):
    return client.post(f"/api/tasks/{task_id}/labels", json={"name": name, **kwargs})


def waiting(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[int, int, int, dict]:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    return pid, task_id, blocker_id, dispatched(client, task_id, "go")


def test_removing_a_link_that_would_start_a_run_is_refused_naming_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)

    refused = unblock(client, task_id, blocker_id)

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "queued_runs"
    assert body["runs"] == [
        {"id": run["id"], "task_id": task_id, "task_title": "second", "effect": "start"}
    ]
    assert f"Run {run['id']} on T-{task_id}" in body["message"]
    assert blockers_of(client, task_id) == [blocker_id]
    assert held(client, run["id"]) == [blocker_id]


def test_answering_every_run_removes_the_link_and_frees_the_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)

    done = unblock_answering(client, task_id, blocker_id, [run["id"]])

    assert done.status_code == 200, done.text
    assert blockers_of(client, task_id) == []
    assert freed(client, run["id"])


def test_only_the_runs_freed_are_named(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    # T-700 blocks T-690 and T-661; T-690 blocks T-661 as well.
    pid, t690, t700, run_114 = waiting(client, tmp_path, workflows)
    t661 = make_task(client, pid, "third")["id"]
    block(client, t661, t700)
    block(client, t661, t690)
    run_115 = dispatched(client, t661, "go")

    refused = unblock(client, t690, t700)

    assert [r["id"] for r in refused.json()["runs"]] == [run_114["id"]]
    assert unblock_answering(client, t690, t700, [run_114["id"]]).status_code == 200
    assert freed(client, run_114["id"])
    assert held(client, run_115["id"]) == [t700, t690]


def test_a_set_that_grew_is_refused_again_and_one_that_shrank_goes_ahead(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, first = waiting(client, tmp_path, workflows)
    moved(client, blocker_id, "done")
    assert [r["id"] for r in add_label(client, blocker_id).json()["runs"]] == [first["id"]]
    later = make_task(client, pid, "later")["id"]
    block(client, later, blocker_id)
    block(client, later, make_task(client, pid, "still open")["id"])
    second = dispatched(client, later, "go")

    again = add_label(client, blocker_id, runs_answered=[first["id"]])

    assert again.status_code == 409
    assert [r["id"] for r in again.json()["runs"]] == [first["id"], second["id"]]
    assert read(client, blocker_id)["labels"] == []

    assert client.post(f"/api/runs/{first['id']}/cancel").status_code in (200, 204)
    shrank = add_label(client, blocker_id, runs_answered=[first["id"], second["id"]])
    assert shrank.status_code == 200, shrank.text
    assert get_run(client, second["id"])["cancelled_by"] == "blocker_dropped"


def test_a_run_another_open_blocker_holds_is_not_named(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    other = make_task(client, pid, "still open")["id"]
    block(client, task_id, other)

    response = unblock(client, task_id, blocker_id)

    assert response.status_code == 200, response.text
    assert held(client, run["id"]) == [other]


def test_a_link_that_holds_no_run_is_removed_as_before_by_you_or_an_agent(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    other = make_task(client, pid, "third")["id"]
    block(client, task_id, other)

    assert unblock(client, task_id, blocker_id).status_code == 200
    assert unblock(client, task_id, other, headers=AGENT).status_code == 200
    assert blockers_of(client, task_id) == []


def test_an_agent_may_not_remove_a_link_that_would_start_a_run_even_answering(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)

    refused = unblock(
        client, task_id, blocker_id, json={"runs_answered": [run["id"]]}, headers=AGENT
    )

    assert refused.status_code == 403
    body = refused.json()
    assert body["reason"] == "agent_forbidden"
    assert [(r["id"], r["effect"]) for r in body["runs"]] == [(run["id"], "start")]
    assert "on the board" in body["message"]
    assert blockers_of(client, task_id) == [blocker_id]
    assert held(client, run["id"]) == [blocker_id]


def test_wontfix_on_a_blocker_in_done_names_every_run_it_cancels(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    block(client, task_id, make_task(client, pid, "still open")["id"])  # holds it as well
    moved(client, blocker_id, "done")

    refused = add_label(client, blocker_id)

    assert refused.status_code == 409
    assert refused.json()["reason"] == "queued_runs"
    assert refused.json()["runs"] == [
        {"id": run["id"], "task_id": task_id, "task_title": "second", "effect": "cancel"}
    ]
    assert "Cancel" in refused.json()["message"]
    assert read(client, blocker_id)["labels"] == []
    assert get_run(client, run["id"])["state"] == "queued"

    done = add_label(client, blocker_id, runs_answered=[run["id"]])

    assert done.status_code == 200, done.text
    assert [x["name"] for x in done.json()["labels"]] == ["wontfix"]
    assert get_run(client, run["id"])["cancelled_by"] == "blocker_dropped"


def test_an_agent_may_not_give_wontfix_that_cancels_a_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)
    moved(client, blocker_id, "done")

    refused = client.post(
        f"/api/tasks/{blocker_id}/labels",
        json={"name": "wontfix", "runs_answered": [run["id"]]},
        headers=AGENT,
    )

    assert refused.status_code == 403
    assert refused.json()["reason"] == "agent_forbidden"
    assert [(r["id"], r["effect"]) for r in refused.json()["runs"]] == [(run["id"], "cancel")]
    assert get_run(client, run["id"])["state"] == "queued"


def test_a_label_that_affects_no_run_is_added_as_before_by_you_or_an_agent(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)

    assert add_label(client, blocker_id).status_code == 200  # not in Done: drops nothing
    other = make_task(client, read(client, blocker_id)["project_id"], "free")["id"]
    moved(client, other, "done")
    agent = client.post(f"/api/tasks/{other}/labels", json={"name": "wontfix"}, headers=AGENT)
    assert agent.status_code == 200, agent.text
    assert get_run(client, run["id"])["state"] == "queued"


def test_removing_wontfix_from_a_task_in_done_never_asks(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    assert add_label(client, blocker_id).status_code == 200
    moved(client, blocker_id, "done")
    dispatched(client, task_id, "go")

    response = client.delete(f"/api/tasks/{blocker_id}/labels", params={"name": "wontfix"})

    assert response.status_code == 200, response.text


def delete(client: TestClient, task_id: int, answered: list[int] | None = None, **params):
    return client.delete(
        f"/api/tasks/{task_id}", params={**params, "runs_answered": answered or []}
    )


def gone(client: TestClient, task_id: int) -> bool:
    return client.get(f"/api/tasks/{task_id}").status_code == 404


def test_deleting_a_blocker_that_would_start_a_run_is_refused_naming_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)

    refused = delete(client, blocker_id)

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "queued_runs"
    assert body["runs"] == [
        {"id": run["id"], "task_id": task_id, "task_title": "second", "effect": "start"}
    ]
    assert f"Deleting T-{blocker_id}" in body["message"]
    assert not gone(client, blocker_id)
    assert held(client, run["id"]) == [blocker_id]


def test_answering_every_run_deletes_the_blocker_and_frees_the_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)

    done = delete(client, blocker_id, [run["id"]])

    assert done.status_code == 204, done.text
    assert gone(client, blocker_id)
    assert freed(client, run["id"])


def test_deleting_a_parent_names_the_run_its_child_holds_in_one_refusal(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    top = make_task(client, pid, "parent")["id"]
    assert client.put(f"/api/tasks/{blocker_id}/parent", json={"parent_id": top}).status_code == 200

    refused = delete(client, top, children="delete")

    assert refused.status_code == 409
    assert [(r["id"], r["task_id"]) for r in refused.json()["runs"]] == [(run["id"], task_id)]
    assert not gone(client, top) and not gone(client, blocker_id)
    assert delete(client, top, children="keep").status_code == 204  # the child stays: no Run

    assert held(client, run["id"]) == [blocker_id]


def test_a_delete_answered_for_fewer_runs_than_now_is_refused_again(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, _, blocker_id, first = waiting(client, tmp_path, workflows)
    later = make_task(client, pid, "later")["id"]
    block(client, later, blocker_id)
    second = dispatched(client, later, "go")

    again = delete(client, blocker_id, [first["id"]])

    assert again.status_code == 409
    assert [r["id"] for r in again.json()["runs"]] == [first["id"], second["id"]]
    assert not gone(client, blocker_id)

    assert client.post(f"/api/runs/{first['id']}/cancel").status_code in (200, 204)
    shrank = delete(client, blocker_id, [first["id"], second["id"]])
    assert shrank.status_code == 204, shrank.text
    assert freed(client, second["id"])


def test_deleting_a_blocker_another_open_one_shares_names_no_run_and_keeps_it_held(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    other = make_task(client, pid, "still open")["id"]
    block(client, task_id, other)

    assert delete(client, blocker_id).status_code == 204
    assert held(client, run["id"]) == [other]


def test_runs_on_the_tasks_deleted_are_not_named(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    assert delete(client, task_id).status_code == 204  # its own Run is not asked about

    task_id = make_task(client, pid, "parent")["id"]
    assert (
        client.put(f"/api/tasks/{blocker_id}/parent", json={"parent_id": task_id}).status_code
        == 200
    )
    block(client, task_id, blocker_id)
    dispatched(client, task_id, "go")

    assert delete(client, task_id, children="delete").status_code == 204
    assert gone(client, task_id) and gone(client, blocker_id)


def test_a_delete_that_frees_no_run_goes_ahead_as_before(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)

    assert client.delete(f"/api/tasks/{task_id}").status_code == 204
    assert client.delete(f"/api/tasks/{blocker_id}").status_code == 204
