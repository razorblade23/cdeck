"""Finishing, Swapping out, deleting and Syncing a Parent Task with open Child Tasks (ADR-0036)."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import move, moved, open_and_sync
from intake_helpers import sync_and_take_on
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_child_tasks import AGENT, read, set_parent
from test_projects import make_project
from test_start import started
from test_sync import REPO
from test_tasks import board, make_task
from workflow_helpers import write_workflow
from worktree_helpers import with_worktree

SPEC = {"finish_children": "wontfix"}


def move_with(client: TestClient, task_id: int, column: str, **more):
    return client.post(f"/api/tasks/{task_id}/move", json={"column": column, "position": 0, **more})


def tree(client: TestClient, tmp_path: Path) -> tuple[int, dict, dict, dict]:
    """A Project with a Task, its Child Task and that one's own Child Task, all open."""
    pid = make_project(client, tmp_path, "mine")["id"]
    top = make_task(client, pid, "spec")
    middle = make_task(client, pid, "ticket", parent_id=top["id"])
    leaf = make_task(client, pid, "step", parent_id=middle["id"])
    return pid, top, middle, leaf


def column_of(client: TestClient, task_id: int) -> str:
    return read(client, task_id)["column"]


def label_names(client: TestClient, task_id: int) -> list[str]:
    return [label["name"] for label in read(client, task_id)["labels"]]


def test_a_move_to_done_asks_about_open_child_tasks_at_every_level(
    client: TestClient, tmp_path: Path
) -> None:
    _, top, middle, leaf = tree(client, tmp_path)

    refused = move_with(client, top["id"], "done")

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "children_open"
    assert [c["id"] for c in body["children"]] == [middle["id"], leaf["id"]]
    assert body["task_id"] == top["id"]
    assert column_of(client, top["id"]) == "later"
    assert column_of(client, middle["id"]) == "later"


def test_finishing_them_as_wontfix_finishes_every_open_descendant(
    client: TestClient, tmp_path: Path
) -> None:
    _, top, middle, leaf = tree(client, tmp_path)

    assert move_with(client, top["id"], "done", **SPEC).status_code == 200

    for task in (top, middle, leaf):
        assert column_of(client, task["id"]) == "done"
    assert label_names(client, middle["id"]) == ["wontfix"]
    assert label_names(client, leaf["id"]) == ["wontfix"]
    assert label_names(client, top["id"]) == []  # only those that were not carried out


