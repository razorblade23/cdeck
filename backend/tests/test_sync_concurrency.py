"""Overlapping Syncs, and changes made while a Sync is under way.

Requests here overlap, so the app runs on a database file: an in-memory database has one
connection, which concurrent requests would share.
"""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Thread

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, move
from httpx2 import Response
from intake_helpers import sync_and_take_on
from test_ideas import capture
from test_promote import promote
from test_sync import REPO, make_synced_project, numbers, sync
from test_tasks import board, make_task, titles

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        yield client


def test_overlapping_syncs_of_a_project_run_one_after_the_other(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "old title")
    second_status: list[dict] = []
    second = Thread(target=lambda: second_status.append(sync(client, project["id"])))

    def overlap() -> None:
        github.edit_issue(REPO, 1, title="new title")
        second.start()
        second.join(timeout=0.5)  # time to overtake the first Sync, if nothing holds it back

    github.during_fetch = overlap

    first_status = sync(client, project["id"])
    second.join(timeout=10)

    assert first_status["last_error"] is None
    assert second_status[0]["last_error"] is None
    # The older read never overwrites the newer one.
    assert titles(board(client, project["id"])["intake"]) == ["new title"]


def during_write(
    github: FakeGitHub, request: Callable[[], Response]
) -> tuple[Callable[[], Response], list[bool]]:
    """Have `request` start while the next Sync or link is writing an Issue to a Task.

    Returns a function giving the request's response once the writing is over, and a list that
    records whether the request got through before the writing had finished.
    """
    responses: list[Response] = []
    thread = Thread(target=lambda: responses.append(request()))
    overtook: list[bool] = []

    def start() -> None:
        thread.start()
        thread.join(timeout=0.5)  # time to get through, if nothing holds it back
        overtook.append(not thread.is_alive())

    github.during_write = start

    def response() -> Response:
        thread.join(timeout=10)
        [only] = responses
        return only

    return response, overtook


@pytest.mark.parametrize(
    "change",
    [
        lambda client, project, task: client.post(f"/api/projects/{project}/archive"),
        lambda client, project, task: client.patch(
            f"/api/projects/{project}", json={"github_repo": "octo/elsewhere"}
        ),
        lambda client, project, task: client.delete(f"/api/tasks/{task}"),
    ],
    ids=["archive", "repo change", "deletion"],
)
def test_a_change_made_while_a_snapshot_is_applied_waits_for_the_sync_to_finish(
    client: TestClient, github: FakeGitHub, tmp_path: Path, change: Callable
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    response, overtook = during_write(github, lambda: change(client, project["id"], task["id"]))

    status = sync(client, project["id"])

    assert response().is_success, response().text
    assert overtook == [False]
    assert status["last_error"] is None


@pytest.mark.parametrize("new_repo", ["octo/elsewhere", None])
def test_a_repo_change_made_while_a_snapshot_is_applied_leaves_nothing_linked(
    client: TestClient, github: FakeGitHub, tmp_path: Path, new_repo: str | None
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "added before")
    sync(client, project["id"])
    github.open_issue(REPO, 2, "added by this Sync")
    response, _ = during_write(
        github,
        lambda: client.patch(f"/api/projects/{project['id']}", json={"github_repo": new_repo}),
    )

    sync(client, project["id"])

    assert response().status_code == 200, response().text
    arrived = board(client, project["id"])["intake"]
    assert titles(arrived) == ["added before", "added by this Sync"]
    assert numbers(arrived) == [None, None]


def test_a_link_made_while_a_snapshot_is_applied_leaves_the_issue_with_one_task(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "added before")
    sync_and_take_on(client, project["id"])
    mine = make_task(client, project["id"], "mine", column="next")
    github.open_issue(REPO, 2, "new on GitHub")
    response, _ = during_write(github, lambda: link(client, mine["id"], 2))

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert response().status_code == 200, response().text
    state = board(client, project["id"])
    assert numbers(state["later"]) == [1]
    assert state["intake"] == []
    assert [(t["id"], t["issue_number"]) for t in state["next"]] == [(mine["id"], 2)]


@pytest.mark.parametrize(
    ("same_task", "second_status"), [(False, 200), (True, 409)], ids=["two Tasks", "one Task"]
)
def test_two_links_to_one_issue_at_once_leave_it_with_one_task(
    client: TestClient, github: FakeGitHub, tmp_path: Path, same_task: bool, second_status: int
) -> None:
    project = make_synced_project(client, tmp_path)
    first = make_task(client, project["id"], "first", column="next")
    second = first if same_task else make_task(client, project["id"], "second", column="next")
    github.open_issue(REPO, 1, "the Issue")
    # The first link starts the second one while it is writing its Task.
    response, _ = during_write(github, lambda: link(client, second["id"], 1))

    first_response = link(client, first["id"], 1)

    assert first_response.status_code == 200, first_response.text
    assert response().status_code == second_status, response().text
    [only] = board(client, project["id"])["next"]
    assert (only["id"], only["issue_number"]) == (second["id"], 1)


def test_a_sync_that_waited_its_turn_reacts_to_the_tasks_the_one_before_it_added(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "quick one")
    second = Thread(target=lambda: sync(client, project["id"]))

    def overlap() -> None:
        github.close_issue(REPO, 1)
        second.start()
        second.join(timeout=0.5)

    github.during_fetch = overlap

    sync(client, project["id"])
    second.join(timeout=10)

    state = board(client, project["id"])
    assert state["later"] == state["intake"] == []
    assert titles(state["done"]) == ["quick one"]


def test_a_task_deleted_while_it_is_being_linked_dismisses_the_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    mine = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1)
    response, _ = during_write(github, lambda: client.delete(f"/api/tasks/{mine['id']}"))

    assert link(client, mine["id"], 1).status_code == 200

    assert response().status_code == 204, response().text
    sync(client, project["id"])
    shown = board(client, project["id"])
    assert shown["later"] == shown["intake"] == []


