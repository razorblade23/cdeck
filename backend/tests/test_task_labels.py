"""cdeck's own Labels on a Task: who set each, Triage labels excluding each other, and the `human`
Track setting `ready-for-human` (ADR-0036).
"""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from test_projects import make_project
from test_sync import REPO
from test_tasks import board, make_task
from test_triggers import runs_of, synced_project, task_of, triggered

AGENT = {"X-Cdeck-Author": "agent"}


def add(client: TestClient, task_id: int, name: str, **kwargs):
    return client.post(f"/api/tasks/{task_id}/labels", json={"name": name}, **kwargs)


def names(task: dict) -> list[str]:
    return [x["name"] for x in task["labels"]]


def a_task(client: TestClient, tmp_path: Path, **extra) -> dict:
    return make_task(client, make_project(client, tmp_path)["id"], **extra)


def test_a_new_task_has_no_labels(client: TestClient, tmp_path: Path) -> None:
    assert a_task(client, tmp_path)["labels"] == []


def test_a_label_is_added_with_who_set_it_and_when(client: TestClient, tmp_path: Path) -> None:
    task = a_task(client, tmp_path)

    mine = add(client, task["id"], "frontend")
    theirs = add(client, task["id"], "needs-design", headers=AGENT)

    assert mine.status_code == 200
    assert [(x["name"], x["origin"]) for x in theirs.json()["labels"]] == [
        ("frontend", "user"),
        ("needs-design", "agent"),
    ]
    assert theirs.json()["labels"][0]["created_at"]
    assert names(client.get(f"/api/tasks/{task['id']}").json()) == ["frontend", "needs-design"]


def test_a_label_already_there_is_left_alone_whatever_its_case_and_author(
    client: TestClient, tmp_path: Path
) -> None:
    task = a_task(client, tmp_path)
    first = add(client, task["id"], "Bug").json()["labels"][0]

    again = add(client, task["id"], "bug", headers=AGENT).json()["labels"]

    assert again == [first]
    assert again[0]["name"] == "Bug" and again[0]["origin"] == "user"


def test_removing_a_label_ignores_case_and_a_missing_label_is_fine(
    client: TestClient, tmp_path: Path
) -> None:
    task = a_task(client, tmp_path)
    add(client, task["id"], "Bug")
    add(client, task["id"], "other")

    removed = client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "bUG"})
    missing = client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "nope"})

    assert names(removed.json()) == ["other"]
    assert names(missing.json()) == ["other"]


def test_an_empty_label_is_refused(client: TestClient, tmp_path: Path) -> None:
    task = a_task(client, tmp_path)

    assert add(client, task["id"], "  ").status_code == 422


def test_labels_of_an_unknown_task_are_404(client: TestClient) -> None:
    assert add(client, 999, "x").status_code == 404
    assert client.delete("/api/tasks/999/labels", params={"name": "x"}).status_code == 404


def test_a_triage_label_replaces_another_and_other_labels_stay(
    client: TestClient, tmp_path: Path
) -> None:
    task = a_task(client, tmp_path)
    add(client, task["id"], "needs-triage")
    add(client, task["id"], "frontend")

    result = add(client, task["id"], "Ready-For-Agent").json()

    assert sorted(names(result)) == ["Ready-For-Agent", "frontend"]


def test_the_last_triage_label_can_be_removed(client: TestClient, tmp_path: Path) -> None:
    task = a_task(client, tmp_path)
    add(client, task["id"], "wontfix")

    result = client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "wontfix"})

    assert result.json()["labels"] == []


def test_an_assessment_that_the_rules_send_to_human_sets_ready_for_human_as_yours(
    client: TestClient, tmp_path: Path
) -> None:
    task = a_task(client, tmp_path)
    add(client, task["id"], "needs-triage")

    body = {"kind": "human", "effort": "small"}
    result = client.put(f"/api/tasks/{task['id']}/assessment", json=body).json()

    assert [(x["name"], x["origin"]) for x in result["labels"]] == [("ready-for-human", "user")]


def test_setting_ready_for_human_leaves_the_assessment(client: TestClient, tmp_path: Path) -> None:
    task = a_task(client, tmp_path)
    body = {"kind": "technical", "effort": "small"}
    client.put(f"/api/tasks/{task['id']}/assessment", json=body)

    result = add(client, task["id"], "ready-for-human").json()

    assert (result["kind"], result["effort"]) == ("technical", "small")


def test_the_board_shows_labels_in_every_column(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    later = make_task(client, pid, "a")
    now = make_task(client, pid, "b", column="now")
    add(client, later["id"], "one")
    add(client, now["id"], "two")

    shown = board(client, pid)

    assert names(shown["later"][0]) == ["one"]
    assert names(shown["now"][0]) == ["two"]


def test_deleting_a_task_takes_its_labels_with_it(client: TestClient, tmp_path: Path) -> None:
    task = a_task(client, tmp_path)
    add(client, task["id"], "x")

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404


def test_adding_a_label_a_live_trigger_names_begins_its_run_and_writes_nothing_to_github(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage", label="needs-triage")
    task = task_of(client, project, 1)
    writes_before = list(github.writes)

    assert add(client, task["id"], "needs-triage").status_code == 200
    sync_and_take_on(client, project["id"])

    assert names(task_of(client, project, 1)) == ["needs-triage"]
    assert len(runs_of(client, project)) == 1
    assert github.writes == writes_before == []
    assert github.labels_of(REPO, 1) == ()
