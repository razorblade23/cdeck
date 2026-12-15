"""Handoff notes written by hand: set, edited and cleared over HTTP."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from httpx2 import Response
from task_ids import forget_the_task_sequence
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task


def set_note(client: TestClient, task_id: int, text: str) -> Response:
    return client.put(f"/api/tasks/{task_id}/handoff-note", json={"text": text})


def noted(client: TestClient, task_id: int, text: str) -> dict:
    """Set a Task's Handoff note, which must succeed."""
    response = set_note(client, task_id, text)
    assert response.status_code == 200, response.text
    return response.json()


def read_note(client: TestClient, task_id: int) -> dict | None:
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()["handoff_note"]


def test_a_task_starts_without_a_handoff_note(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]

    task = make_task(client, pid)

    [on_board] = board(client, pid)["later"]
    assert task["handoff_note"] is None
    assert on_board["handoff_note"] is None
    assert read_note(client, task["id"]) is None


def test_a_note_written_on_a_task_with_none_is_the_users_and_dated_with_the_edit(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    before = datetime.now(UTC)

    note = noted(client, task["id"], "Parser done.\nNext: wire it up.")["handoff_note"]

    assert before <= datetime.fromisoformat(note["at"]) <= datetime.now(UTC)
    assert note == {
        "text": "Parser done.\nNext: wire it up.",
        "is_excerpt": False,
        "by_user": True,
        "at": note["at"],
    }
    assert read_note(client, task["id"]) == note


def test_an_edit_replaces_the_note_and_its_age_counts_from_the_edit(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    first = noted(client, task["id"], "first")["handoff_note"]

    second = noted(client, task["id"], "second")["handoff_note"]

    assert second["text"] == "second"
    assert datetime.fromisoformat(second["at"]) > datetime.fromisoformat(first["at"])
    assert read_note(client, task["id"]) == second


def test_space_around_the_text_is_dropped(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    response = noted(client, task["id"], "  \nwhere I am\nwhat next \n ")

    assert response["handoff_note"]["text"] == "where I am\nwhat next"


@pytest.mark.parametrize("blank", ["", "   ", " \n\t "])
def test_empty_or_blank_text_clears_the_note(
    client: TestClient, tmp_path: Path, blank: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    noted(client, task["id"], "outdated")

    cleared = noted(client, task["id"], blank)

    [on_board] = board(client, pid)["later"]
    assert cleared["handoff_note"] is None
    assert on_board["handoff_note"] is None
    assert read_note(client, task["id"]) is None


def test_a_note_can_be_cleared_where_there_is_none_and_written_after_a_clearing(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    assert noted(client, task["id"], "")["handoff_note"] is None

    assert noted(client, task["id"], "again")["handoff_note"]["text"] == "again"


@pytest.mark.parametrize("text", ["x" * 500, "  " + "é" * 500 + "\n"])
def test_a_note_of_500_characters_is_accepted(
    client: TestClient, tmp_path: Path, text: str
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    note = noted(client, task["id"], text)["handoff_note"]

    assert note["text"] == text.strip()


def test_a_note_of_more_than_500_characters_is_refused_and_changes_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    kept = noted(client, task["id"], "kept")["handoff_note"]

    response = set_note(client, task["id"], "x" * 501)

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "handoff_note_too_long"
    assert read_note(client, task["id"]) == kept


def test_a_request_without_text_leaves_the_note(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    kept = noted(client, task["id"], "kept")["handoff_note"]

    for body in ({}, {"text": None}):
        response = client.put(f"/api/tasks/{task['id']}/handoff-note", json=body)

        assert response.status_code == 422, response.text
    assert read_note(client, task["id"]) == kept


def test_a_note_for_a_task_that_does_not_exist_is_refused(client: TestClient) -> None:
    response = set_note(client, 99, "lost")

    assert response.status_code == 404
    assert response.json()["reason"] == "task_not_found"


def test_a_linked_task_takes_a_note_too(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)

    note = noted(client, task["id"], "waiting on review")["handoff_note"]

    assert read_note(client, task["id"]) == note


def test_a_note_is_deleted_with_its_task(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    noted(client, task["id"], "gone with it")

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    forget_the_task_sequence(client)
    again = make_task(client, pid)
    assert again["id"] == task["id"]  # given the same id, it still has no note
    assert again["handoff_note"] is None


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
def test_sync_leaves_the_note_of_a_linked_task_it_changes(
    client: TestClient, github: FakeGitHub, project: dict, column: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], column)
    note = noted(client, task["id"], "waiting on review")["handoff_note"]

    def synced() -> dict:
        sync(client, project["id"])
        return client.get(f"/api/tasks/{task['id']}").json()

    github.edit_issue(REPO, 1, title="new title", body="new body")
    edited = synced()
    assert (edited["title"], edited["body"]) == ("new title", "new body")
    assert edited["handoff_note"] == note

    github.close_issue(REPO, 1, "completed")
    closed = synced()
    assert closed["column"] == "done"
    assert closed["handoff_note"] == note

    github.reopen_issue(REPO, 1)
    reopened = synced()
    assert reopened["column"] != "done"
    assert reopened["handoff_note"] == note

    github.remove_issue(REPO, 1)
    unlinked = synced()
    assert unlinked["issue_number"] is None
    assert unlinked["handoff_note"] == note


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
def test_the_board_shows_the_note_in_every_column(
    client: TestClient, tmp_path: Path, column: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, column=column)
    note = noted(client, task["id"], "half way")["handoff_note"]

    [on_board] = board(client, pid)[column]

    assert on_board["handoff_note"] == note


def test_a_wip_refusal_shows_the_notes_of_the_now_tasks(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    first = make_task(client, pid, "first", column="now")
    make_task(client, pid, "second", column="now")
    note = noted(client, first["id"], "half way")["handoff_note"]

    refusal = client.post(f"/api/projects/{pid}/tasks", json={"title": "third", "column": "now"})

    assert refusal.status_code == 409, refusal.text
    notes = [t["handoff_note"] for t in refusal.json()["now_tasks"]]
    assert notes == [note, None]
