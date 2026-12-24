"""Each Project counts its Tasks' numbers itself (T-1016).

`almanac` is made after `atlas` has Tasks, so its `T-1` has another id, and that number is the id
of a Task of `atlas`, which is to stay as it was. Its directory holds only prose.
"""

from pathlib import Path
from threading import Thread

import pytest
from cdeck_cli_runner import CdeckCli
from fake_git import FakeGit
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_projects import make_project
from test_promote import promote
from test_start import started
from test_sync import REPO, sync
from test_tasks import make_task
from worktree_helpers import updated

from cdeck.board import tasks
from cdeck.board.models import Task
from cdeck.workflows import task_creating

ATLAS_TITLES = ["Survey", "Legend", "Index"]


def read(client: TestClient, path: str):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def of_project(client: TestClient, project: dict) -> list[dict]:
    return sorted(read(client, f"/api/projects/{project['id']}/tasks"), key=lambda t: t["id"])


def numbers(client: TestClient, project: dict) -> list[int]:
    return [t["number"] for t in of_project(client, project)]


def folder(tmp_path: Path, name: str) -> Path:
    (tmp_path / name / "chapters").mkdir(parents=True)
    return tmp_path / name


@pytest.fixture
def atlas(client: TestClient, tmp_path: Path) -> dict:
    project = make_project(client, folder(tmp_path, "atlas"), "atlas")
    for title in ATLAS_TITLES:
        make_task(client, project["id"], title)
    return project


@pytest.fixture
def almanac(client: TestClient, atlas: dict, tmp_path: Path) -> dict:
    return make_project(client, folder(tmp_path, "almanac"), "almanac")


@pytest.fixture
def atlas_as_it_was(client: TestClient, atlas: dict) -> list[dict]:
    return of_project(client, atlas)


def assert_first_of_almanac(
    client: TestClient, almanac: dict, atlas: dict, before: list[dict]
) -> dict:
    """The one Task `almanac` has is its `T-1`, and `atlas` is as it was."""
    [made] = of_project(client, almanac)
    assert made["number"] == 1
    assert made["id"] != 1
    assert before[0]["id"] == made["number"]
    assert of_project(client, atlas) == before
    assert read(client, f"/api/projects/{almanac['id']}/tasks/by-number/1")["id"] == made["id"]
    return made


def test_each_project_counts_from_1(client: TestClient, atlas: dict, almanac: dict) -> None:
    first = make_task(client, almanac["id"], "Tides")
    second = make_task(client, almanac["id"], "Moon")
    later = make_task(client, atlas["id"], "Coast")

    assert (first["number"], second["number"], later["number"]) == (1, 2, 4)
    assert numbers(client, atlas) == [1, 2, 3, 4]
    assert first["id"] != 1


def test_a_task_made_on_the_board_takes_the_projects_number(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict]
) -> None:
    make_task(client, almanac["id"], "Tides")

    assert_first_of_almanac(client, almanac, atlas, atlas_as_it_was)


def test_cdeck_task_create_takes_the_projects_number(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict], tmp_path: Path
) -> None:
    cli = CdeckCli(client, tmp_path / "almanac")

    result = cli("create", "Tides")

    assert result.code == 0, result.err
    assert "T-1" in result.out
    assert_first_of_almanac(client, almanac, atlas, atlas_as_it_was)


def test_a_task_sync_adds_takes_the_projects_number(
    client: TestClient,
    github,
    atlas: dict,
    almanac: dict,
    atlas_as_it_was: list[dict],
) -> None:
    updated(client, almanac["id"], github_repo=REPO)
    github.open_issue(REPO, 7, "from GitHub")

    sync(client, almanac["id"])

    made = assert_first_of_almanac(client, almanac, atlas, atlas_as_it_was)
    assert made["issue_number"] == 7