def test_an_edit_made_while_a_task_is_being_linked_is_refused(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    mine = make_task(client, project["id"], "mine")
    github.open_issue(REPO, 1, "the Issue")
    response, _ = during_write(
        github, lambda: client.patch(f"/api/tasks/{mine['id']}", json={"title": "edited"})
    )

    assert link(client, mine["id"], 1).status_code == 200

    assert (response().status_code, response().json()["reason"]) == (409, "task_linked")
    shown = board(client, project["id"])
    assert titles(shown["later"]) == ["the Issue"]
    assert shown["intake"] == []


@pytest.mark.parametrize("change", ["move", "create", "promote"])
def test_a_task_entering_a_column_while_a_sync_fills_it_gets_a_position_of_its_own(
    client: TestClient, github: FakeGitHub, tmp_path: Path, change: str
) -> None:
    project = make_synced_project(client, tmp_path)
    # Sync fills Later with a reopened Issue of a Task that was taken on.
    github.open_issue(REPO, 1, "from GitHub")
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 1)
    sync(client, project["id"])
    mine = make_task(client, project["id"], "mine", column="next")
    idea = capture(client, "an idea", project_id=project["id"])
    changes = {
        "move": lambda: move(client, mine["id"], "later"),
        "create": lambda: client.post(
            f"/api/projects/{project['id']}/tasks", json={"title": "created"}
        ),
        "promote": lambda: promote(client, idea["id"], [{"title": "promoted"}]),
    }
    github.reopen_issue(REPO, 1)
    response, _ = during_write(github, changes[change])

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert response().is_success, response().text
    later = board(client, project["id"])["later"]
    assert [t["position"] for t in later] == [0, 1]
    assert later[0]["title"] == "from GitHub"


def test_an_agents_task_entering_intake_while_a_sync_fills_it_gets_a_position_of_its_own(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "from GitHub")
    response, _ = during_write(
        github,
        lambda: client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "an Agent's"},
            headers={"X-Cdeck-Author": "agent"},
        ),
    )

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert response().is_success, response().text
    arrived = board(client, project["id"])["intake"]
    assert [t["position"] for t in arrived] == [0, 1]
    assert titles(arrived) == ["from GitHub", "an Agent's"]
