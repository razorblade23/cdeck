"""Changes made, and other requests, while a Worktree is being made.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, move
from httpx2 import Response
from test_parallel_sessions import shown, switched_on, update, updated
from test_projects import make_project
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_tasks import board, make_task, titles

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost, git: FakeGit
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    app = create_app(settings, github=github, session_host=session_host, git=git)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def while_adding(git: FakeGit, request: Callable) -> Meanwhile:
    """Make the request while the next Worktree is being made."""
    meanwhile = Meanwhile(request)
    git.during_add = meanwhile
    return meanwhile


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


@pytest.mark.parametrize(
    ("same_task", "reason"),
    [(True, "task_has_session"), (False, "project_busy")],
    ids=["one Task", "two Tasks"],
)
def test_two_starts_while_a_worktree_is_made_give_one_session_and_one_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    same_task: bool,
    reason: str,
) -> None:
    first = make_task(client, project["id"], "first")
    second = first if same_task else make_task(client, project["id"], "second")
    other = while_adding(git, lambda: start(client, second["id"]))

    started(client, first["id"])

    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, reason)
    assert live_ids(session_host) == [first["id"]]
    assert len(git.added) == 1


@pytest.mark.parametrize("had_a_holder", [False, True], ids=["free Project", "busy Project"])
def test_a_session_appearing_while_a_worktree_is_made_is_never_stopped(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    had_a_holder: bool,
) -> None:
    holder = make_task(client, project["id"], "holder")
    newcomer = make_task(client, project["id"], "newcomer")
    wanted = make_task(client, project["id"], "wanted")
    if had_a_holder:
        session_host.open(holder["id"])
    git.during_add = lambda: session_host.open(newcomer["id"])

    response = start(client, wanted["id"], stop_other_session=True)

    assert (response.status_code, response.json()["reason"]) == (409, "project_busy")
    assert response.json()["holding_task_id"] == newcomer["id"]
    expected = [holder["id"]] if had_a_holder else []
    assert live_ids(session_host) == sorted([*expected, newcomer["id"]])
    assert session_host.launches == []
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
    assert "try again" in refusal.json()["message"]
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
    opening = Meanwhile(lambda: start(client, task["id"]))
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
