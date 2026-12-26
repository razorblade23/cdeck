"""Every text the backend writes names a Task by its number, and a new branch is named after it
(T-1013). Each Task here has another's id as its number.
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import get_run
from sqlalchemy import text
from sqlmodel import Session, select
from task_numbers import rotate_numbers
from test_combine_steps import COMBINE, LINK, ended, step_of
from test_delegate_steps import (
    PARENT,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
)
from test_gate_steps import answer
from test_join_steps import settle
from test_merge_locally import press
from test_projects import make_project
from test_pull_requests import committed
from test_start import started
from test_tasks import make_task
from worktree_helpers import directory, removed, switched_on, updated

from cdeck.board import publish_marker, pull_request_body, task_numbers
from cdeck.board.models import Task
from cdeck.workflows import checks
from cdeck.workflows.models import Run, Step

AGENT = {"X-Cdeck-Author": "agent"}


def two_tasks(client: TestClient, project: dict) -> tuple[dict, dict, dict[int, int]]:
    """A Task whose number is the other's id, that other Task, and the numbers by id."""
    other = make_task(client, project["id"], "Chart the reefs")
    mine = make_task(client, project["id"], "Draw the map")
    numbers = rotate_numbers(client, project["id"])
    assert numbers[mine["id"]] == other["id"]
    return mine, other, numbers


