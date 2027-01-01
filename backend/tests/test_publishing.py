"""Publish as Issue: a preview, then an Issue made from a Local Task's title and body (ADR-0036).

Everything runs against the fake GitHub: nothing here reaches a real one.
"""

import threading
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import dispatched, finished, get_run, retry_run
from test_agent_step_runs import succeeds
from test_local_task_workflows import FAILS_ON_TEXT
from test_notes import notes_of
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task
from workflow_helpers import write_workflow

from cdeck.board import publishing
from cdeck.github import GitHubError

AGENT = {"X-Cdeck-Author": "agent"}
NEW = 2  # the number of the first Issue made, after the one `repo_exists` leaves behind


@pytest.fixture(autouse=True)
def repo_exists(github: FakeGitHub) -> None:
    """The fake knows a repo only by an Issue in it: one that is closed, and so not on the board."""
    github.open_issue(REPO, 1, "seed")
    github.close_issue(REPO, 1)


def preview(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/publish")
    assert response.status_code == 200, response.text
    return response.json()


def publish(client: TestClient, task_id: int, digest: str, **kwargs):
    return client.post(f"/api/tasks/{task_id}/publish", json={"digest": digest}, **kwargs)


def published(client: TestClient, task_id: int) -> dict:
    response = publish(client, task_id, preview(client, task_id)["digest"])
    assert response.status_code == 200, response.text
    return response.json()


def creations(github: FakeGitHub) -> list[tuple]:
    return [w for w in github.writes if w[0] == "create_issue"]


def test_the_preview_shows_the_repo_and_the_exact_title_and_body_and_writes_nothing(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the login", body="It breaks.")

    shown = preview(client, task["id"])

    assert (shown["repo"], shown["title"]) == (REPO, "Fix the login")
    assert shown["body"].startswith("It breaks.\n\n<!-- cdeck publish ")
    assert (shown["mentions"], shown["task_references"], shown["existing_issue_number"]) == (
        [],
        [],
        None,
    )
    assert github.writes == []


def test_the_preview_points_out_task_references_and_mentions(
    client: TestClient, project: dict
) -> None:
    task = make_task(
        client,
        project["id"],
        "See T-3",
        body="Ask @alice and @octo/reviewers, then do T-42 and T-3. mail a@b.com",
    )

    shown = preview(client, task["id"])

    assert shown["mentions"] == ["@alice", "@octo/reviewers"]
    assert shown["task_references"] == ["T-3", "T-42"]
    assert "T-42" in shown["body"]  # pointed out, not changed


def test_publishing_sends_only_the_previewed_title_and_body(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the login", body="It breaks. @alice")
    shown = preview(client, task["id"])

    result = published(client, task["id"])

    assert creations(github) == [("create_issue", REPO, NEW, "Fix the login", shown["body"])]
    assert len(github.writes) == 1
    assert (result["id"], result["issue_number"]) == (task["id"], NEW)
    assert result["issue_url"] == f"https://github.com/{REPO}/issues/{NEW}"


def test_a_published_task_keeps_what_cdeck_owns(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    pid = project["id"]
    blocker = make_task(client, pid, "blocker")
    task = make_task(client, pid, "mine", body="text", column="next")
    child = make_task(client, pid, "child", parent_id=task["id"])
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "wayfinder:map"})
    client.post(f"/api/tasks/{task['id']}/notes", json={"text": "a thought"})
    client.post(f"/api/tasks/{task['id']}/blockers", json={"blocker_id": blocker["id"]})
    before = client.get(f"/api/tasks/{task['id']}").json()

    after = published(client, task["id"])

    for field in ("column", "position", "labels", "blocked_by", "created_at"):
        assert after[field] == before[field], field
    assert [n["text"] for n in notes_of(client, task["id"])] == ["a thought"]
    assert client.get(f"/api/tasks/{child['id']}").json()["parent_id"] == task["id"]
    assert [t["id"] for t in board(client, pid)["next"]] == [task["id"]]


def test_the_issues_labels_are_not_copied_over_the_tasks_labels(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine", body="text")
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "mine"})
    number = published(client, task["id"])["issue_number"]
    github.open_issue(
        REPO, number, "mine", github.body_of(REPO, number), labels=("bug", "ready-for-agent")
    )

    sync_and_take_on(client, project["id"])

    labels = client.get(f"/api/tasks/{task['id']}").json()["labels"]
    assert [(x["name"], x["origin"]) for x in labels] == [("mine", "user")]


def test_publishing_after_the_text_changed_is_refused_and_creates_nothing(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine", body="one")
    digest = preview(client, task["id"])["digest"]
    client.patch(f"/api/tasks/{task['id']}", json={"body": "two"})

    response = publish(client, task["id"], digest)

    assert (response.status_code, response.json()["reason"]) == (409, "preview_outdated")
    assert github.writes == []
    assert client.get(f"/api/tasks/{task['id']}").json()["issue_number"] is None
    assert preview(client, task["id"])["digest"] != digest


def test_an_issue_made_but_not_linked_is_linked_by_the_next_try_not_made_again(
    client: TestClient, github: FakeGitHub, project: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = make_task(client, project["id"], "mine", body="text")
    digest = preview(client, task["id"])["digest"]
    real = publishing.link_issue

    def stop(*args, **kwargs):
        raise RuntimeError("cdeck stopped")

    monkeypatch.setattr(publishing, "link_issue", stop)
    with pytest.raises(RuntimeError):
        publish(client, task["id"], digest)
    monkeypatch.setattr(publishing, "link_issue", real)
    assert len(creations(github)) == 1
    assert client.get(f"/api/tasks/{task['id']}").json()["issue_number"] is None

    sync_and_take_on(client, project["id"])  # the Issue is there, but is not made a second Task of
    assert [t["title"] for t in board(client, project["id"])["later"]] == ["mine"]

    again = preview(client, task["id"])
    assert again["existing_issue_number"] == NEW
    assert again["replaces_text"] is False  # the same text: nothing changes, nothing is kept
    result = publish(client, task["id"], again["digest"])

    assert result.status_code == 200, result.text
    assert result.json()["issue_number"] == NEW
    assert len(creations(github)) == 1
    assert client.get(f"/api/tasks/{task['id']}/notes").json() == []
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [NEW]


def test_text_written_after_a_half_finished_publish_is_kept_as_a_note_when_the_issue_replaces_it(
    client: TestClient, github: FakeGitHub, project: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = make_task(client, project["id"], "mine", body="first draft")
    digest = preview(client, task["id"])["digest"]

    def stop(*args, **kwargs):
        raise RuntimeError("cdeck stopped")

    real = publishing.link_issue
    monkeypatch.setattr(publishing, "link_issue", stop)
    with pytest.raises(RuntimeError):
        publish(client, task["id"], digest)
    monkeypatch.setattr(publishing, "link_issue", real)
    client.patch(f"/api/tasks/{task['id']}", json={"title": "rewritten", "body": "the real spec"})

    again = preview(client, task["id"])

    assert again["replaces_text"] is True
    assert (again["title"], again["body"].startswith("first draft")) == ("mine", True)
    assert publish(client, task["id"], again["digest"]).status_code == 200
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["category"], note["superseded"]) == (None, None)
    assert note["author"] == "cdeck"
    assert "rewritten" in note["text"] and "the real spec" in note["text"]
    assert client.get(f"/api/tasks/{task['id']}").json()["title"] == "mine"


def test_a_sync_at_the_same_moment_never_makes_a_second_task_of_the_issue(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine", body="text")
    digest = preview(client, task["id"])["digest"]
    syncs: list[threading.Thread] = []
    real = github.create_issue

    def create_while_syncing(repo: str, title: str, body: str) -> int:
        number = real(repo, title, body)
        thread = threading.Thread(target=sync, args=(client, project["id"]))
        thread.start()  # reads the Issue, which is made but not Linked yet
        thread.join(0.3)
        syncs.append(thread)
        return number

    github.create_issue = create_while_syncing  # type: ignore[method-assign]

    assert publish(client, task["id"], digest).status_code == 200
    for thread in syncs:
        thread.join(10)

    state = board(client, project["id"])
    tasks = [t for name in ("now", "next", "later", "done") for t in state[name]]
    assert [(t["id"], t["issue_number"]) for t in tasks] == [(task["id"], NEW)]


def test_a_failure_of_github_creates_nothing_and_leaves_the_task_local(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")
    digest = preview(client, task["id"])["digest"]
    github.creation_failure_after = 0

    response = publish(client, task["id"], digest)

    assert response.status_code == 502
    assert client.get(f"/api/tasks/{task['id']}").json()["issue_number"] is None
    assert issubclass(GitHubError, Exception)


def test_an_agent_cannot_publish(client: TestClient, github: FakeGitHub, project: dict) -> None:
    task = make_task(client, project["id"], "mine")
    digest = preview(client, task["id"])["digest"]

    response = publish(client, task["id"], digest, headers=AGENT)

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert github.writes == []


def test_a_linked_task_cannot_be_published(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 5, "Existing")
    sync_and_take_on(client, project["id"])
    [linked] = board(client, project["id"])["later"]

    for response in (
        client.get(f"/api/tasks/{linked['id']}/publish"),
        publish(client, linked["id"], "x"),
    ):
        assert (response.status_code, response.json()["reason"]) == (409, "task_already_linked")
    assert github.writes == []


def test_a_task_of_a_project_without_a_repo_cannot_be_published(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    bare = make_project(client, tmp_path, "bare")
    task = make_task(client, bare["id"], "mine")

    for response in (
        client.get(f"/api/tasks/{task['id']}/publish"),
        publish(client, task["id"], "x"),
    ):
        assert (response.status_code, response.json()["reason"]) == (409, "project_without_repo")
    assert github.writes == []


def test_a_failed_run_of_a_task_that_was_local_is_retried_after_the_task_is_published(
    client: TestClient, github: FakeGitHub, project: dict, workflows: Path, claude: Path
) -> None:
    write_workflow(workflows, "triage", FAILS_ON_TEXT, projects=project["name"])
    task = make_task(client, project["id"], "mine", body="text")
    succeeds(claude)
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert run["state"] == "failed" and run["issue_number"] is None
    linked = published(client, task["id"])

    shown = client.get(f"/api/runs/{run['id']}/text")
    assert shown.status_code == 200, shown.text
    retried = retry_run(client, run["id"])

    assert retried.status_code == 200, retried.text
    held = get_run(client, run["id"])
    assert held["issue_number"] == linked["issue_number"] == NEW
