"""Board changes on a Task with a live Session."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, moved, open_and_sync
from httpx2 import Response
from intake_helpers import sync_and_take_on
from test_archiving import archive, names
from test_projects import make_project
from test_sessions import listed, stopped
from test_start import started
from test_sync import REPO, numbers
from test_tasks import board, make_task, titles


def running(client: TestClient) -> list[int]:
    """The ids of the Tasks with a live Session."""
    return [s["task_id"] for s in listed(client)]


def move_and_stop(client: TestClient, task_id: int, column: str, position: int = 99) -> Response:
    body = {"column": column, "position": position, "stop_session": True}
    return client.post(f"/api/tasks/{task_id}/move", json=body)


@pytest.fixture
def pid(client: TestClient, tmp_path: Path) -> int:
    return make_project(client, tmp_path)["id"]


@pytest.mark.parametrize("column", ["next", "later", "done"])
def test_a_move_leaves_the_session_running(client: TestClient, pid: int, column: str) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])

    moved(client, task["id"], column)

    [card] = board(client, pid)[column]
    assert (card["id"], card["has_session"]) == (task["id"], True)
    assert running(client) == [task["id"]]


@pytest.mark.parametrize("destination", ["next", "later", "done"])
def test_a_swap_that_pushes_a_task_out_of_now_leaves_its_session_running(
    client: TestClient, pid: int, destination: str
) -> None:
    out = make_task(client, pid, "out")
    started(client, out["id"])
    make_task(client, pid, "other", column="now")
    entering = make_task(client, pid, "entering")

    response = client.post(
        f"/api/tasks/{entering['id']}/move",
        json={
            "column": "now",
            "position": 0,
            "swap_out_task_id": out["id"],
            "swap_destination": destination,
        },
    )

    assert response.status_code == 200, response.text
    assert titles(board(client, pid)[destination]) == ["out"]
    assert running(client) == [out["id"]]


def test_a_move_to_done_can_stop_the_session(client: TestClient, pid: int) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])

    response = move_and_stop(client, task["id"], "done")

    assert response.status_code == 200, response.text
    assert (response.json()["column"], response.json()["has_session"]) == ("done", False)
    assert titles(board(client, pid)["done"]) == ["a"]
    assert running(client) == []


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_asking_to_stop_does_nothing_on_a_move_elsewhere(
    client: TestClient, pid: int, column: str
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])

    response = move_and_stop(client, task["id"], column)

    assert response.status_code == 200, response.text
    assert running(client) == [task["id"]]


@pytest.mark.parametrize(
    ("column", "position", "archived"),
    [("done", -1, False), ("nowhere", 0, False), ("done", 0, True)],
    ids=["negative-position", "unknown-column", "archived-project"],
)
def test_a_move_that_is_refused_or_invalid_stops_nothing(
    client: TestClient,
    session_host: FakeSessionHost,
    pid: int,
    column: str,
    position: int,
    archived: bool,
) -> None:
    task = make_task(client, pid, "a")
    if archived:
        archive(client, pid)
    session_host.open(task["id"])  # after archiving, which a live Session would refuse

    response = move_and_stop(client, task["id"], column, position)

    assert response.status_code in (409, 422), response.text
    assert running(client) == [task["id"]]


def test_a_move_is_not_made_if_the_session_cannot_be_stopped(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])
    before = board(client, pid)
    session_host.stop_failure = "tmux did not answer within 5 s."

    response = move_and_stop(client, task["id"], "done")

    assert response.status_code == 502, response.text
    assert response.json()["reason"] == "stop_failed"
    assert board(client, pid) == before


def delete(client: TestClient, task_id: int, **params: bool) -> Response:
    return client.delete(f"/api/tasks/{task_id}", params=params)


@pytest.mark.parametrize("params", [{}, {"stop_session": False}], ids=["unsaid", "declined"])
def test_deleting_a_task_with_a_live_session_is_refused_unless_stopping_it_is_confirmed(
    client: TestClient, pid: int, params: dict
) -> None:
    task = make_task(client, pid, "a")
    attach = started(client, task["id"])["attach_command"]
    before = board(client, pid)

    response = delete(client, task["id"], **params)

    assert response.status_code == 409, response.text
    assert response.json() == {
        "reason": "delete_needs_stop",
        "message": "The Task 'a' has a live Session, which deleting the Task would stop.",
        "task_id": task["id"],
        "task_number": task["number"],
        "task_title": "a",
        "attach_command": attach,
    }
    assert board(client, pid) == before
    assert running(client) == [task["id"]]


def test_a_confirmed_delete_stops_the_session_and_deletes_the_task(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])

    response = delete(client, task["id"], stop_session=True)

    assert response.status_code == 204, response.text
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert session_host.live_sessions() == []


def test_a_confirmed_dismiss_stops_the_session_and_keeps_the_issue_off_the_board(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    session_host.open(task["id"])

    assert delete(client, task["id"], stop_session=True).status_code == 204

    sync_and_take_on(client, project["id"])
    assert board(client, project["id"])["later"] == []
    assert session_host.live_sessions() == []


def test_a_refused_dismiss_records_no_dismissal(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    session_host.open(task["id"])
    assert delete(client, task["id"]).json()["reason"] == "delete_needs_stop"
    assert numbers(board(client, project["id"])["later"]) == [7]
    session_host.end(task["id"])

    # Only a Dismissal would stop an Issue that Sync removed from coming back when reopened.
    github.close_issue(REPO, 7, "not_planned")
    sync_and_take_on(client, project["id"])
    github.reopen_issue(REPO, 7)
    sync_and_take_on(client, project["id"])

    assert numbers(board(client, project["id"])["later"]) == [7]


@pytest.mark.parametrize("confirmed", [False, True])
def test_a_task_can_be_deleted_once_its_session_has_ended(
    client: TestClient, session_host: FakeSessionHost, pid: int, confirmed: bool
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])
    session_host.end(task["id"])

    assert delete(client, task["id"], stop_session=confirmed).status_code == 204


def test_a_task_is_not_deleted_if_its_session_cannot_be_stopped(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])
    before = board(client, pid)
    session_host.stop_failure = "tmux did not answer within 5 s."

    response = delete(client, task["id"], stop_session=True)

    assert (response.status_code, response.json()["reason"]) == (502, "stop_failed")
    assert board(client, pid) == before


UNREADABLE = {
    "reason": "sessions_unreadable",
    "message": "Could not check for live Sessions, so nothing was changed: "
    "tmux did not answer within 5 s.",
}


@pytest.mark.parametrize("confirmed", [False, True])
def test_a_delete_is_refused_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, pid: int, confirmed: bool
) -> None:
    task = make_task(client, pid, "a")
    session_host.listing_failure = "tmux did not answer within 5 s."

    response = delete(client, task["id"], stop_session=confirmed)

    assert response.status_code == 502, response.text
    assert response.json() == UNREADABLE
    assert titles(board(client, pid)["later"]) == ["a"]


def test_a_dismiss_is_refused_when_the_sessions_cannot_be_queried(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    session_host.listing_failure = "tmux did not answer within 5 s."

    assert delete(client, task["id"]).json() == UNREADABLE

    session_host.listing_failure = None
    assert numbers(board(client, project["id"])["later"]) == [7]


def test_deleting_an_unknown_task_is_404_even_if_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost
) -> None:
    session_host.listing_failure = "tmux did not answer within 5 s."

    assert delete(client, 999).status_code == 404


@pytest.mark.parametrize("column", ["next", "later", "done"])
def test_archiving_a_project_with_a_live_session_is_refused(
    client: TestClient, pid: int, column: str
) -> None:
    task = make_task(client, pid, "a")
    attach = started(client, task["id"])["attach_command"]
    moved(client, task["id"], column)
    before = board(client, pid)

    response = archive(client, pid)

    assert response.status_code == 409, response.text
    assert response.json() == {
        "reason": "project_has_session",
        "message": "The Task 'a' has a live Session. Stop it before archiving the Project.",
        "project_id": pid,
        "holding_task_id": task["id"],
        "holding_task_number": task["number"],
        "holding_task_title": "a",
        "attach_command": attach,
    }
    assert board(client, pid) == before
    assert names(client, archived="true") == []
    assert running(client) == [task["id"]]


@pytest.mark.parametrize("end", ["stop", "exit"])
def test_a_project_can_be_archived_once_its_session_has_ended(
    client: TestClient, session_host: FakeSessionHost, pid: int, end: str
) -> None:
    task = make_task(client, pid, "a")
    started(client, task["id"])
    moved(client, task["id"], "later")
    if end == "stop":
        stopped(client, task["id"])
    else:
        session_host.end(task["id"])

    assert archive(client, pid).status_code == 200


def test_archiving_ignores_the_sessions_of_other_projects(
    client: TestClient, tmp_path: Path, pid: int
) -> None:
    other = make_project(client, tmp_path, "other")["id"]
    started(client, make_task(client, other, "busy")["id"])
    moved(client, board(client, other)["now"][0]["id"], "later")

    assert archive(client, pid).status_code == 200


def test_archiving_is_refused_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    make_task(client, pid, "a")
    session_host.listing_failure = "tmux did not answer within 5 s."

    response = archive(client, pid)

    assert response.status_code == 502, response.text
    assert response.json() == UNREADABLE
    assert names(client, archived="true") == []


def test_archiving_an_archived_project_again_asks_nothing_of_the_sessions(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    archive(client, pid)
    session_host.listing_failure = "tmux did not answer within 5 s."

    assert archive(client, pid).status_code == 200


def test_linking_is_refused_when_the_task_it_would_remove_has_a_live_session(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [added] = open_and_sync(client, github, project, 7)
    task = make_task(client, project["id"], "mine")
    session_host.open(added["id"])
    before = board(client, project["id"])

    response = link(client, task["id"], 7)

    assert response.status_code == 409, response.text
    assert response.json() == {
        "reason": "link_would_remove_session",
        "message": "Linking would remove the Task 'issue 7', which has a live Session. "
        "Stop it first.",
        "task_id": added["id"],
        "task_number": added["number"],
        "task_title": "issue 7",
        "issue_number": 7,
        "attach_command": f"fake attach task-{added['id']}",
    }
    assert board(client, project["id"]) == before


def test_a_link_works_once_the_session_of_the_task_it_removes_has_ended(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    [added] = open_and_sync(client, github, project, 7)
    task = make_task(client, project["id"], "mine")
    session_host.open(added["id"])
    session_host.end(added["id"])

    assert link(client, task["id"], 7).status_code == 200
    assert [t["id"] for t in board(client, project["id"])["later"]] == [task["id"]]


def test_a_session_started_while_github_is_read_stops_the_link(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [added] = open_and_sync(client, github, project, 7)
    task = make_task(client, project["id"], "mine")
    github.during_fetch = lambda: started(client, added["id"])

    response = link(client, task["id"], 7)

    assert response.json()["reason"] == "link_would_remove_session"
    assert running(client) == [added["id"]]
    assert titles(board(client, project["id"])["now"]) == ["issue 7"]


@pytest.mark.parametrize("removes_a_task", [False, True])
def test_the_session_of_the_task_being_linked_does_not_stop_a_link(
    client: TestClient, github: FakeGitHub, project: dict, removes_a_task: bool
) -> None:
    github.open_issue(REPO, 7, "issue 7")
    if removes_a_task:
        sync_and_take_on(client, project["id"])
    task = make_task(client, project["id"], "mine")
    started(client, task["id"])

    response = link(client, task["id"], 7)

    assert response.status_code == 200, response.text
    assert (response.json()["issue_number"], response.json()["has_session"]) == (7, True)
    assert running(client) == [task["id"]]


def test_a_link_that_would_remove_a_task_is_refused_when_the_sessions_cannot_be_queried(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    open_and_sync(client, github, project, 7)
    task = make_task(client, project["id"], "mine")
    before = board(client, project["id"])
    session_host.listing_failure = "tmux did not answer within 5 s."

    response = link(client, task["id"], 7)

    assert response.status_code == 502, response.text
    assert response.json() == UNREADABLE
    session_host.listing_failure = None
    assert board(client, project["id"]) == before


def test_a_link_that_removes_nothing_needs_no_word_on_the_sessions(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    github.open_issue(REPO, 7)
    task = make_task(client, project["id"], "mine")
    session_host.listing_failure = "tmux did not answer within 5 s."

    assert link(client, task["id"], 7).status_code == 200
