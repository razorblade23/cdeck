"""Linking a Local Task to an open Issue by hand."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import link
from intake_helpers import sync_and_take_on
from test_archiving import archive, unarchive
from test_ideas import capture
from test_projects import make_project
from test_promote import promote
from test_sync import REPO, numbers
from test_tasks import board, make_task, titles


def linked(client: TestClient, task_id: int, number: int) -> dict:
    response = link(client, task_id, number)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_linked_task_takes_its_issues_text_labels_number_and_url(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "my words", body="my notes")
    github.open_issue(REPO, 7, "Fix the login", body="It breaks.", labels=("bug",))

    result = linked(client, task["id"], 7)

    assert result["id"] == task["id"]
    assert result["title"] == "Fix the login"
    assert result["body"] == "It breaks."
    assert [x["name"] for x in result["labels"]] == ["bug"]
    assert result["issue_number"] == 7
    assert result["issue_url"] == "https://github.com/octo/alpha/issues/7"
    assert board(client, project["id"])["later"] == [result]


def test_linking_keeps_the_tasks_column_position_and_source_idea(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    make_task(client, project["id"], "above", column="next")
    idea = capture(client, "do it", project_id=project["id"])
    [task] = promote(client, idea["id"], [{"title": "Do it", "column": "next"}]).json()["tasks"]
    make_task(client, project["id"], "below", column="next")
    github.open_issue(REPO, 7, "Fix the login")

    linked(client, task["id"], 7)

    state = board(client, project["id"])
    assert titles(state["next"]) == ["above", "Fix the login", "below"]
    kept = state["next"][1]
    assert (kept["id"], kept["position"], kept["source_idea_id"]) == (task["id"], 1, idea["id"])
    assert state["later"] == []


def test_a_task_in_done_stays_there_with_its_finish_time_when_linked(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine", column="done")
    github.open_issue(REPO, 7)

    linked(client, task["id"], 7)
    sync_and_take_on(client, project["id"])

    [done] = board(client, project["id"])["done"]
    assert (done["id"], done["finished_at"]) == (task["id"], task["finished_at"])


def test_a_linked_task_then_behaves_as_any_linked_task(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 7, "Fix the login")
    linked(client, task["id"], 7)

    edit = client.patch(f"/api/tasks/{task['id']}", json={"title": "mine again"})
    assert (edit.status_code, edit.json()["reason"]) == (409, "task_linked")
    github.edit_issue(REPO, 7, title="Fix the logout")
    sync_and_take_on(client, project["id"])
    assert titles(board(client, project["id"])["later"]) == ["Fix the logout"]
    github.close_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    assert [t["id"] for t in board(client, project["id"])["done"]] == [task["id"]]


def test_a_task_sync_added_for_the_issue_is_replaced_by_the_one_linked(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, "Fix the login")
    github.open_issue(REPO, 8, "other")
    sync_and_take_on(client, project["id"])
    added = board(client, project["id"])["later"][0]
    task = make_task(client, project["id"], "mine")

    linked(client, task["id"], 7)

    later = board(client, project["id"])["later"]
    assert titles(later) == ["other", "Fix the login"]
    assert [t["position"] for t in later] == [0, 1]
    assert later[1]["id"] == task["id"]
    assert client.get(f"/api/tasks/{added['id']}").status_code == 404


def test_replacing_the_task_sync_added_dismisses_nothing(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    task = make_task(client, project["id"], "mine")
    linked(client, task["id"], 7)
    # The Issue goes, so the Task turns Local; when it is back, Sync adds it afresh.
    github.remove_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 7, "back")

    sync_and_take_on(client, project["id"])

    assert numbers(board(client, project["id"])["later"]) == [None, 7]


def test_linking_a_dismissed_issue_cancels_the_dismissal(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    [added] = board(client, project["id"])["later"]
    client.delete(f"/api/tasks/{added['id']}")
    task = make_task(client, project["id"], "mine")
    linked(client, task["id"], 7)

    # Only a lasting dismissal would stop a removed, reopened Issue from coming back.
    github.close_issue(REPO, 7, "not_planned")
    sync_and_take_on(client, project["id"])
    github.reopen_issue(REPO, 7)
    sync_and_take_on(client, project["id"])

    assert numbers(board(client, project["id"])["later"]) == [7]


def refused(client: TestClient, project_id: int, task_id: int, number: int) -> tuple[int, str]:
    """Try a link that must be refused, checking it changes nothing; the status and reason."""
    before = board(client, project_id)
    response = link(client, task_id, number)
    assert board(client, project_id) == before
    return response.status_code, response.json()["reason"]


def test_linking_an_already_linked_task_is_refused(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7)
    github.open_issue(REPO, 8)
    sync_and_take_on(client, project["id"])
    task = board(client, project["id"])["later"][0]

    for number in (7, 8):
        assert refused(client, project["id"], task["id"], number) == (409, "task_already_linked")


def test_linking_in_an_archived_project_is_refused(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 7)
    archive(client, project["id"])

    response = link(client, task["id"], 7)

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")
    unarchive(client, project["id"])
    assert board(client, project["id"])["later"] == [task]


def test_linking_in_a_project_without_a_repo_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "mine")

    assert refused(client, project["id"], task["id"], 7) == (409, "project_without_repo")


def test_linking_a_closed_issue_is_refused_and_keeps_any_task_it_already_has(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 7)
    task = make_task(client, project["id"], "mine")

    assert refused(client, project["id"], task["id"], 7) == (409, "issue_closed")


@pytest.mark.parametrize("number", [99, 0, -1])
def test_linking_a_number_that_is_not_an_issue_is_refused(
    client: TestClient, github: FakeGitHub, project: dict, number: int
) -> None:
    # The adapter reports a pull request the same way as a number that doesn't exist: gone.
    github.open_issue(REPO, 7)
    task = make_task(client, project["id"], "mine")

    assert refused(client, project["id"], task["id"], number) == (422, "issue_not_found")


@pytest.mark.parametrize(
    "message",
    ["gh is not logged in. Run `gh auth login`.", "error connecting to api.github.com"],
)
def test_linking_when_github_cannot_be_read_reports_the_adapters_message(
    client: TestClient, github: FakeGitHub, project: dict, message: str
) -> None:
    task = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 7)
    github.failure = message

    assert refused(client, project["id"], task["id"], 7) == (502, "github_unreadable")
    assert link(client, task["id"], 7).json()["message"] == message


def test_linking_an_unknown_task_is_404(client: TestClient) -> None:
    response = link(client, 999, 7)

    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")


def tasks_on(client: TestClient, project_id: int) -> list[dict]:
    state = board(client, project_id)
    return [t for column in ("now", "next", "later", "done") for t in state[column]]


@pytest.mark.parametrize("synced_before", [False, True])
def test_a_sync_that_applies_after_a_link_creates_no_second_task(
    client: TestClient, github: FakeGitHub, project: dict, synced_before: bool
) -> None:
    github.open_issue(REPO, 7, "Fix the login")
    if synced_before:
        sync_and_take_on(client, project["id"])
    task = make_task(client, project["id"], "mine", column="next")
    github.during_fetch = lambda: linked(client, task["id"], 7)

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    [only] = tasks_on(client, project["id"])
    assert (only["id"], only["column"], only["issue_number"]) == (task["id"], "next", 7)


@pytest.mark.parametrize("change", ["completed", "not_planned", "removed"])
def test_a_sync_ignores_a_close_it_read_before_a_task_was_linked_to_the_issue(
    client: TestClient, github: FakeGitHub, project: dict, change: str
) -> None:
    github.open_issue(REPO, 7, "Fix the login")
    sync_and_take_on(client, project["id"])
    task = make_task(client, project["id"], "mine", column="next")
    if change == "removed":
        github.remove_issue(REPO, 7)
    else:
        github.close_issue(REPO, 7, change)

    def bring_back_and_link() -> None:
        github.open_issue(REPO, 7, "Fix the login")
        linked(client, task["id"], 7)

    github.during_fetch = bring_back_and_link

    sync_and_take_on(client, project["id"])

    [only] = tasks_on(client, project["id"])
    assert (only["id"], only["column"], only["issue_number"]) == (task["id"], "next", 7)


@pytest.mark.parametrize(
    ("meanwhile", "status_code", "reason"),
    [
        ("delete", 404, "task_not_found"),
        ("link", 409, "task_already_linked"),
        ("archive", 409, "project_archived"),
        ("clear repo", 409, "project_without_repo"),
        ("change repo", 409, "project_repo_changed"),
    ],
)
def test_a_link_is_refused_if_it_stopped_being_possible_while_github_was_read(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    meanwhile: str,
    status_code: int,
    reason: str,
) -> None:
    task = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 7)
    github.open_issue(REPO, 8)
    project_url = f"/api/projects/{project['id']}"
    changes = {
        "delete": lambda: client.delete(f"/api/tasks/{task['id']}"),
        "link": lambda: linked(client, task["id"], 8),
        "archive": lambda: archive(client, project["id"]),
        "clear repo": lambda: client.patch(project_url, json={"github_repo": None}),
        "change repo": lambda: client.patch(project_url, json={"github_repo": "octo/new"}),
    }
    github.during_fetch = changes[meanwhile]

    response = link(client, task["id"], 7)

    assert (response.status_code, response.json()["reason"]) == (status_code, reason)
    unarchive(client, project["id"])
    assert 7 not in numbers(tasks_on(client, project["id"]))


def test_a_change_of_capitalisation_while_github_is_read_does_not_stop_a_link(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 7)
    github.during_fetch = lambda: client.patch(
        f"/api/projects/{project['id']}", json={"github_repo": "Octo/Alpha"}
    )

    assert linked(client, task["id"], 7)["issue_number"] == 7


@pytest.mark.parametrize("synced_before", [False, True])
def test_a_sync_never_overwrites_a_task_linked_after_its_fetch_began(
    client: TestClient, github: FakeGitHub, project: dict, synced_before: bool
) -> None:
    github.open_issue(REPO, 7, "old title", body="old body", labels=("old",))
    if synced_before:
        sync_and_take_on(client, project["id"])
    task = make_task(client, project["id"], "mine")

    def edit_and_link() -> None:
        github.edit_issue(REPO, 7, title="new title", body="new body", labels=("new",))
        linked(client, task["id"], 7)

    github.during_fetch = edit_and_link

    sync_and_take_on(client, project["id"])

    [only] = tasks_on(client, project["id"])
    text = (only["title"], only["body"], [x["name"] for x in only["labels"]])
    assert text == ("new title", "new body", ["new"])
