"""An Issue's labels are copied onto its Task as Labels once (ADR-0036)."""

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import link
from intake_helpers import sync_and_take_on
from sqlmodel import Session
from test_sync import REPO
from test_tasks import board, make_task

from cdeck.board.models import Task


def labels_of(client: TestClient, task_id: int) -> list[tuple[str, str]]:
    task = client.get(f"/api/tasks/{task_id}").json()
    return [(x["name"], x["origin"]) for x in task["labels"]]


def the_task(client: TestClient, project: dict, number: int) -> int:
    sync_and_take_on(client, project["id"])
    return next(
        t["id"] for t in board(client, project["id"])["later"] if t["issue_number"] == number
    )


def test_a_new_linked_task_has_its_issues_labels_as_copied(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "A", labels=("bug", "Help wanted"))

    task_id = the_task(client, project, 1)

    assert labels_of(client, task_id) == [("bug", "copied"), ("Help wanted", "copied")]


def test_later_changes_on_github_reach_no_label_and_a_removed_label_stays_off(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "A", labels=("bug", "docs"))
    task_id = the_task(client, project, 1)
    client.delete(f"/api/tasks/{task_id}/labels", params={"name": "bug"})

    github.edit_issue(REPO, 1, labels=("bug", "docs", "new"))
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, labels=())
    sync_and_take_on(client, project["id"])

    assert labels_of(client, task_id) == [("docs", "copied")]


def test_an_existing_linked_task_is_copied_at_its_first_sync_only(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "A", labels=("bug",))
    task_id = the_task(client, project, 1)
    client.delete(f"/api/tasks/{task_id}/labels", params={"name": "bug"})
    with Session(client.app.state.engine) as session:  # as left by a version before the copy
        task = session.get(Task, task_id)
        task.labels_copied = False
        session.add(task)
        session.commit()

    sync_and_take_on(client, project["id"])
    assert labels_of(client, task_id) == [("bug", "copied")]

    client.delete(f"/api/tasks/{task_id}/labels", params={"name": "bug"})
    sync_and_take_on(client, project["id"])
    assert labels_of(client, task_id) == []


def test_several_triage_labels_leave_the_most_cautious(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(
        REPO, 1, "A", labels=("ready-for-agent", "needs-info", "ready-for-human", "x")
    )
    github.open_issue(REPO, 2, "B", labels=("ready-for-agent", "ready-for-human"))
    github.open_issue(REPO, 3, "C", labels=("ready-for-agent", "needs-triage", "wontfix"))

    first, second, third = (the_task(client, project, n) for n in (1, 2, 3))

    assert labels_of(client, first) == [("needs-info", "copied"), ("x", "copied")]
    assert labels_of(client, second) == [("ready-for-human", "copied")]
    assert labels_of(client, third) == [("wontfix", "copied")]


def test_a_hand_link_copies_the_labels_and_keeps_the_tasks_triage_label(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, "I", labels=("bug", "wontfix"))
    task = make_task(client, project["id"])
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "ready-for-agent"})

    assert link(client, task["id"], 7).status_code == 200

    assert labels_of(client, task["id"]) == [("ready-for-agent", "user"), ("bug", "copied")]


def test_a_hand_link_copies_the_issues_triage_label_to_a_task_without_one(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, "I", labels=("needs-info", "ready-for-agent"))
    task = make_task(client, project["id"])

    link(client, task["id"], 7)

    assert labels_of(client, task["id"]) == [("needs-info", "copied")]


def test_a_task_linked_unlinked_and_linked_to_another_issue_copies_that_issues_labels(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, "I", labels=("bug",))
    github.open_issue(REPO, 8, "J", labels=("docs",))
    task = make_task(client, project["id"])
    link(client, task["id"], 7)
    github.remove_issue(REPO, 7)
    sync_and_take_on(client, project["id"])  # the Issue is gone: the Task is Local again
    assert client.get(f"/api/tasks/{task['id']}").json()["issue_number"] is None

    link(client, task["id"], 8)

    assert labels_of(client, task["id"]) == [("bug", "copied"), ("docs", "copied")]
