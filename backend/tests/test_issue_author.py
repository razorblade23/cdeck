"""The author of a Linked Task's Issue, as Sync brings it in (T-1199)."""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task


def test_sync_stores_the_author_of_each_issue_it_brings_in(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    # A directory with none of the layout of cdeck's own repository.
    (tmp_path / "src").mkdir()
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "one", author="octocat")
    github.open_issue(REPO, 2, "two", author="hubot")

    assert sync_and_take_on(client, project["id"])["last_error"] is None

    later = board(client, project["id"])["later"]
    assert [t["issue_author"] for t in later] == ["octocat", "hubot"]
    assert client.get(f"/api/tasks/{later[0]['id']}").json()["issue_author"] == "octocat"


def test_a_task_linked_before_gets_the_author_at_the_next_sync(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "one", author=None)
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, author="octocat")

    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["later"]
    assert task["issue_author"] == "octocat"


def test_each_sync_refreshes_the_author(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "one", author="old-name")
    sync_and_take_on(client, project["id"])

    github.edit_issue(REPO, 1, author="new-name")
    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["later"]
    assert task["issue_author"] == "new-name"


def test_a_closed_issue_gives_its_task_the_author_in_done(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "one", author=None)
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, author="octocat")
    github.close_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    [task] = board(client, project["id"])["done"]
    assert task["issue_author"] == "octocat"


def test_an_issue_of_a_deleted_account_has_no_author(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "one", author="octocat")
    sync_and_take_on(client, project["id"])
    github.edit_issue(REPO, 1, author=None)
    github.open_issue(REPO, 2, "two", author=None)

    assert sync_and_take_on(client, project["id"])["last_error"] is None

    later = board(client, project["id"])["later"]
    assert [t["issue_author"] for t in later] == [None, None]


def test_linking_by_hand_stores_the_author_and_unlinking_the_repo_forgets_it(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    local = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1, "one", author="octocat")

    linked = client.post(f"/api/tasks/{local['id']}/link", json={"issue_number": 1})

    assert linked.json()["issue_author"] == "octocat", linked.text

    removed = client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})

    assert removed.status_code == 200, removed.text
    assert client.get(f"/api/tasks/{local['id']}").json()["issue_author"] is None


def test_a_local_task_in_a_project_without_a_repo_has_no_author(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "mine")

    assert task["issue_author"] is None
