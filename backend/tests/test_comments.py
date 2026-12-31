"""The Comments of a Linked Task's Issue, read over HTTP."""

from datetime import UTC, datetime

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from httpx2 import Response
from intake_helpers import sync_and_take_on
from test_archiving import archive
from test_sync import REPO
from test_tasks import board, make_task


def get_comments(client: TestClient, task_id: int) -> Response:
    return client.get(f"/api/tasks/{task_id}/comments")


def read(client: TestClient, task_id: int) -> dict:
    response = get_comments(client, task_id)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_linked_tasks_comments_come_oldest_first_with_author_date_and_text(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    later = datetime(2026, 3, 2, 12, 30, tzinfo=UTC)
    earlier = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)
    github.comment(REPO, 7, "Second\n\n  **raw**", author="hubot", created_at=later)
    github.comment(REPO, 7, "First", author="octocat", created_at=earlier)

    result = read(client, task["id"])

    assert result == {
        "comments": [
            {"author": "octocat", "created_at": "2026-03-01T08:00:00Z", "text": "First"},
            {
                "author": "hubot",
                "created_at": "2026-03-02T12:30:00Z",
                "text": "Second\n\n  **raw**",
            },
        ],
        "hidden_count": 0,
    }


def test_hidden_comments_are_left_out_and_counted(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.comment(REPO, 7, "spam", hidden=True)
    github.comment(REPO, 7, "useful")
    github.comment(REPO, 7, "outdated", hidden=True)

    result = read(client, task["id"])

    assert [c["text"] for c in result["comments"]] == ["useful"]
    assert result["hidden_count"] == 2


def test_an_issue_without_comments_has_none(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)

    assert read(client, task["id"]) == {"comments": [], "hidden_count": 0}


def test_the_author_of_a_comment_from_a_deleted_account_is_null(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.comment(REPO, 7, author=None)

    assert read(client, task["id"])["comments"][0]["author"] is None


def test_comments_are_read_live_and_are_no_part_of_the_task(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, body="The body.")
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    github.comment(REPO, 7, "one")
    assert len(read(client, task["id"])["comments"]) == 1

    github.comment(REPO, 7, "two")

    assert len(read(client, task["id"])["comments"]) == 2
    assert client.get(f"/api/tasks/{task['id']}").json() == task
    assert task["body"] == "The body."


def test_a_done_task_whose_issue_is_closed_shows_its_comments(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.comment(REPO, 7, "Fixed now.")
    github.close_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    assert [t["id"] for t in board(client, project["id"])["done"]] == [task["id"]]

    assert [c["text"] for c in read(client, task["id"])["comments"]] == ["Fixed now."]


def test_neither_sync_nor_reading_the_board_or_a_task_reads_comments(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    moved(client, task["id"], "done")
    sync_and_take_on(client, project["id"])
    board(client, project["id"])
    client.get(f"/api/tasks/{task['id']}")

    assert github.comment_reads == []

    read(client, task["id"])

    assert github.comment_reads == [(REPO, 7)]


def test_a_github_failure_is_reported_and_the_task_still_reads(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.failure = "GitHub did not answer within 30 s."

    response = get_comments(client, task["id"])

    assert response.status_code == 502
    assert response.json() == {
        "reason": "github_unreadable",
        "message": "GitHub did not answer within 30 s.",
    }
    assert client.get(f"/api/tasks/{task['id']}").json() == task
    assert [t["id"] for t in board(client, project["id"])["later"]] == [task["id"]]


def test_an_issue_github_no_longer_has_is_a_failure_not_an_empty_list(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.remove_issue(REPO, 7)

    response = get_comments(client, task["id"])

    assert response.status_code == 502
    assert response.json()["reason"] == "github_unreadable"


def test_a_local_task_has_no_comments_to_read(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")

    response = get_comments(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "task_not_linked")
    assert github.comment_reads == []


def test_a_missing_task_is_not_found(client: TestClient) -> None:
    response = get_comments(client, 99)

    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")


def test_an_archived_projects_tasks_comments_are_not_read(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    archive(client, project["id"])

    response = get_comments(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")
    assert github.comment_reads == []


def test_no_write_lock_is_held_while_github_is_read(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    created: list[dict] = []
    github.during_fetch = lambda: created.append(make_task(client, project["id"], "meanwhile"))

    read(client, task["id"])

    assert len(created) == 1
