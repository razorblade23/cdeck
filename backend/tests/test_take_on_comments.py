"""The Comments of a Task in Intake, as the reading before a Take on carries them: from the same
reading of GitHub as the text the press is held to.
"""

from pathlib import Path

from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_intake import set_parent, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import shown
from test_take_on_reading import forget, linked, project  # noqa: F401  (fixtures)


def timeline(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/comments")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_reading_carries_what_the_timeline_shows_of_each_comment(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    github.comment(REPO, 2, "Spam.", hidden=True)
    github.comment(REPO, 2, "And this.", author=None)

    sheet = shown(client, linked["id"])

    assert (github.issue_reads, github.comment_reads) == ([(REPO, 2)], [(REPO, 2)])
    assert github.snapshot_reads == []
    comments = sheet["comments"]
    assert [(c["author"], c["text"]) for c in comments["comments"]] == [
        ("hubot", "Me too."),
        (None, "And this."),
    ]
    assert comments["hidden_count"] == 1
    assert sheet["approved"]["comments"] == [
        {"author": c["author"], "text": c["text"]} for c in comments["comments"]
    ]
    # The same, times and all, as the Comments read by themselves.
    assert comments == timeline(client, linked["id"])


def test_reading_again_changes_the_text_and_the_comments_together(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    github.comment(REPO, 2, "Also that.")

    response = client.get(f"/api/tasks/{linked['id']}/take-on?check=true")
    assert response.status_code == 200, response.text
    again = response.json()

    assert again["approved"]["comments"][-1]["text"] == "Also that."
    assert again["comments"]["comments"][-1]["text"] == "Also that."
    assert github.comment_reads == [(REPO, 2)] * 2


def test_the_comments_of_a_closed_issue_are_still_read_by_themselves(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    github.close_issue(REPO, 2)

    assert client.get(f"/api/tasks/{linked['id']}/take-on").status_code == 409
    assert github.comment_reads == []
    assert [c["text"] for c in timeline(client, linked["id"])["comments"]] == ["Me too."]


def test_a_child_task_held_by_its_parent_task_has_no_reading_but_its_comments(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    parent = waiting(client, project)
    assert set_parent(client, linked["id"], parent["id"]).status_code == 200
    forget(github)

    response = client.get(f"/api/tasks/{linked['id']}/take-on")

    assert response.json()["reason"] == "task_in_intake", response.text
    assert (github.issue_reads, github.comment_reads) == ([], [])
    assert [c["text"] for c in timeline(client, linked["id"])["comments"]] == ["Me too."]


def test_a_local_task_has_no_comments_and_asks_github_nothing(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path, workflows: Path
) -> None:
    repository = tmp_path / "ledger"
    git.make_repository(repository)
    ledger = make_project(client, repository, "ledger", github_repo=REPO)
    sync(client, ledger["id"])
    task = waiting(client, ledger)
    forget(github)

    assert shown(client, task["id"])["comments"] is None
    assert (github.issue_reads, github.comment_reads, github.snapshot_reads) == ([], [], [])