def read(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def set_number(client: TestClient, task_id: int, number: int) -> None:
    with client.app.state.engine.begin() as connection:
        connection.execute(
            text("UPDATE task SET number = :n WHERE id = :id"), {"n": number, "id": task_id}
        )


# --- Branches ------------------------------------------------------------------------------


def test_a_new_branch_is_named_after_the_number_and_is_kept(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    mine, other, numbers = two_tasks(client, project)
    branch = f"T-{numbers[mine['id']]}/draw-the-map"

    started(client, mine["id"])

    assert git.branch_of(directory(session_host)) == branch
    assert read(client, other)["worktree_branch"] is None
    # The Session is keyed by the id, as the publish marker is.
    assert session_host.launches[-1].task_id == mine["id"]
    with Session(client.app.state.engine) as db:
        assert f"task={mine['id']} " in publish_marker.marker_for(db.get(Task, mine["id"]))

    # A Task that has a branch keeps it, whatever its number is now.
    session_host.stop(mine["id"])
    removed(client, mine["id"])
    set_number(client, mine["id"], 900)
    started(client, mine["id"])
    assert git.branch_of(directory(session_host)) == branch


def test_a_branch_name_another_project_has_taken_is_left_alone(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    first = switched_on(client, git, tmp_path)
    second = make_project(client, Path(first["working_dir"]), "borealis")
    second = updated(client, second["id"], parallel_sessions=True)
    taken, _, numbers = two_tasks(client, first)
    mine = make_task(client, second["id"], "Draw the map")
    set_number(client, mine["id"], numbers[taken["id"]])
    started(client, taken["id"])
    name = f"T-{numbers[taken['id']]}/draw-the-map"
    repository = Path(first["working_dir"])
    git.commit(directory(session_host))
    held = git.branches_of(repository)[name]

    started(client, mine["id"])

    assert git.branch_of(directory(session_host)) == f"{name}-2"
    assert git.branches_of(repository)[name] == held
    assert read(client, taken)["worktree_branch"] == name


@pytest.mark.parametrize(
    "branch",
    [
        "T-7/draw-the-map",
        "T-7/draw-the-map-2",
        "T-7",
        "T-7-2",
        "T-7-draw-the-map",  # where a branch `T-7` is in the way
        "cdeck/T-7-draw-the-map-0a1b2c3d-rescued",
        "cdeck/7-draw-the-map-0a1b2c3d-autostash",  # of a Worktree made before
    ],
)
def test_making_such_a_branch_is_no_change_of_a_steps_own(branch: str) -> None:
    assert checks.ref_changes({}, {f"refs/heads/{branch}": "abc"}, None, None) == []


@pytest.mark.parametrize(
    "branch", ["T-7x", "T-x/draw", "feature/T-7/draw", "7-draw", "cdeck/draw", "cdeck/T-7x"]
)
def test_making_a_branch_that_only_looks_like_one_is_a_change(branch: str) -> None:
    assert len(checks.ref_changes({}, {f"refs/heads/{branch}": "abc"}, None, None)) == 1


# --- Refusals and merge messages -----------------------------------------------------------


def test_refusals_name_tasks_by_number(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "atlas")
    parent = make_task(client, project["id"], "Survey")
    child = make_task(client, project["id"], "Coast", parent_id=parent["id"])
    numbers = rotate_numbers(client, project["id"])
    up, down = f"T-{numbers[parent['id']]}", f"T-{numbers[child['id']]}"

    def message(path: str, body: dict, **headers: dict) -> str:
        response = client.post(f"/api/tasks/{path}", json=body, **headers)
        assert response.status_code >= 400, response.text
        return response.json()["message"]

    looped = message(f"{child['id']}/blockers", {"blocker_id": child["id"]})
    assert looped.startswith(f"{down} cannot be Blocked by itself")
    in_tree = message(f"{child['id']}/blockers", {"blocker_id": parent["id"]})
    assert in_tree.startswith(f"{up} is above or below {down}")
    done = {"column": "done", "position": 0}
    open_below = message(f"{parent['id']}/move", done)
    assert f"open Child Tasks ({down})" in open_below
    claim = message(f"{child['id']}/claim", {}, headers=AGENT | {"X-Cdeck-Session": "0"})
    assert down in claim
    assert read(client, parent)["column"] != "done"


def test_the_message_of_a_local_merge_names_the_task_by_number(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    other = make_task(client, project["id"], "Chart the reefs")
    task, _ = committed(client, session_host, git, project)
    numbers = rotate_numbers(client, project["id"])
    branch = read(client, task)["worktree_branch"]

    assert press(client, task["id"]).status_code == 200

    [(_, _, _, message)] = git.local_merges
    assert message == f"Merge branch '{branch}' (T-{numbers[task['id']]} {task['title']})"
    assert read(client, other)["column"] != "done"


# --- Step outputs, prompts and `{{ task }}` ------------------------------------------------

HOLD = """\
  - id: hold
    type: gate
    message: "{{ ok.answer }}"
    answers: [go]
"""
REPORT = """\
  - id: report
    type: gate
    message: "{{ combine.combined }}"
    answers: [done]
"""


def forget_numbers(client: TestClient, run_id: int, key: str) -> None:
    """Make the Step's stored output one from before outputs held numbers."""

    def strip(data):
        if isinstance(data, list):
            return [strip(item) for item in data]
        if not isinstance(data, dict):
            return data
        return {k: strip(v) for k, v in data.items() if not k.endswith("task_number")}

    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run_id, Step.key == key)).one()
        step.output = strip(step.output)
        db.add(step)
        db.commit()


def test_a_run_holding_outputs_with_ids_only_goes_on_and_reads_numbers(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    parent = PARENT.replace("  - id: hand\n", HOLD + "  - id: hand\n")
    project, run = delegating(
        client, tmp_path, workflows, claude, parent=parent, after=LINK + COMBINE + REPORT
    )
    assert answer(client, run["id"], "go").status_code == 200
    settle(client, run["id"], "at_gate")
    numbers = rotate_numbers(client, project["id"])
    with Session(client.app.state.engine) as db:
        items = step_of(get_run(client, run["id"]), "make")["output"]["items"]
        ids = [item["task_id"] for item in items]
        assert db.get(Run, run["id"]).task_id not in ids
    forget_numbers(client, run["id"], "make")

    assert answer(client, run["id"], "go").status_code == 200
    done = settle(client, run["id"], "at_gate")

    children = children_of(client, done)
    assert [c["task_id"] for c in children] == ids
    combined = step_of(done, "combine")["output"]["combined"]
    assert [c["task_number"] for c in combined] == [numbers[i] for i in ids]
    lines = done["gate"]["message"].split("\n")
    assert [line.split()[0] for line in lines] == [f"T-{numbers[i]}" for i in ids]
    # A Combine step's output from before outputs held numbers reads the same.
    forget_numbers(client, run["id"], "combine")
    assert get_run(client, run["id"])["gate"]["message"] == done["gate"]["message"]
    with Session(client.app.state.engine) as db:
        for child_id in ids:
            [sent] = [r for r in db.exec(select(Run).where(Run.task_id == child_id))]
            assert sent.state == "completed"
    # `{{ issue }}`, which is `{{ task }}`, in the prompt of each Child Run's Agent.
    prompts = str(stand_in_claude.calls(claude))
    assert all(f"Task T-{numbers[i]}" in prompts for i in ids)
    assert answer(client, run["id"], "done").status_code == 200
    assert ended(client, run["id"])["state"] == "completed"


def test_what_a_step_reads_holds_no_task_id(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "atlas")
    mine, other, numbers = two_tasks(client, project)
    stored = {"items": [{"index": 0, "task_id": mine["id"]}, {"index": 1, "task_id": 999}]}

    with Session(client.app.state.engine) as db:
        read_back = task_numbers.read_output(db, "task", stored)
        # A number held already names the Task after it is deleted.
        kept = task_numbers.read_output(db, "combine", {"left_out": [_entry(999, 4)]})
        # What an Agent gave is its own, whatever it calls its fields.
        own = task_numbers.read_output(db, "agent", {"ticket_task_id": mine["id"]})
        written = task_numbers.stored_output(db, "delegate", stored)

    assert read_back == {"items": [{"index": 0, "task_number": numbers[mine["id"]]}, {"index": 1}]}
    assert kept == {"left_out": [{"task_number": 4}]}
    assert own == {"ticket_task_id": mine["id"]}
    assert written["items"][0] == {
        "index": 0,
        "task_id": mine["id"],
        "task_number": numbers[mine["id"]],
    }
    assert read(client, other)["number"] != other["id"]


def test_the_body_of_a_pull_request_names_child_tasks_by_number(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "atlas")
    mine, other, numbers = two_tasks(client, project)
    entry = {"task_id": mine["id"], "issue_number": None, "title": "Draw the map"}
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=other["id"],
            workflow_id="chart",
            workflow_name="Chart",
            workflow={"steps": []},
            task_title="Chart the reefs",
        )
        db.add(run)
        db.commit()
        output = {"combined": [entry], "left_out": [], "resolved": []}
        db.add(
            Step(
                run_id=run.id, key="c", position=0, type="combine", state="succeeded", output=output
            )
        )
        db.commit()

        body = pull_request_body.default_body(db, db.get(Task, other["id"]))

    assert f"- T-{numbers[mine['id']]} Draw the map" in body


def _entry(task_id: int, task_number: int) -> dict:
    return {"task_id": task_id, "task_number": task_number}
