"""A Linked Task follows its Issue; its Column and order stay the user's."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import move
from intake_helpers import sync_and_take_on
from sqlmodel import Session, delete, select
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task, titles

from cdeck.board.labels import TaskLabel
from cdeck.board.models import Task


def test_sync_updates_a_linked_tasks_title_and_body_from_its_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "Fix login", body="It breaks.")
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, title="Fix logout", body="It still breaks.")

    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["later"]
    assert task["title"] == "Fix logout"
    assert task["body"] == "It still breaks."


def test_emptying_the_issue_body_leaves_the_task_without_a_body(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, body="soon gone")
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, body="")

    sync_and_take_on(client, project["id"])

    assert board(client, project["id"])["later"][0]["body"] is None


def test_an_issues_labels_are_copied_once_and_later_changes_on_github_are_ignored(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, labels=("bug", "ui"))
    sync_and_take_on(client, project["id"])
    [added] = board(client, project["id"])["later"]
    assert [(x["name"], x["origin"]) for x in added["labels"]] == [
        ("bug", "copied"),
        ("ui", "copied"),
    ]
    assert "issue_labels" not in added

    github.edit_issue(REPO, 1, labels=("ui", "urgent"))
    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["later"]
    assert [x["name"] for x in task["labels"]] == ["bug", "ui"]


def test_a_task_not_yet_copied_gets_the_issues_labels_at_its_next_sync(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, labels=("bug",))
    sync_and_take_on(client, project["id"])
    with Session(client.app.state.engine) as db:  # as a Task linked before the copy existed
        task = db.exec(select(Task)).one()
        task.labels_copied = False
        db.exec(delete(TaskLabel))
        db.add(task)
        db.commit()
    github.edit_issue(REPO, 1, labels=("bug", "ui"))

    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["later"]
    assert [x["name"] for x in task["labels"]] == ["bug", "ui"]


def test_a_linked_tasks_labels_show_in_the_shared_now_strip(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    other = make_project(client, tmp_path, "other")
    github.open_issue(REPO, 1, labels=("bug",))
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    move(client, task["id"], "now", 0)

    [card] = board(client, other["id"])["now"]

    assert [x["name"] for x in card["labels"]] == ["bug"]


def test_a_local_task_has_no_labels(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "mine")

    assert task["labels"] == []
    assert board(client, project["id"])["later"][0]["labels"] == []


def test_local_moves_and_order_survive_a_sync_that_changes_the_issues(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    for number in range(1, 7):
        github.open_issue(REPO, number, f"issue {number}")
    sync_and_take_on(client, project["id"])
    ids = {t["issue_number"]: t["id"] for t in board(client, project["id"])["later"]}
    move(client, ids[1], "now", 0)
    move(client, ids[2], "next", 0)
    move(client, ids[3], "next", 0)
    move(client, ids[4], "done", 0)  # the user's judgement, though the Issue is open
    move(client, ids[6], "later", 0)
    finished_at = board(client, project["id"])["done"][0]["finished_at"]
    for number in range(1, 7):
        github.edit_issue(REPO, number, title=f"new {number}", body="new", labels=("new",))

    sync_and_take_on(client, project["id"])

    state = board(client, project["id"])
    assert titles(state["now"]) == ["new 1"]
    assert titles(state["next"]) == ["new 3", "new 2"]
    assert titles(state["later"]) == ["new 6", "new 5"]
    assert titles(state["done"]) == ["new 4"]
    assert state["done"][0]["finished_at"] == finished_at
    assert [t["position"] for t in state["next"]] == [0, 1]
    assert [t["position"] for t in state["later"]] == [0, 1]


def test_a_linked_task_obeys_the_wip_limit_and_swaps_like_a_local_task(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    for number in (1, 2, 3):
        github.open_issue(REPO, number, f"issue {number}")
    sync_and_take_on(client, project["id"])
    first, second, third = board(client, project["id"])["later"]
    move(client, first["id"], "now", 0)
    move(client, second["id"], "now", 1)

    refused = move(client, third["id"], "now", 0)

    assert refused.status_code == 409
    assert refused.json()["reason"] == "wip_limit_reached"

    swapped = client.post(
        f"/api/tasks/{third['id']}/move",
        json={"column": "now", "position": 0, "swap_out_task_id": first["id"]},
    )

    assert swapped.status_code == 200, swapped.text
    sync_and_take_on(client, project["id"])
    state = board(client, project["id"])
    assert titles(state["now"]) == ["issue 3", "issue 2"]
    assert titles(state["next"]) == ["issue 1"]


def test_sync_never_touches_a_local_task(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    for column in ("now", "next", "later", "done"):
        make_task(client, project["id"], "issue 1", body="mine", column=column)
    github.open_issue(REPO, 1, "issue 1", body="theirs", labels=("bug",))
    before = board(client, project["id"])
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, title="renamed")

    sync_and_take_on(client, project["id"])

    after = board(client, project["id"])
    assert [after[c] for c in ("now", "next", "done")] == [
        before[c] for c in ("now", "next", "done")
    ]
    assert after["later"][0] == before["later"][0]
    assert titles(after["later"]) == ["issue 1", "renamed"]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "mine now"},
        {"body": "mine now"},
        {"body": None},
        {"title": "mine now", "body": "mine now"},
    ],
)
def test_the_title_and_body_of_a_linked_task_are_read_only(
    client: TestClient, github: FakeGitHub, tmp_path: Path, changes: dict
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "theirs", body="their body")
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]

    response = client.patch(f"/api/tasks/{task['id']}", json=changes)

    assert response.status_code == 409
    assert response.json()["reason"] == "task_linked"
    assert client.get(f"/api/tasks/{task['id']}").json() == task