def test_a_task_a_runs_step_makes_takes_the_projects_number(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict]
) -> None:
    parent = make_task(client, almanac["id"], "Tides")
    items = [task_creating.Item("Neap tides", "", ())]

    with Session(client.app.state.engine) as db:
        [made] = task_creating.write(db, 1, db.get(Task, parent["id"]), "split", {}, items)
        db.commit()

    child = read(client, f"/api/tasks/{made['task_id']}")
    assert (child["number"], child["parent_id"], child["parent_number"]) == (2, parent["id"], 1)
    assert of_project(client, atlas) == atlas_as_it_was


def test_a_task_an_idea_becomes_takes_the_projects_number(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict]
) -> None:
    idea = client.post("/api/ideas", json={"text": "tides", "project_id": almanac["id"]}).json()

    response = promote(client, idea["id"], [{"title": "Tides"}])

    assert response.status_code == 200, response.text
    assert_first_of_almanac(client, almanac, atlas, atlas_as_it_was)


def test_the_task_of_a_new_session_takes_the_projects_number(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict]
) -> None:
    response = client.post(f"/api/projects/{almanac['id']}/new-session", json={})

    assert response.status_code == 201, response.text
    assert_first_of_almanac(client, almanac, atlas, atlas_as_it_was)


def test_a_deleted_tasks_number_is_not_given_out_again(
    client: TestClient, atlas: dict, almanac: dict, atlas_as_it_was: list[dict]
) -> None:
    make_task(client, almanac["id"], "Tides")
    newest = make_task(client, almanac["id"], "Moon")
    assert client.delete(f"/api/tasks/{newest['id']}").status_code == 204

    assert make_task(client, almanac["id"], "Stars")["number"] == 3
    assert numbers(client, almanac) == [1, 3]
    assert of_project(client, atlas) == atlas_as_it_was


def test_a_task_that_is_not_saved_takes_no_number(client: TestClient, almanac: dict) -> None:
    with Session(client.app.state.engine) as db:
        tasks.add_task(db, almanac["id"], "Never saved", None, "later")
        db.rollback()

    assert make_task(client, almanac["id"], "Tides")["number"] == 1


def test_a_task_made_while_another_is_being_made_waits_and_takes_the_next_number(
    client: TestClient, almanac: dict
) -> None:
    engine = client.app.state.engine
    failures: list[Exception] = []

    def make_second() -> None:
        try:
            with Session(engine) as db:
                tasks.add_task(db, almanac["id"], "Second", None, "later")
                db.commit()
        except Exception as error:
            failures.append(error)

    second = Thread(target=make_second)
    with Session(engine) as db:
        tasks.add_task(db, almanac["id"], "First", None, "later")
        second.start()
        second.join(0.5)
        assert second.is_alive()
        db.commit()
    second.join(10)

    assert failures == []
    assert numbers(client, almanac) == [1, 2]


def test_tasks_created_at_once_get_different_numbers(client: TestClient, almanac: dict) -> None:
    statuses: list[int] = []

    def create() -> None:
        path = f"/api/projects/{almanac['id']}/tasks"
        statuses.append(client.post(path, json={"title": "Tides"}).status_code)

    threads = [Thread(target=create) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert statuses == [201] * 8
    assert sorted(numbers(client, almanac)) == list(range(1, 9))


def test_two_projects_in_one_repository_both_start_their_t_1_in_a_worktree(
    client: TestClient, git: FakeGit, atlas: dict, tmp_path: Path
) -> None:
    repository = tmp_path / "library"
    git.make_repository(repository)
    made = []
    for name in ("almanac", "gazette"):
        project = make_project(client, repository, name)
        updated(client, project["id"], parallel_sessions=True)
        made.append(make_task(client, project["id"], "Draw the map"))
    assert [t["number"] for t in made] == [1, 1]
    assert 1 not in [t["id"] for t in made]

    for task in made:
        started(client, task["id"])

    first, second = [read(client, f"/api/tasks/{t['id']}") for t in made]
    assert (first["worktree_branch"], second["worktree_branch"]) == (
        "cdeck/1-draw-the-map",
        "cdeck/1-draw-the-map-2",
    )
    assert first["worktree_path"] != second["worktree_path"]
    untouched = read(client, f"/api/projects/{atlas['id']}/tasks/by-number/1")
    assert untouched["worktree_path"] is None
