"""Changing a Project's repo unlinks the old one: nothing of it applies to the new one."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved, sync_later_by_number
from intake_helpers import sync_and_take_on
from test_dismissal import delete
from test_sync import NEVER_SYNCED, REPO, make_synced_project, numbers, sync_status
from test_sync_state import full_board
from test_tasks import board, titles

NEW_REPO = "octo/elsewhere"
COLUMNS = ("now", "next", "later", "done")


def set_repo(client: TestClient, project_id: int, repo: str | None) -> None:
    response = client.patch(f"/api/projects/{project_id}", json={"github_repo": repo})
    assert response.status_code == 200, response.text


def dismiss_all_in_later(client: TestClient, project_id: int) -> None:
    """Sync, then delete every Linked Task in Later."""
    for task in sync_later_by_number(client, project_id).values():
        delete(client, task["id"])


@pytest.mark.parametrize("new_repo", [NEW_REPO, None])
def test_changing_or_clearing_the_repo_turns_linked_tasks_into_local_tasks(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    for number, column in enumerate(COLUMNS, start=1):
        github.open_issue(REPO, number, f"in {column}", body="text", labels=("bug",))
        sync_and_take_on(client, project["id"])
        task = board(client, project["id"])["later"][-1]
        moved(client, task["id"], column)
    before = full_board(client, project["id"])

    set_repo(client, project["id"], new_repo)

    after = full_board(client, project["id"])
    for column in COLUMNS:
        [old], [local] = before[column], after[column]
        for kept in ("id", "title", "body", "column", "position", "finished_at"):
            assert local[kept] == old[kept]
        assert local["issue_number"] is local["issue_url"] is None
        edit = client.patch(f"/api/tasks/{local['id']}", json={"title": "mine now"})
        assert edit.status_code == 200


@pytest.mark.parametrize("new_repo", [NEW_REPO, None])
def test_changing_or_clearing_the_repo_forgets_the_sync_status(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    github.failure = "error connecting to api.github.com"
    sync_and_take_on(client, project["id"])
    github.failure = None

    set_repo(client, project["id"], new_repo)

    status = sync_status(client, project["id"])
    assert status["last_synced_at"] is None
    # At most the new repo's first Sync has left an error of its own.
    assert "api.github.com" not in (status["last_error"] or "")
    if new_repo is None:
        assert status == NEVER_SYNCED


@pytest.mark.parametrize("via", [[NEW_REPO], [None, NEW_REPO]])
def test_dismissals_of_the_old_repo_do_not_apply_to_the_new_one(
    client: TestClient, github: FakeGitHub, tmp_path: Path, via: list[str | None]
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "old tracker")
    dismiss_all_in_later(client, project["id"])
    github.open_issue(NEW_REPO, 1, "unrelated work")

    for repo in via:
        set_repo(client, project["id"], repo)
    sync_and_take_on(client, project["id"])

    assert titles(board(client, project["id"])["later"]) == ["unrelated work"]


def test_naming_a_renamed_repo_by_its_new_name_counts_as_a_change(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "the work")
    sync_and_take_on(client, project["id"])
    github.rename_repo(REPO, NEW_REPO)

    set_repo(client, project["id"], NEW_REPO)
    sync_and_take_on(client, project["id"])

    later = board(client, project["id"])["later"]
    assert [(t["title"], t["issue_number"]) for t in later] == [
        ("the work", None),
        ("the work", 1),
    ]


def test_changing_only_the_capitalisation_keeps_links_dismissals_and_sync_status(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "tracker")
    dismiss_all_in_later(client, project["id"])
    github.open_issue(REPO, 2, "the work")
    sync_and_take_on(client, project["id"])
    github.failure = "error connecting to api.github.com"
    sync_and_take_on(client, project["id"])
    before = board(client, project["id"])

    set_repo(client, project["id"], "Octo/Alpha")

    assert board(client, project["id"]) == before
    github.failure = None
    sync_and_take_on(client, project["id"])
    assert numbers(board(client, project["id"])["later"]) == [2]


def test_saving_the_same_repo_with_other_changes_keeps_links_and_sync_status(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    before = board(client, project["id"])

    response = client.patch(
        f"/api/projects/{project['id']}", json={"name": "renamed", "github_repo": REPO}
    )

    assert response.status_code == 200
    after = board(client, project["id"])
    assert numbers(after["later"]) == [1]
    assert after["sync_status"] == before["sync_status"]


@pytest.mark.parametrize("new_repo", [NEW_REPO, None])
def test_a_sync_fetched_for_the_old_repo_changes_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    github.open_issue(REPO, 2)
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 1)
    github.remove_issue(REPO, 2)
    github.open_issue(REPO, 3)
    after_change: list[dict] = []

    def change_repo() -> None:
        set_repo(client, project["id"], new_repo)
        after_change.append(board(client, project["id"]))

    github.during_fetch = change_repo

    sync_and_take_on(client, project["id"])

    assert [board(client, project["id"])] == after_change
