"""Take on and Turn down (ADR-0082): the two ways you take a Task out of Intake.

Their Projects are laid out unlike this repository and, but where a test says otherwise, have no
GitHub repo and only the Workflows a test writes.
"""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run
from sqlmodel import Session
from test_intake import AGENT, read, refused, runs_of, set_parent, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task
from track_helpers import pick
from workflow_helpers import write_workflow
from worktree_helpers import switched_on

from cdeck.board.models import Task

GATE = """\
version: 1
projects: [{project}]
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go, no]
"""


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path) -> dict:
    """A Project whose Triage Workflow waits at a Gate, so that its Run is there to be seen."""
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "look", GATE.format(project=project["name"]))
    assert pick(client, project["id"], triage="look").status_code == 200
    return project


def shown(client: TestClient, task_id: int) -> dict:
    """What the page reads before the press."""
    response = client.get(f"/api/tasks/{task_id}/take-on")
    assert response.status_code == 200, response.text
    return response.json()


def press(client: TestClient, task_id: int, approved: dict | None = None, **body):
    """Press Take on, which is answered before anything is done."""
    if approved is None:
        approved = shown(client, task_id)["approved"]
    return client.post(f"/api/tasks/{task_id}/take-on", json={"approved": approved, **body})


def carried_out() -> None:
    """Wait until every Take on that was accepted has ended."""
    for thread in [t for t in threading.enumerate() if t.name == "take-on"]:
        thread.join(20)
        assert not thread.is_alive(), "A Take on did not end."


def take_on(client: TestClient, task_id: int, approved: dict | None = None, **body):
    """Press Take on, and wait until what it began has ended."""
    response = press(client, task_id, approved, **body)
    carried_out()
    return response


def taken(client: TestClient, task_id: int, **body) -> dict:
    """Take the Task on, and read what then shows: the moved Task, and the Run that began."""
    response = take_on(client, task_id, **body)
    assert response.status_code == 202, response.text
    task = read(client, task_id)
    assert task["column"] != "intake", task["take_on"]
    assert task["take_on"] is None
    runs = runs_of(client, task_id)
    assert len(runs) <= 1
    return {"task": task, "run": runs[0] if runs else None}


def not_taken(client: TestClient, response, task_id: int, reason: str) -> str:
    """That the press was accepted, and the Task stays in Intake with this reason and no Run."""
    assert response.status_code == 202, response.text
    task = read(client, task_id)
    assert task["column"] == "intake"
    assert (task["take_on"]["state"], task["take_on"]["reason"]) == ("not_taken_on", reason)
    assert runs_of(client, task_id) == []
    return task["take_on"]["message"]


def later(client: TestClient, project: dict) -> list[str]:
    return [t["title"] for t in board(client, project["id"])["later"]]


# --- Take on -------------------------------------------------------------------------------


def test_taking_on_moves_the_task_to_the_bottom_of_later_and_begins_triage(
    client: TestClient, project: dict
) -> None:
    make_task(client, project["id"], "mine")
    task = waiting(client, project)
    before = shown(client, task["id"])
    assert (before["workflow_id"], before["workflow_name"], before["no_run_reason"]) == (
        "look",
        "look",
        None,
    )
    assert before["approved"]["title"] == "waiting"

    answer = taken(client, task["id"])

    assert later(client, project) == ["mine", "waiting"]
    assert answer["task"]["column"] == "later"
    assert answer["task"]["taken_on_at"] is not None
    assert (answer["run"]["workflow_id"], answer["run"]["state"]) == ("look", "at_gate")


def test_take_on_without_triage_only_moves_the_task(client: TestClient, project: dict) -> None:
    task = waiting(client, project)

    answer = taken(client, task["id"], triage=False)

    assert answer["run"] is None
    assert read(client, task["id"])["column"] == "later"


def test_changed_text_moves_nothing_and_the_new_text_can_be_read(
    client: TestClient, project: dict
) -> None:
    task = waiting(client, project)
    old = shown(client, task["id"])["approved"]
    client.patch(f"/api/tasks/{task['id']}", json={"body": "and also this"})

    for triage in (True, False):
        response = take_on(client, task["id"], old, triage=triage)
        message = not_taken(client, response, task["id"], "issue_changed")
        assert "not taken on" in message

    assert shown(client, task["id"])["approved"]["body"] == "and also this"


def test_an_issue_that_is_no_longer_open_is_not_taken_on(
    client: TestClient, github: FakeGitHub, tmp_path: Path, git: FakeGit
) -> None:
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=REPO)
    github.open_issue(REPO, 1, "Stranger's", "Do this.")
    sync(client, project["id"])
    [task] = board(client, project["id"])["intake"]
    approved = shown(client, task["id"])["approved"]
    assert (approved["title"], approved["body"]) == ("Stranger's", "Do this.")

    github.close_issue(REPO, 1)
    not_taken(client, take_on(client, task["id"], approved), task["id"], "issue_not_open")