def test_child_tasks_already_in_done_are_no_question_and_keep_their_labels(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    parent = make_task(client, pid)
    child = make_task(client, pid, parent_id=parent["id"])
    moved(client, child["id"], "done")

    shown = read(client, parent["id"])
    assert shown["child_progress"] == {"done": 1, "total": 1}
    assert shown["column"] == "later"  # nothing moves it by itself
    assert move_with(client, parent["id"], "done").status_code == 200
    assert label_names(client, child["id"]) == []


def test_a_live_session_or_an_unfinished_run_refuses_the_whole_finish_naming_which(
    client: TestClient,
    tmp_path: Path,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
) -> None:
    pid, top, middle, leaf = tree(client, tmp_path)
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    started(client, middle["id"])
    run = dispatched(client, leaf["id"], "triage")

    refused = move_with(client, top["id"], "done", **SPEC)

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "children_busy"
    assert {b["id"]: b["why"] for b in body["busy"]} == {
        middle["id"]: ["a live Session"],
        leaf["id"]: ["an unfinished Run"],
    }
    assert f"T-{middle['id']}" in body["message"] and f"T-{leaf['id']}" in body["message"]
    assert column_of(client, top["id"]) == "later"
    assert column_of(client, leaf["id"]) == "later"
    assert label_names(client, leaf["id"]) == []
    (attempt_directory(run) / "cancel").write_text("")
    finished(client, run["id"])


def test_finishing_from_cdeck_task_is_refused_for_an_agent_with_the_reason(
    client: TestClient, tmp_path: Path
) -> None:
    _, top, middle, _ = tree(client, tmp_path)

    for body in ({}, {"children": "wontfix"}):
        refused = client.post(f"/api/tasks/{top['id']}/finish", json=body, headers=AGENT)
        assert refused.status_code == 403
        assert refused.json()["reason"] == "children_open"
    assert column_of(client, top["id"]) == "later"
    assert column_of(client, middle["id"]) == "later"


def test_the_finish_route_asks_you_and_then_finishes_with_your_answer(
    client: TestClient, tmp_path: Path
) -> None:
    _, top, middle, leaf = tree(client, tmp_path)

    asked = client.post(f"/api/tasks/{top['id']}/finish", json={})
    assert (asked.status_code, asked.json()["reason"]) == (409, "children_open")

    answered = client.post(f"/api/tasks/{top['id']}/finish", json={"children": "wontfix"})
    assert answered.status_code == 200
    assert [column_of(client, t["id"]) for t in (top, middle, leaf)] == ["done"] * 3


def test_an_agent_still_finishes_a_task_without_open_child_tasks(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)

    assert client.post(f"/api/tasks/{task['id']}/finish", json={}, headers=AGENT).status_code == 200


def fill_now_with_a_parent(client: TestClient, pid: int) -> tuple[dict, dict, dict]:
    parent = make_task(client, pid, "spec", column="now")
    child = make_task(client, pid, "ticket", parent_id=parent["id"])
    other = make_task(client, pid, "other", column="now")
    return parent, child, other


def test_a_swap_that_sends_a_parent_to_done_asks_and_takes_the_answer(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    parent, child, other = fill_now_with_a_parent(client, pid)
    entering = make_task(client, pid, "new")
    swap = {"swap_out_task_id": parent["id"], "swap_destination": "done"}

    refused = move_with(client, entering["id"], "now", **swap)

    assert (refused.status_code, refused.json()["reason"]) == (409, "children_open")
    assert refused.json()["task_id"] == parent["id"]
    assert column_of(client, parent["id"]) == "now"
    assert column_of(client, entering["id"]) == "later"

    assert move_with(client, entering["id"], "now", **swap, **SPEC).status_code == 200
    assert column_of(client, parent["id"]) == "done"
    assert column_of(client, child["id"]) == "done"
    assert label_names(client, child["id"]) == ["wontfix"]
    assert column_of(client, entering["id"]) == "now"


def test_a_swap_in_a_start_and_in_a_new_task_asks_the_same(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    pid = make_project(client, tmp_path)["id"]
    parent, child, _ = fill_now_with_a_parent(client, pid)
    swap = {"swap_out_task_id": parent["id"], "swap_destination": "done"}
    entering = make_task(client, pid, "new")

    start = client.post(f"/api/tasks/{entering['id']}/start", json=swap)
    create = client.post(
        f"/api/projects/{pid}/tasks", json={"title": "made", "column": "now", **swap}
    )

    assert [r.json()["reason"] for r in (start, create)] == ["children_open"] * 2
    assert column_of(client, parent["id"]) == "now"
    assert (
        client.post(f"/api/tasks/{entering['id']}/start", json={**swap, **SPEC}).status_code == 200
    )
    assert [column_of(client, t["id"]) for t in (parent, child)] == ["done", "done"]


def test_a_start_whose_swap_finishes_a_blocking_child_asks_about_its_run_last(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost, workflows: Path
) -> None:
    pid = make_project(client, tmp_path, "mine")["id"]
    parent, child, _ = fill_now_with_a_parent(client, pid)
    waiter = make_task(client, pid, "waits for the ticket")
    assert client.post(
        f"/api/tasks/{waiter['id']}/blockers", json={"blocker_id": child["id"]}
    ).is_success
    write_workflow(
        workflows,
        "go",
        "version: 1\nprojects: [mine]\nsteps:\n  - id: ask\n    type: gate\n"
        "    message: Go?\n    answers: [go, no]\n",
    )
    run = dispatched(client, waiter["id"], "go")
    entering = make_task(client, pid, "new")
    swap = {"swap_out_task_id": parent["id"], "swap_destination": "done"}

    def start(**more):
        return client.post(f"/api/tasks/{entering['id']}/start", json={**swap, **more})

    assert start().json()["reason"] == "children_open"
    asked = start(**SPEC)
    assert asked.json()["reason"] == "queued_runs"
    assert [(r["id"], r["effect"]) for r in asked.json()["runs"]] == [(run["id"], "cancel")]
    assert column_of(client, parent["id"]) == "now"
    assert column_of(client, entering["id"]) == "later"

    assert start(**SPEC, runs_answered=[run["id"]]).status_code == 200
    assert [column_of(client, t["id"]) for t in (parent, child)] == ["done", "done"]
    assert client.get(f"/api/runs/{run['id']}").json()["cancelled_by"] == "blocker_dropped"


def test_deleting_a_parent_keeps_its_children_by_default_under_the_deleted_ones_parent(
    client: TestClient, tmp_path: Path
) -> None:
    _, top, middle, leaf = tree(client, tmp_path)

    assert client.delete(f"/api/tasks/{middle['id']}").status_code == 204

    assert read(client, leaf["id"])["parent_id"] == top["id"]
    assert [c["id"] for c in read(client, top["id"])["children"]] == [leaf["id"]]


def test_deleting_a_top_parent_puts_open_children_on_the_board_in_its_column(
    client: TestClient, tmp_path: Path
) -> None:
    pid, top, middle, _ = tree(client, tmp_path)
    moved(client, top["id"], "next")

    assert client.delete(f"/api/tasks/{top['id']}", params={"children": "keep"}).status_code == 204

    assert read(client, middle["id"])["parent_id"] is None
    assert column_of(client, middle["id"]) == "next"


def test_deleting_them_too_deletes_every_level(client: TestClient, tmp_path: Path) -> None:
    pid, top, middle, leaf = tree(client, tmp_path)
    done_child = make_task(client, pid, "old", parent_id=top["id"])
    moved(client, done_child["id"], "done")
    outside = make_task(client, pid, "outside")

    assert (
        client.delete(f"/api/tasks/{top['id']}", params={"children": "delete"}).status_code == 204
    )

    for task in (top, middle, leaf, done_child):
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert client.get(f"/api/tasks/{outside['id']}").status_code == 200


def test_deleting_them_too_dismisses_the_issues_of_linked_ones(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    top, child = open_and_sync(client, github, project, 1, 2)
    set_parent(client, child["id"], top["id"])

    assert (
        client.delete(f"/api/tasks/{top['id']}", params={"children": "delete"}).status_code == 204
    )
    sync_and_take_on(client, project["id"])

    assert board(client, project["id"])["later"] == []  # neither came back


def test_deleting_them_too_is_refused_while_one_has_a_live_session_or_a_run(
    client: TestClient,
    tmp_path: Path,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
) -> None:
    pid, top, middle, leaf = tree(client, tmp_path)
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    started(client, middle["id"])
    run = dispatched(client, leaf["id"], "triage")

    refused = client.delete(f"/api/tasks/{top['id']}", params={"children": "delete"})

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "children_busy"
    assert {b["id"] for b in body["busy"]} == {middle["id"], leaf["id"]}
    for task in (top, middle, leaf):
        assert client.get(f"/api/tasks/{task['id']}").status_code == 200
    # Keeping them is not refused by that.
    (attempt_directory(run) / "cancel").write_text("")
    finished(client, run["id"])
    assert client.delete(f"/api/tasks/{top['id']}").status_code == 204


@pytest.mark.parallel_sessions
def test_deleting_them_too_is_refused_for_unfinished_work_in_a_worktree_at_any_level(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    top = make_task(client, project["id"], "spec")
    middle = make_task(client, project["id"], "ticket")
    set_parent(client, middle["id"], top["id"])
    task, worktree = with_worktree(client, session_host, project, "step")
    set_parent(client, task["id"], middle["id"])
    (worktree / "notes.txt").write_text("not yet committed")

    refused = client.delete(f"/api/tasks/{top['id']}", params={"children": "delete"})

    assert refused.status_code == 409
    body = refused.json()
    assert body["reason"] == "children_busy"
    assert body["busy"] == [
        {
            "id": task["id"],
            "number": task["number"],
            "title": "step",
            "why": ["unfinished work in its Worktree"],
        }
    ]
    assert worktree.exists()
    for found in (top, middle, task):
        assert client.get(f"/api/tasks/{found['id']}").status_code == 200


def test_deleting_them_too_changes_nothing_if_the_task_itself_is_refused(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    pid, top, middle, leaf = tree(client, tmp_path)
    moved(client, top["id"], "now")
    started(client, top["id"])

    refused = client.delete(f"/api/tasks/{top['id']}", params={"children": "delete"})

    assert refused.json()["reason"] == "delete_needs_stop"
    for task in (top, middle, leaf):
        assert client.get(f"/api/tasks/{task['id']}").status_code == 200


def test_a_sync_that_closes_a_parents_issue_finishes_and_loses_none_of_its_children(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    parent, child = open_and_sync(client, github, project, 1, 2)
    set_parent(client, child["id"], parent["id"])
    github.close_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    shown = read(client, parent["id"])
    assert (shown["column"], shown["issue_state"]) == ("later", "closed")
    assert column_of(client, child["id"]) == "later"
    assert read(client, child["id"])["parent_id"] == parent["id"]
    # Finishing the Child Task and then the Parent Task is yours to do.
    moved(client, child["id"], "done")
    assert move(client, parent["id"], "done").status_code == 200


def test_a_sync_that_closes_it_as_not_planned_does_not_remove_a_parent_with_open_children(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    parent, child = open_and_sync(client, github, project, 1, 2)
    set_parent(client, child["id"], parent["id"])
    github.close_issue(REPO, 1, reason="not_planned")

    sync_and_take_on(client, project["id"])

    assert read(client, parent["id"])["issue_state"] == "closed"
    assert read(client, child["id"])["parent_id"] == parent["id"]


@pytest.mark.parametrize("numbers", [(1, 2, 3), (3, 2, 1), (2, 1, 3)])
def test_a_sync_that_closes_a_parent_and_all_it_has_open_below_finishes_them_all(
    client: TestClient, github: FakeGitHub, project: dict, numbers: tuple[int, int, int]
) -> None:
    top, middle, bottom = (t["id"] for t in open_and_sync(client, github, project, *numbers))
    set_parent(client, middle, top)
    set_parent(client, bottom, middle)
    for number in numbers:
        github.close_issue(REPO, number)

    sync_and_take_on(client, project["id"])

    assert [column_of(client, t) for t in (top, middle, bottom)] == ["done"] * 3


def test_a_parent_with_a_child_still_open_after_the_sync_stays(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    parent, closing, staying = open_and_sync(client, github, project, 1, 2, 3)
    set_parent(client, closing["id"], parent["id"])
    set_parent(client, staying["id"], parent["id"])
    github.close_issue(REPO, 1)
    github.close_issue(REPO, 2)

    sync_and_take_on(client, project["id"])

    assert column_of(client, closing["id"]) == "done"
    assert (column_of(client, parent["id"]), read(client, parent["id"])["issue_state"]) == (
        "later",
        "closed",
    )


def test_a_sync_still_moves_a_parent_whose_child_tasks_are_all_done(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    parent, child = open_and_sync(client, github, project, 1, 2)
    set_parent(client, child["id"], parent["id"])
    moved(client, child["id"], "done")
    github.close_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    assert column_of(client, parent["id"]) == "done"


def test_the_choice_of_parent_offers_every_open_task_but_loops_and_refused_ones(
    client: TestClient, tmp_path: Path
) -> None:
    pid, top, middle, leaf = tree(client, tmp_path)
    other = make_task(client, pid, "other")
    done = make_task(client, pid, "done one")
    moved(client, done["id"], "done")

    def offered(task_id: int) -> list[int]:
        found = client.get(f"/api/tasks/{task_id}/parent-choices")
        assert found.status_code == 200
        return [c["id"] for c in found.json()]

    # An open Child Task, with no Card, may be a parent; the Task and those below it may not.
    assert offered(other["id"]) == [top["id"], middle["id"], leaf["id"]]
    assert offered(top["id"]) == [other["id"]]
    assert offered(middle["id"]) == [top["id"], other["id"]]
    # A Task that blocks another cannot be put above or below it.
    client.post(f"/api/tasks/{other['id']}/blockers", json={"blocker_id": leaf["id"]})
    assert offered(other["id"]) == [top["id"], middle["id"]]
    assert offered(middle["id"]) == [top["id"]]


def test_the_path_names_every_ancestor_with_its_title(client: TestClient, tmp_path: Path) -> None:
    _, top, middle, leaf = tree(client, tmp_path)

    shown = read(client, leaf["id"])

    assert [(a["id"], a["title"]) for a in shown["ancestors"]] == [
        (top["id"], "spec"),
        (middle["id"], "ticket"),
    ]
