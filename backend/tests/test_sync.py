import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from sqlalchemy.exc import IntegrityError
from test_archiving import archive, unarchive
from test_projects import make_project
from test_tasks import board, make_task, titles

REPO = "octo/alpha"


def make_synced_project(client: TestClient, tmp_path: Path, name: str = "alpha", **extra) -> dict:
    return make_project(client, tmp_path, name, **{"github_repo": REPO, **extra})


def sync(client: TestClient, project_id: int) -> dict:
    response = client.post(f"/api/projects/{project_id}/sync")
    assert response.status_code == 200, response.text
    return response.json()


def numbers(tasks: list[dict]) -> list[int | None]:
    return [t["issue_number"] for t in tasks]


def sync_status(client: TestClient, project_id: int) -> dict:
    return board(client, project_id)["sync_status"]


NEVER_SYNCED = {"last_synced_at": None, "last_error": None}


def unexpected(error: str) -> str:
    """The Sync error saved for an unexpected error of this type."""
    return f"Sync failed unexpectedly ({error}). The server log has the details."


def test_sync_creates_a_linked_task_in_intake_for_an_open_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 7, "Fix the login", body="It breaks.")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert status["last_synced_at"] is not None
    [task] = board(client, project["id"])["intake"]
    assert task["title"] == "Fix the login"
    assert task["body"] == "It breaks."
    assert task["issue_number"] == 7
    assert task["issue_url"] == "https://github.com/octo/alpha/issues/7"
    assert client.get(f"/api/tasks/{task['id']}").json() == task