def test_taking_on_needs_the_text_and_writes_nothing_to_github(
    client: TestClient, github: FakeGitHub, tmp_path: Path, git: FakeGit
) -> None:
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=REPO)
    github.open_issue(REPO, 1, "Stranger's", "Do this.")
    sync(client, project["id"])
    [task] = board(client, project["id"])["intake"]

    none = client.post(f"/api/tasks/{task['id']}/take-on", json={})
    assert none.status_code == 422
    assert none.json()["reason"] == "approval_required"
    # No Triage Workflow is picked: said beforehand, and taken on all the same.
    assert "Triage" in shown(client, task["id"])["no_run_reason"]
    answer = taken(client, task["id"])

    assert answer["task"]["column"] == "later"
    assert answer["run"] is None
    assert github.writes == []


@pytest.mark.parametrize("path", ["take-on", "turn-down"])
def test_an_agent_can_neither_take_on_nor_turn_down(
    client: TestClient, project: dict, path: str
) -> None:
    task = waiting(client, project)

    response = client.post(f"/api/tasks/{task['id']}/{path}", json={}, headers=AGENT)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"
    assert read(client, task["id"])["column"] == "intake"


def test_only_a_task_in_intake_is_taken_on_or_turned_down(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"], "mine")

    refused(client.get(f"/api/tasks/{task['id']}/take-on"), "not_in_intake")
    refused(take_on(client, task["id"], {"title": "mine"}), "not_in_intake")
    refused(client.post(f"/api/tasks/{task['id']}/turn-down", json={}), "not_in_intake")
    assert read(client, task["id"])["column"] == "later"


def test_a_parent_task_takes_every_task_below_it_along_and_begins_nothing(
    client: TestClient, project: dict
) -> None:
    parent = waiting(client, project, "spec")
    child = waiting(client, project, "child")
    grandchild = waiting(client, project, "grandchild")
    assert set_parent(client, grandchild["id"], child["id"]).status_code == 200
    assert set_parent(client, child["id"], parent["id"]).status_code == 200
    before = shown(client, parent["id"])
    assert before["workflow_id"] is None
    assert "Parent Task" in before["no_run_reason"]
    assert before["takes_along"] == [child["number"], grandchild["number"]]

    answer = taken(client, parent["id"])

    assert answer["run"] is None
    for one in (parent, child, grandchild):
        now = read(client, one["id"])
        assert now["column"] == "later"
        assert now["taken_on_at"] is not None
        assert runs_of(client, one["id"]) == []
    assert later(client, project) == ["spec"]


def test_a_child_task_in_intake_is_not_taken_on_by_itself(
    client: TestClient, project: dict
) -> None:
    parent = waiting(client, project, "spec")
    child = waiting(client, project, "child")
    assert set_parent(client, child["id"], parent["id"]).status_code == 200

    message = refused(client.get(f"/api/tasks/{child['id']}/take-on"))
    refused(take_on(client, child["id"], {"title": "child"}))

    assert f"T-{parent['number']}" in message
    assert read(client, child["id"])["column"] == "intake"


def test_a_child_task_under_a_task_that_is_taken_on_becomes_open_under_it(
    client: TestClient, project: dict
) -> None:
    parent = make_task(client, project["id"], "spec")
    child = waiting(client, project, "child")
    # As Sync puts a sub-issue there: T-1198 lets no request do it.
    with_parent(client, child["id"], parent["id"])

    answer = taken(client, child["id"], triage=False)

    assert (answer["task"]["column"], answer["task"]["parent_id"]) == ("later", parent["id"])
    assert later(client, project) == ["spec"]


def with_parent(client: TestClient, task_id: int, parent_id: int) -> None:
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        task.parent_id = parent_id
        db.add(task)
        db.commit()


@pytest.mark.parametrize(
    ("workflow", "why"),
    [
        (None, "has no Workflow picked"),
        ("version: 1\nprojects: [{project}]\nsteps: []\n", "can't run"),
        (GATE, "no longer exists"),
        (
            "version: 1\nprojects: [{project}]\nsteps:\n  - id: say\n    type: issue\n"
            "    comment: Hello.\n",
            "Local Task",
        ),
    ],
    ids=["missing-pick", "invalid", "missing-file", "unusable-on-this-task"],
)
def test_without_a_usable_triage_workflow_the_task_is_still_taken_on(
    client: TestClient, project: dict, workflows: Path, workflow: str | None, why: str
) -> None:
    if workflow is None:
        assert client.patch(
            f"/api/projects/{project['id']}", json={"triage_workflow": None}
        ).is_success
    else:
        write_workflow(workflows, "look", workflow.format(project=project["name"]))
        if workflow == GATE:
            (workflows / "look.yaml").unlink()
    task = waiting(client, project)
    before = shown(client, task["id"])
    assert before["workflow_id"] is None
    assert why in before["no_run_reason"]

    answer = taken(client, task["id"])

    assert answer["task"]["column"] == "later"
    assert answer["run"] is None


def test_a_blocked_tasks_triage_is_queued(client: TestClient, project: dict) -> None:
    blocker = make_task(client, project["id"], "first")
    task = waiting(client, project)
    assert client.post(
        f"/api/tasks/{task['id']}/blockers", json={"blocker_id": blocker["id"]}
    ).is_success
    before = shown(client, task["id"])
    assert [h["id"] for h in before["held_by"]] == [blocker["id"]]

    answer = taken(client, task["id"])

    assert answer["run"]["state"] == "queued"


def test_the_move_and_the_run_are_saved_together(
    client: TestClient, project: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, project)
    approved = shown(client, task["id"])["approved"]

    def fails(*_args, **_kwargs):
        raise RuntimeError("the Run could not begin")

    monkeypatch.setattr(client.app.state.runs, "_begin_next", fails)
    response = take_on(client, task["id"], approved)

    not_taken(client, response, task["id"], "take_on_failed")
    assert read(client, task["id"])["taken_on_at"] is None


# --- Turn down -----------------------------------------------------------------------------


def turn_down(client: TestClient, task_id: int, **body):
    return client.post(f"/api/tasks/{task_id}/turn-down", json=body)


def test_turning_down_finishes_the_task_as_wontfix_and_writes_nothing_to_github(
    client: TestClient, github: FakeGitHub, tmp_path: Path, git: FakeGit
) -> None:
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=REPO)
    github.open_issue(REPO, 1, "Stranger's", "Do this.")
    sync(client, project["id"])
    [task] = board(client, project["id"])["intake"]

    response = turn_down(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["column"] == "done"
    assert "wontfix" in [label["name"] for label in response.json()["labels"]]
    assert github.writes == []


def test_turning_down_a_parent_task_asks_about_its_child_tasks(
    client: TestClient, project: dict
) -> None:
    parent = waiting(client, project, "spec")
    child = waiting(client, project, "child")
    assert set_parent(client, child["id"], parent["id"]).status_code == 200

    refused(turn_down(client, parent["id"]), "children_open")
    assert read(client, parent["id"])["column"] == "intake"
    assert turn_down(client, parent["id"], children="wontfix").status_code == 200

    assert read(client, child["id"])["column"] == "done"


def test_turning_down_asks_about_queued_runs(client: TestClient, project: dict) -> None:
    blocker = waiting(client, project, "first")
    held = make_task(client, project["id"], "after")
    assert client.post(
        f"/api/tasks/{held['id']}/blockers", json={"blocker_id": blocker["id"]}
    ).is_success
    run = dispatched(client, held["id"], "look")
    assert run["state"] == "queued"

    refused(turn_down(client, blocker["id"]), "queued_runs")
    assert turn_down(client, blocker["id"], runs_answered=[run["id"]]).status_code == 200

    assert get_run(client, run["id"])["state"] == "cancelled"


@pytest.mark.parametrize("linked", [True, False], ids=["dismiss", "delete"])
def test_dismiss_and_delete_still_work_in_intake(
    client: TestClient, github: FakeGitHub, tmp_path: Path, git: FakeGit, linked: bool
) -> None:
    repository = tmp_path / "almanac"
    git.make_repository(repository)
    project = make_project(client, repository, "almanac", github_repo=REPO)
    if linked:
        github.open_issue(REPO, 1, "Stranger's")
        sync(client, project["id"])
        [task] = board(client, project["id"])["intake"]
    else:
        task = waiting(client, project)

    response = client.delete(f"/api/tasks/{task['id']}")  # which Dismisses a Linked Task's Issue

    assert response.is_success, response.text
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404


# --- What must not delay it ----------------------------------------------------------------


def moved_in_time(client: TestClient, task_id: int, let_go: Callable[[], object]) -> None:
    """Take the Task on, and fail unless it is answered and has moved in time. `let_go` ends what
    would keep it waiting, so that a failing test ends too.
    """
    approved = shown(client, task_id)["approved"]
    answers = []
    taking = threading.Thread(
        target=lambda: answers.append(take_on(client, task_id, approved, triage=False))
    )
    taking.start()
    taking.join(10)  # under the 15 s a locked database and the 30 s a full pool are waited for
    waiting_still = taking.is_alive()
    let_go()
    taking.join(60)
    assert not waiting_still, "Take on waited"
    assert [answer.status_code for answer in answers] == [202]
    assert read(client, task_id)["column"] == "later"


def test_taking_on_does_not_wait_for_whoever_is_reading_the_database(
    client: TestClient, project: dict, database_file: Path
) -> None:
    task = waiting(client, project)
    reader = sqlite3.connect(database_file, isolation_level=None, check_same_thread=False)
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM task").fetchall()

    moved_in_time(client, task["id"], reader.close)


def test_taking_on_does_not_wait_for_a_connection_that_other_requests_hold(
    client: TestClient, project: dict
) -> None:
    task = waiting(client, project)
    # As many requests as the server carries out at once, each still holding its connection.
    held = [client.app.state.engine.connect() for _ in range(40)]

    moved_in_time(client, task["id"], lambda: [one.close() for one in held])
