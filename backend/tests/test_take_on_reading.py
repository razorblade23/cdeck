"""What Take on reads from GitHub: the one Issue a Task in Intake is linked to, by its number."""

import threading
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import dispatched
from test_intake import read, runs_of, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import GATE, shown, take_on, taken
from test_tasks import board
from track_helpers import pick
from workflow_helpers import write_workflow


@pytest.fixture
def project(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path, workflows: Path
) -> dict:
    """A Project with a GitHub repo, whose Triage Workflow waits at a Gate."""
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=REPO)
    write_workflow(workflows, "look", GATE.format(project=project["name"]))
    assert pick(client, project["id"], triage="look").status_code == 200
    return project


@pytest.fixture
def linked(client: TestClient, github: FakeGitHub, project: dict) -> dict:
    """The Task in Intake of Issue #2, one of three open ones. Nothing is counted as read yet."""
    for number in (1, 2, 3):
        github.open_issue(REPO, number, f"Issue {number}", f"Body {number}.")
    github.comment(REPO, 2, "Me too.", author="hubot")
    sync(client, project["id"])
    [task] = [t for t in board(client, project["id"])["intake"] if t["issue_number"] == 2]
    forget(github)
    return task


def forget(github: FakeGitHub) -> None:
    github.issue_reads.clear()
    github.comment_reads.clear()
    github.snapshot_reads.clear()


def refusal(response, status: int, reason: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason, response.text


@pytest.mark.parametrize("triage", [True, False])
def test_reading_and_pressing_take_on_read_the_one_issue_and_its_comments(
    client: TestClient, github: FakeGitHub, linked: dict, triage: bool
) -> None:
    approved = shown(client, linked["id"])["approved"]

    assert (approved["title"], approved["body"]) == ("Issue 2", "Body 2.")
    assert approved["comments"] == [{"author": "hubot", "text": "Me too."}]
    assert (github.issue_reads, github.comment_reads) == ([(REPO, 2)], [(REPO, 2)])

    taken(client, linked["id"], approved=approved, triage=triage)

    assert github.issue_reads == [(REPO, 2)] * 2
    assert github.comment_reads == [(REPO, 2)] * 2
    assert github.snapshot_reads == []


def closed(github: FakeGitHub) -> None:
    github.close_issue(REPO, 2)


def removed(github: FakeGitHub) -> None:
    github.remove_issue(REPO, 2)


def unreadable(github: FakeGitHub) -> None:
    github.failure = "GitHub did not answer within 30 s."


@pytest.mark.parametrize(
    ("happens", "status", "reason"),
    [
        (closed, 409, "issue_not_open"),
        (removed, 409, "issue_not_open"),
        (unreadable, 502, "github_unreadable"),
    ],
)
def test_an_issue_that_is_not_open_or_cannot_be_read_is_refused(
    client: TestClient, github: FakeGitHub, linked: dict, happens, status: int, reason: str
) -> None:
    approved = shown(client, linked["id"])["approved"]
    happens(github)

    refusal(client.get(f"/api/tasks/{linked['id']}/take-on"), status, reason)
    refusal(take_on(client, linked["id"], approved), status, reason)

    assert read(client, linked["id"])["column"] == "intake"
    assert runs_of(client, linked["id"]) == []
    assert github.snapshot_reads == []


@pytest.mark.parametrize(
    "change",
    [
        lambda github: github.edit_issue(REPO, 2, title="Another"),
        lambda github: github.edit_issue(REPO, 2, body="Do that."),
        lambda github: github.comment(REPO, 2, "Also that."),
    ],
    ids=["title", "body", "comment"],
)
def test_changed_text_of_an_issue_is_refused(
    client: TestClient, github: FakeGitHub, linked: dict, change
) -> None:
    approved = shown(client, linked["id"])["approved"]
    change(github)

    refusal(take_on(client, linked["id"], approved), 409, "issue_changed")

    assert read(client, linked["id"])["column"] == "intake"
    assert github.snapshot_reads == []


def test_run_and_start_read_github_as_before(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    taken(client, linked["id"], triage=False)
    forget(github)

    sheet = client.get(f"/api/tasks/{linked['id']}/workflows/look/sheet")
    assert sheet.status_code == 200, sheet.text
    dispatched(client, linked["id"], "look", sheet.json()["approved"])

    assert github.snapshot_reads == [(REPO, (2,))] * 2
    assert github.issue_reads == []

    forget(github)
    [run] = runs_of(client, linked["id"])
    assert client.post(f"/api/runs/{run['id']}/cancel", json={}).status_code == 200
    started = client.post(f"/api/tasks/{linked['id']}/start", json={})
    assert started.status_code == 200, started.text

    assert github.comment_reads == [(REPO, 2)]
    assert (github.snapshot_reads, github.issue_reads) == ([], [])


@pytest.mark.parametrize("repo", [REPO, None], ids=["with a repo", "without one"])
def test_a_local_task_asks_github_nothing(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path, repo: str | None
) -> None:
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=repo)
    task = waiting(client, project)
    forget(github)

    taken(client, task["id"])

    assert (github.issue_reads, github.comment_reads, github.snapshot_reads) == ([], [], [])


def test_a_read_of_one_issue_can_be_held_up_and_released(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    hold = github.hold_issue_reads()
    answers: list = []
    request = threading.Thread(
        target=lambda: answers.append(client.get(f"/api/tasks/{linked['id']}/take-on"))
    )
    request.start()
    try:
        assert hold.reached.wait(10)
        request.join(0.5)
        assert request.is_alive() and answers == []
        github.edit_issue(REPO, 2, body="Edited while held.")
    finally:
        hold.release()
        request.join(10)

    [answer] = answers
    assert answer.json()["approved"]["body"] == "Edited while held."