def test_new_linked_tasks_go_below_those_waiting_in_issue_number_order(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    make_task(client, project["id"], "mine")
    for number in (12, 3, 8):
        github.open_issue(REPO, number, f"issue {number}")

    sync(client, project["id"])
    github.open_issue(REPO, 1, "issue 1")
    sync(client, project["id"])

    state = board(client, project["id"])
    assert titles(state["later"]) == ["mine"]
    arrived = state["intake"]
    assert titles(arrived) == ["issue 3", "issue 8", "issue 12", "issue 1"]
    assert [t["position"] for t in arrived] == [0, 1, 2, 3]
    assert numbers(arrived) == [3, 8, 12, 1]
    assert state["later"][0]["issue_url"] is None


def test_every_open_issue_appears_in_intake_only(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    for number in range(1, 251):
        github.open_issue(REPO, number)

    sync(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["intake"]) == list(range(1, 251))
    assert [state[c] for c in ("now", "next", "later", "done")] == [[], [], [], []]


def test_syncing_again_creates_no_duplicates(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    github.open_issue(REPO, 2)
    sync_and_take_on(client, project["id"])
    first = board(client, project["id"])["later"][0]
    client.post(f"/api/tasks/{first['id']}/move", json={"column": "now", "position": 0})

    sync(client, project["id"])
    sync(client, project["id"])

    state = board(client, project["id"])
    assert numbers(state["now"]) == [1]
    assert numbers(state["later"]) == [2]
    assert state["next"] == state["done"] == state["intake"] == []


def test_two_projects_may_each_have_a_task_for_the_same_issue_number(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    alpha = make_synced_project(client, tmp_path)
    beta = make_synced_project(client, tmp_path, "beta", github_repo="octo/beta")
    github.open_issue(REPO, 1, "in alpha")
    github.open_issue("octo/beta", 1, "in beta")

    sync(client, alpha["id"])
    sync(client, beta["id"])

    assert titles(board(client, alpha["id"])["intake"]) == ["in alpha"]
    assert titles(board(client, beta["id"])["intake"]) == ["in beta"]


def test_an_issue_closed_before_sync_first_saw_it_never_appears_on_the_board(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "old news")
    github.open_issue(REPO, 2, "still open")
    github.close_issue(REPO, 1)

    sync(client, project["id"])

    state = board(client, project["id"])
    assert titles(state["intake"]) == ["still open"]
    assert state["done"] == state["later"] == []


def test_an_empty_issue_body_leaves_the_task_without_a_body(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, body="")

    sync(client, project["id"])

    assert board(client, project["id"])["intake"][0]["body"] is None


def test_a_linked_task_in_now_shows_its_issue_in_the_shared_now_strip(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    other = make_project(client, tmp_path, "other")
    github.open_issue(REPO, 5)
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    client.post(f"/api/tasks/{task['id']}/move", json={"column": "now", "position": 0})

    [card] = board(client, other["id"])["now"]

    assert card["issue_number"] == 5
    assert card["issue_url"] == "https://github.com/octo/alpha/issues/5"


@pytest.mark.parametrize(
    ("archived", "repo", "reason"),
    [(True, REPO, "project_archived"), (False, None, "project_without_repo")],
)
def test_sync_is_refused_for_an_archived_project_or_one_without_a_repo(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    archived: bool,
    repo: str | None,
    reason: str,
) -> None:
    project = make_project(client, tmp_path, github_repo=repo)
    github.open_issue(REPO, 1)
    before = sync_status(client, project["id"])
    if archived:
        archive(client, project["id"])

    response = client.post(f"/api/projects/{project['id']}/sync")

    assert response.status_code == 409
    assert response.json()["reason"] == reason
    unarchive(client, project["id"])
    assert board(client, project["id"])["intake"] == []
    assert sync_status(client, project["id"]) == before


def test_syncing_an_unknown_project_is_404(client: TestClient) -> None:
    assert client.post("/api/projects/999/sync").status_code == 404


def test_a_failed_sync_reports_the_message_and_leaves_the_board_unchanged(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1)
    succeeded = sync(client, project["id"])
    github.open_issue(REPO, 2)
    github.failure = "gh is not logged in. Run `gh auth login`."
    before = board(client, project["id"])

    status = sync(client, project["id"])

    assert status == {
        "last_synced_at": succeeded["last_synced_at"],
        "last_error": "gh is not logged in. Run `gh auth login`.",
    }
    assert board(client, project["id"]) == {**before, "sync_status": status}


def test_a_first_sync_that_fails_saves_only_the_error(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.failure = "Could not resolve to a Repository with the name 'octo/alpha'."

    sync(client, project["id"])

    assert sync_status(client, project["id"]) == {
        "last_synced_at": None,
        "last_error": "Could not resolve to a Repository with the name 'octo/alpha'.",
    }


def test_a_sync_that_cannot_be_applied_in_full_changes_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1, "fine")
    github.open_issue(REPO, 2, title=None)  # cannot be stored
    before = board(client, project["id"])

    status = sync(client, project["id"])

    assert status == {"last_synced_at": None, "last_error": unexpected("IntegrityError")}
    assert board(client, project["id"]) == {**before, "sync_status": status}


def test_an_unexpected_error_is_saved_as_the_sync_error_and_logged(
    client: TestClient, github: FakeGitHub, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    project = make_synced_project(client, tmp_path)
    make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1)
    succeeded = sync(client, project["id"])
    github.failure = "error connecting to api.github.com"
    sync(client, project["id"])
    github.crashes[REPO] = RuntimeError("boom")
    before = board(client, project["id"])
    caplog.clear()

    status = sync(client, project["id"])

    assert status == {
        "last_synced_at": succeeded["last_synced_at"],
        "last_error": unexpected("RuntimeError"),
    }
    assert board(client, project["id"]) == {**before, "sync_status": status}
    [record] = [r for r in caplog.records if r.name == "cdeck.board.sync"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert record.exc_info[1] is github.crashes[REPO]


def refuse_to_save_sync_errors(client: TestClient) -> None:
    """Make the database refuse any change of a Project's Sync error."""
    with client.app.state.engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER refuse_sync_error BEFORE UPDATE OF last_sync_error ON project "
            "BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )


def test_sync_now_fails_if_the_failure_cannot_be_saved(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    before = sync_status(client, project["id"])
    github.crashes[REPO] = RuntimeError("boom")
    refuse_to_save_sync_errors(client)

    # The test client raises what the server would answer with a 500.
    with pytest.raises(IntegrityError):
        client.post(f"/api/projects/{project['id']}/sync")

    assert sync_status(client, project["id"]) == before


@pytest.mark.parametrize("new_repo", ["octo/elsewhere", None])
def test_the_snapshot_is_discarded_if_the_repo_changed_while_it_was_fetched(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    github.during_fetch = lambda: client.patch(
        f"/api/projects/{project['id']}", json={"github_repo": new_repo}
    )

    status = sync(client, project["id"])

    assert status["last_synced_at"] is None
    assert board(client, project["id"])["intake"] == []


def test_a_change_of_capitalisation_during_the_fetch_keeps_the_snapshot(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    github.during_fetch = lambda: client.patch(
        f"/api/projects/{project['id']}", json={"github_repo": "Octo/Alpha"}
    )

    sync(client, project["id"])

    assert numbers(board(client, project["id"])["intake"]) == [1]


def test_the_snapshot_is_discarded_if_the_project_was_archived_while_it_was_fetched(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    before = sync_status(client, project["id"])
    github.open_issue(REPO, 1)
    github.during_fetch = lambda: archive(client, project["id"])

    status = sync(client, project["id"])

    assert status == before
    unarchive(client, project["id"])
    assert board(client, project["id"])["intake"] == []


@pytest.mark.parametrize("change", ["new repo", "no repo", "archived"])
def test_an_unexpected_error_is_discarded_if_the_project_changed_while_github_was_read(
    client: TestClient, github: FakeGitHub, tmp_path: Path, change: str
) -> None:
    project = make_synced_project(client, tmp_path)
    before = sync_status(client, project["id"])
    changed: list[dict] = []

    def change_then_crash() -> None:
        if change == "archived":
            archive(client, project["id"])
            changed.append(before)
        else:
            repo = "octo/elsewhere" if change == "new repo" else None
            client.patch(f"/api/projects/{project['id']}", json={"github_repo": repo})
            changed.append(sync_status(client, project["id"]))
        raise RuntimeError("boom")

    github.during_fetch = change_then_crash

    status = sync(client, project["id"])

    [expected] = changed
    assert status == expected
    if change == "archived":
        unarchive(client, project["id"])
    assert sync_status(client, project["id"]) == expected


def test_a_project_never_synced_has_no_sync_status(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert sync_status(client, project["id"]) == NEVER_SYNCED


def test_a_later_board_read_shows_when_the_project_was_last_synced(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    other = make_synced_project(client, tmp_path, "beta", github_repo="octo/beta")
    github.open_issue(REPO, 1)
    others_status = sync_status(client, other["id"])
    started = datetime.now(UTC)

    status = sync(client, project["id"])

    assert started <= datetime.fromisoformat(status["last_synced_at"]) <= datetime.now(UTC)
    assert status["last_error"] is None
    assert sync_status(client, project["id"]) == status
    assert sync_status(client, other["id"]) == others_status


def test_the_next_successful_sync_clears_the_error(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    github.failure = "error connecting to api.github.com"
    sync(client, project["id"])
    github.failure = None

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert status["last_synced_at"] is not None
    assert sync_status(client, project["id"]) == status


@pytest.mark.parametrize("new_repo", ["octo/elsewhere", None])
def test_a_failure_is_discarded_if_the_repo_changed_while_github_was_read(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    github.failure = "error connecting to api.github.com"

    def change_repo() -> None:
        github.failure = None  # only the read already under way fails this way
        client.patch(f"/api/projects/{project['id']}", json={"github_repo": new_repo})

    github.during_fetch = change_repo

    status = sync(client, project["id"])

    assert status["last_error"] != "error connecting to api.github.com"
    assert sync_status(client, project["id"]) == status


def test_a_failure_is_discarded_if_the_project_was_archived_while_github_was_read(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    before = sync_status(client, project["id"])
    github.failure = "error connecting to api.github.com"
    github.during_fetch = lambda: archive(client, project["id"])

    status = sync(client, project["id"])

    assert status == before
    unarchive(client, project["id"])
    assert sync_status(client, project["id"]) == before
