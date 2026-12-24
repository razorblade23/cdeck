"""Changes made, and other requests, while a Worktree is being made.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

import shutil
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, move
from httpx2 import Response
from test_projects import make_project
from test_resume import placed
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_tasks import board, make_task, titles
from worktree_helpers import run_once, shown, update, updated, while_adding

pytestmark = pytest.mark.parallel_sessions


def test_the_board_can_be_changed_while_a_worktree_is_made(
    client: TestClient, git: FakeGit, project: dict
) -> None:
    task = make_task(client, project["id"], "started")
    other = make_task(client, project["id"], "other")
    meanwhile = while_adding(git, lambda: move(client, other["id"], "next"))

    started(client, task["id"])

    assert meanwhile.got_through is True
    assert meanwhile.response().status_code == 200
    assert titles(board(client, project["id"])["next"]) == ["other"]


def test_two_starts_of_a_task_while_its_worktree_is_made_give_one_session_and_one_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    other = while_adding(git, lambda: start(client, task["id"]), held_back=True)

    started(client, task["id"])

    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "task_has_session")
    assert live_ids(session_host) == [task["id"]]
    assert len(git.added) == 1


def test_starts_of_two_tasks_at_once_each_get_a_worktree_of_their_own(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    first = make_task(client, project["id"], "first")
    second = make_task(client, project["id"], "second")
    other = while_adding(git, lambda: start(client, second["id"]), held_back=True)

    started(client, first["id"])

    assert other.response().status_code == 200, other.response().text
    assert live_ids(session_host) == [first["id"], second["id"]]
    directories = {launch.task_id: launch.working_dir for launch in session_host.launches}
    assert sorted(directories.values()) == sorted(str(path) for path in git.worktrees)
    assert len(set(directories.values())) == 2
    assert len(git.branches) == 2


@pytest.mark.parametrize("stopping", [False, True], ids=["plain", "Stop it and continue"])
def test_a_session_appearing_while_a_worktree_is_made_runs_on_beside_the_new_one(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    stopping: bool,
) -> None:
    newcomer = make_task(client, project["id"], "newcomer")
    wanted = make_task(client, project["id"], "wanted")
    git.during_add = lambda: session_host.open(newcomer["id"])

    started(client, wanted["id"], stop_session_task_ids=[newcomer["id"]] if stopping else [])

    assert live_ids(session_host) == [newcomer["id"], wanted["id"]]


def test_switched_off_while_a_worktree_is_made_no_second_session_joins_the_main_checkout(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    switch = f"/api/projects/{project['id']}"
    client.patch(switch, json={"parallel_sessions": False})
    holder = make_task(client, project["id"], "holder")
    started(client, holder["id"])  # in the main checkout
    client.patch(switch, json={"parallel_sessions": True})
    wanted = make_task(client, project["id"], "wanted")
    while_adding(git, lambda: client.patch(switch, json={"parallel_sessions": False}))

    response = start(client, wanted["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "project_busy")
    assert live_ids(session_host) == [holder["id"]]
    assert [launch.task_id for launch in session_host.launches] == [holder["id"]]
    assert git.worktrees == {}
    assert git.branches == {}


def test_switched_off_while_a_worktree_is_made_a_confirmed_session_is_stopped(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    switch = f"/api/projects/{project['id']}"
    client.patch(switch, json={"parallel_sessions": False})
    holder = make_task(client, project["id"], "holder")
    started(client, holder["id"])  # in the main checkout
    client.patch(switch, json={"parallel_sessions": True})
    wanted = make_task(client, project["id"], "wanted")
    while_adding(git, lambda: client.patch(switch, json={"parallel_sessions": False}))

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert session_host.live_at_launches[-1] == [wanted["id"]]
    assert session_host.launches[-1].working_dir == project["working_dir"]
    assert git.worktrees == {}
    assert git.branches == {}


def test_a_session_on_an_unconfirmed_task_that_appears_while_a_worktree_is_made_is_not_stopped(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    wanted = make_task(client, project["id"], "wanted")
    shutil.rmtree(run_once(client, session_host, wanted["id"]))  # so that one is made again
    updated(client, project["id"], parallel_sessions=False)
    holder = make_task(client, project["id"], "holder")
    newcomer = make_task(client, project["id"], "newcomer")
    started(client, holder["id"])
    git.during_add = lambda: session_host.open(newcomer["id"])
    before, launches = placed(client, project["id"]), list(session_host.launches)

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert (response.status_code, response.json()["reason"]) == (409, "project_busy")
    assert response.json()["holding_tasks"] == [
        {"id": holder["id"], "number": holder["number"], "title": "holder", "agent": "claude-code"},
        {
            "id": newcomer["id"],
            "number": newcomer["number"],
            "title": "newcomer",
            "agent": "claude-code",
        },
    ]
    assert live_ids(session_host) == [holder["id"], newcomer["id"]]
    assert session_host.launches == launches
    assert placed(client, project["id"]) == before
    assert git.during_add is None  # the Session did appear while a Worktree was being made
    assert git.worktrees == {}


def test_a_task_moved_while_its_worktree_is_made_stays_where_it_was_moved(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "moving")
    while_adding(git, lambda: move(client, task["id"], "next"))

    result = started(client, task["id"])

    assert (result["column"], result["has_session"]) == ("next", True)
    assert [launch.task_id for launch in session_host.launches] == [task["id"]]


def test_now_filling_while_a_worktree_is_made_refuses_the_start_and_removes_it(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "late")
    ids = [make_task(client, project["id"], title)["id"] for title in ("one", "two")]
    meanwhile = while_adding(git, lambda: [move(client, i, "now") for i in ids][-1])

    response = start(client, task["id"])

    assert meanwhile.response().status_code == 200
    assert (response.status_code, response.json()["reason"]) == (409, "wip_limit_reached")
    assert session_host.launches == []
    assert git.worktrees == {}


def test_a_task_deleted_while_its_worktree_is_made_leaves_nothing_behind(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    while_adding(git, lambda: client.delete(f"/api/tasks/{task['id']}"))

    response = start(client, task["id"])

    assert response.status_code == 404, response.text
    assert session_host.launches == []
    assert git.worktrees == {}
    assert git.branches == {}


def test_switched_off_while_a_worktree_is_made_the_session_runs_in_the_main_checkout(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    while_adding(
        git,
        lambda: client.patch(f"/api/projects/{project['id']}", json={"parallel_sessions": False}),
    )

    started(client, task["id"])

    assert session_host.launches[-1].working_dir == project["working_dir"]
    assert git.worktrees == {}
    assert git.branches == {}


def change_directory(client: TestClient, project: dict, directory: Path | str) -> Response:
    return update(client, project["id"], working_dir=str(directory), name="renamed")


@pytest.mark.parametrize("moment", ["during_add", "during_open", "during_launch", "after_launch"])
def test_the_working_directory_cannot_be_changed_while_a_session_is_opened(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    moment: str,
) -> None:
    other = tmp_path / "other"
    git.make_repository(other)
    task = make_task(client, project["id"])
    meanwhile = Meanwhile(lambda: change_directory(client, project, other))
    setattr(git if moment == "during_add" else session_host, moment, meanwhile)

    started(client, task["id"])

    assert meanwhile.got_through is True  # refused at once rather than made to wait
    refusal = meanwhile.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "session_opening")
    assert "A Session is being opened" in refusal.json()["message"]
    assert "nothing was done: try again" in refusal.json()["message"]
    assert shown(client, project["id"]) == project
    [path] = git.worktrees
    assert session_host.launches[-1].working_dir == str(path)
    assert [made.directory for made in git.added] == [project["working_dir"]]
    # With the opening over, the Task's Worktree is what keeps the working directory.
    after = change_directory(client, project, other)
    assert (after.status_code, after.json()["reason"]) == (409, "project_has_worktrees")


def test_without_a_worktree_the_working_directory_can_be_changed_once_a_session_is_open(
    client: TestClient, session_host: FakeSessionHost, project: dict, tmp_path: Path
) -> None:
    updated(client, project["id"], parallel_sessions=False)
    other = tmp_path / "other"
    other.mkdir()
    task = make_task(client, project["id"])
    meanwhile = Meanwhile(lambda: change_directory(client, project, other))
    session_host.during_launch = meanwhile

    started(client, task["id"])

    assert meanwhile.response().json()["reason"] == "session_opening"
    assert change_directory(client, project, other).status_code == 200


def test_other_edits_and_other_projects_are_not_held_up_by_an_opening(
    client: TestClient, session_host: FakeSessionHost, project: dict, tmp_path: Path
) -> None:
    elsewhere = make_project(client, tmp_path, "elsewhere")
    task = make_task(client, project["id"])
    meanwhile = Meanwhile(
        lambda: [
            change_directory(client, elsewhere, tmp_path / "repository"),
            update(client, project["id"], working_dir=project["working_dir"], name="saved"),
        ]
    )
    session_host.during_launch = meanwhile

    started(client, task["id"])

    assert meanwhile.got_through is True
    assert [response.status_code for response in meanwhile.response()] == [200, 200]


def test_a_start_that_waited_for_a_change_of_working_directory_uses_the_new_one(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
) -> None:
    other = tmp_path / "other"
    git.make_repository(other)
    task = make_task(client, project["id"])
    opening = Meanwhile(lambda: start(client, task["id"]), held_back=True)
    check = git.check_repository

    def start_meanwhile(directory: str) -> None:  # asked for as the change is made
        git.check_repository = check
        opening()
        check(directory)

    git.check_repository = start_meanwhile

    assert change_directory(client, project, other).status_code == 200

    assert opening.got_through is False
    assert opening.response().status_code == 200, opening.response().text
    [path] = git.worktrees
    assert git.worktrees[path][0] == other.resolve()
    assert session_host.launches[-1].working_dir == str(path)
