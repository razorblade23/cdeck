"""Intake, the Column for Tasks you have not taken on, and what is refused there (ADR-0082).

Most of these tests put a Task there themselves; what arrives there is in
`test_intake_arrivals.py`. Their Projects have no GitHub repo and, but where a test writes one, no
Workflow at all.
"""

import threading
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatch, dispatched, get_run, retry_run
from sqlmodel import Session
from test_sync import REPO, sync
from test_tasks import board, make_task
from workflow_helpers import write_workflow
from worktree_helpers import switched_on, updated

from cdeck.board import tasks
from cdeck.board.models import Task

pytestmark = pytest.mark.usefixtures("tracks_may_merge")

AGENT = {"X-Cdeck-Author": "agent"}
GATE = """\
version: 1
projects: [{project}]
trigger: {{label: go}}
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go, no]
"""


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path) -> dict:
    """A Project with Parallel Sessions, so that every way of beginning work is open in it."""
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    return project


def into_intake(client: TestClient, task_id: int) -> None:
    """Put a Task in Intake, as it would arrive there."""
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        task.column, task.taken_on_at = "intake", None
        db.add(task)
        db.commit()


def read(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()


def waiting(client: TestClient, project: dict, title: str = "waiting", **extra) -> dict:
    task = make_task(client, project["id"], title, **extra)
    into_intake(client, task["id"])
    return read(client, task["id"])


def refused(response, reason: str = "task_in_intake") -> str:
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == reason, response.text
    return response.json()["message"]


def runs_of(client: TestClient, task_id: int) -> list[dict]:
    return client.get(f"/api/tasks/{task_id}/runs").json()


def set_parent(client: TestClient, task_id: int, parent_id: int | None, **kwargs):
    return client.put(f"/api/tasks/{task_id}/parent", json={"parent_id": parent_id}, **kwargs)


def create(client: TestClient, project: dict, **body):
    headers = body.pop("headers", {})
    return client.post(
        f"/api/projects/{project['id']}/tasks", json={"title": "t", **body}, headers=headers
    )


# --- The Column and the taken-on record ----------------------------------------------------


def test_a_task_you_make_is_taken_on_and_so_is_a_child_under_a_taken_on_task(
    client: TestClient, project: dict
) -> None:
    parent = make_task(client, project["id"], "parent")
    child = make_task(client, project["id"], "child", parent_id=parent["id"])
    by_agent = create(client, project, parent_id=parent["id"], headers=AGENT).json()
    done = make_task(client, project["id"], "done", column="done")

    for task in (parent, child, by_agent, done):
        assert task["taken_on_at"] is not None
    assert by_agent["column"] == "later"


def test_the_board_does_not_list_intake_among_its_columns(
    client: TestClient, project: dict
) -> None:
    task = waiting(client, project)

    shown = board(client, project["id"])

    assert all(
        t["id"] != task["id"] for column in ("now", "next", "later", "done") for t in shown[column]
    )
    assert task["column"] == "intake" and task["taken_on_at"] is None


def test_new_tasks_go_to_the_bottom_of_intake(client: TestClient, project: dict) -> None:
    with Session(client.app.state.engine) as db:
        made = [tasks.add_task(db, project["id"], name, None, "intake") for name in ("a", "b")]
        db.commit()
        ids = [task.id for task in made]

    assert [read(client, i)["position"] for i in ids] == [0, 1]
    assert [read(client, i)["taken_on_at"] for i in ids] == [None, None]


@pytest.mark.parametrize(
    "request_of",
    [
        lambda p, t: (f"/api/tasks/{t}/move", {"column": "intake", "position": 0}),
        lambda p, t: (f"/api/projects/{p}/tasks", {"title": "x", "column": "intake"}),
        lambda p, t: (
            f"/api/tasks/{t}/move",
            {"column": "now", "position": 0, "swap_out_task_id": t, "swap_destination": "intake"},
        ),
        lambda p, t: (f"/api/tasks/{t}/start", {"swap_destination": "intake"}),
    ],
    ids=["move", "create", "swap", "start-swap"],
)
def test_nothing_is_put_into_intake_by_hand(client: TestClient, project: dict, request_of) -> None:
    task = make_task(client, project["id"])
    url, body = request_of(project["id"], task["id"])

    response = client.post(url, json=body)

    assert response.status_code == 422, response.text
    assert read(client, task["id"])["column"] == "later"


def test_promote_does_not_put_a_task_into_intake(client: TestClient, project: dict) -> None:
    idea = client.post("/api/ideas", json={"text": "an idea", "project_id": project["id"]}).json()

    response = client.post(
        f"/api/ideas/{idea['id']}/promote",
        json={"tasks": [{"title": "x", "column": "intake"}]},
    )

    assert response.status_code == 422, response.text


# --- What is refused -----------------------------------------------------------------------


@pytest.mark.parametrize("under_parent", [False, True], ids=["itself", "under-a-parent"])
def test_every_way_of_beginning_work_is_refused_in_intake(
    client: TestClient, project: dict, session_host: FakeSessionHost, under_parent: bool
) -> None:
    task = make_task(client, project["id"], "work")
    ended = dispatched(client, task["id"], "go")
    assert client.post(f"/api/runs/{ended['id']}/cancel").status_code == 200
    assert client.post(f"/api/tasks/{task['id']}/start", json={}).status_code == 200
    session_host.end(task["id"])
    moved(client, task["id"], "later")
    launched = len(session_host.launches)
    if under_parent:
        # Its Column says Later: only its Parent Task's says Intake.
        parent = make_task(client, project["id"], "parent")
        assert set_parent(client, task["id"], parent["id"]).status_code == 200
        into_intake(client, parent["id"])
    else:
        into_intake(client, task["id"])
    holder = make_task(client, project["id"], "holder")
    assert client.post(f"/api/tasks/{holder['id']}/start", json={}).status_code == 200
    launched += 1
    before = read(client, task["id"])
    api = f"/api/tasks/{task['id']}"
    move_to = {"column": "next", "position": 0}

    ways = {
        "dispatch": dispatch(client, task["id"], "go"),
        "dispatch of a Workflow that isn't there": client.post(
            f"{api}/runs", json={"workflow_id": "none"}
        ),
        "run on track": client.post(f"{api}/track-run", json={}),
        "retry": retry_run(client, ended["id"]),
        "run children": client.post(
            f"{api}/run-children", json={"workflow_id": "go", "digest": "x"}
        ),
        "resolve a conflict": client.post(f"{api}/merge/resolve"),
        "start": client.post(f"{api}/start", json={}),
        "resume": client.post(f"{api}/resume", json={}),
        "claim": client.post(
            f"{api}/claim", headers={**AGENT, "X-Cdeck-Session": str(holder["id"])}
        ),
        "your move": client.post(f"{api}/move", json=move_to),
        "your move into Now": client.post(f"{api}/move", json={"column": "now", "position": 0}),
        "your move to Done": client.post(f"{api}/move", json={"column": "done", "position": 0}),
        "an Agent's move": client.post(f"{api}/move", json=move_to, headers=AGENT),
    }

    for way, response in ways.items():
        assert response.status_code == 409, (way, response.text)
        assert response.json()["reason"] == "task_in_intake", (way, response.text)
        assert "on first" in response.json()["message"], way
    assert read(client, task["id"]) == before
    assert [r["id"] for r in runs_of(client, task["id"])] == [ended["id"]]
    assert len(session_host.launches) == launched


def test_the_refusal_names_the_parent_task_to_take_on(client: TestClient, project: dict) -> None:
    top = make_task(client, project["id"], "top")
    middle = make_task(client, project["id"], "middle", parent_id=top["id"])
    bottom = make_task(client, project["id"], "bottom", parent_id=middle["id"])
    into_intake(client, top["id"])

    message = refused(client.post(f"/api/tasks/{bottom['id']}/start", json={}))

    assert f"Take T-{top['number']} on first" in message


def test_a_task_in_intake_gets_no_worktree(client: TestClient, project: dict, git: FakeGit) -> None:
    task = waiting(client, project)

    refused(client.post(f"/api/tasks/{task['id']}/start", json={}))

    assert read(client, task["id"])["worktree_path"] is None


def test_a_triggers_label_is_set_and_begins_no_run_then_or_later(
    client: TestClient, project: dict
) -> None:
    task = waiting(client, project)
    assert client.get(f"/api/tasks/{task['id']}/label-triggers").json() == []

    added = client.post(f"/api/tasks/{task['id']}/labels", json={"name": "go"})

    assert added.status_code == 200, added.text
    assert [label["name"] for label in added.json()["labels"]] == ["go"]
    assert runs_of(client, task["id"]) == []
    notes = client.get(f"/api/tasks/{task['id']}/trigger-notes").json()
    assert [n["reason"] for n in notes] == ["task_in_intake"]
    # As if it had been taken on since, and adding the Label again, which you have already.
    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        assert stored is not None
        stored.column = "later"
        db.add(stored)
        db.commit()
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "go"})
    client.app.state.runs.begin_all_triggered()
    assert runs_of(client, task["id"]) == []


def test_run_children_leaves_out_those_in_intake_and_says_so(
    client: TestClient, project: dict
) -> None:
    parent = make_task(client, project["id"], "parent")
    kids = [
        make_task(client, project["id"], name, parent_id=parent["id"]) for name in ("ready", "new")
    ]
    for kid in kids:
        client.post(f"/api/tasks/{kid['id']}/labels", json={"name": "ready-for-agent"})
    into_intake(client, kids[1]["id"])

    plan = client.get(f"/api/tasks/{parent['id']}/run-children").json()

    assert [c["task_id"] for c in plan["children"]] == [kids[0]["id"]]
    [left] = plan["left_out"]
    assert (left["task_id"], left["reason"]) == (kids[1]["id"], "task_in_intake")
    assert "Intake" in left["message"]
    into_intake(client, parent["id"])
    plan = client.get(f"/api/tasks/{parent['id']}/run-children").json()
    assert plan["refusal"]["reason"] == "task_in_intake"


def test_run_next_leaves_out_a_child_task_in_intake(client: TestClient, project: dict) -> None:
    parent = make_task(client, project["id"], "parent", column="next")
    child = make_task(client, project["id"], "child", parent_id=parent["id"])
    into_intake(client, child["id"])

    plan = client.get(f"/api/projects/{project['id']}/run-next").json()

    assert child["id"] not in [t["task_id"] for t in plan["tasks"]]


# --- Parent Tasks --------------------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, AGENT], ids=["you", "an-agent"])
def test_a_taken_on_task_is_not_put_under_a_parent_in_intake(
    client: TestClient, project: dict, headers: dict
) -> None:
    parent = waiting(client, project)
    under = create(client, project, parent_id=parent["id"], headers=AGENT).json()
    task = make_task(client, project["id"], "mine")

    for chosen in (parent, under):
        response = set_parent(client, task["id"], chosen["id"], headers=headers)
        message = refused(response, "parent_in_intake")
        assert f"Take T-{chosen['number']} on first" in message
    assert read(client, task["id"])["parent_id"] is None
    choices = client.get(f"/api/tasks/{task['id']}/parent-choices").json()
    assert {parent["id"], under["id"]}.isdisjoint(c["id"] for c in choices)


def test_under_a_parent_in_intake_you_are_refused_and_an_agents_task_waits_there(
    client: TestClient, project: dict
) -> None:
    parent = waiting(client, project)

    refused(create(client, project, parent_id=parent["id"]), "parent_in_intake")
    by_agent = create(client, project, parent_id=parent["id"], headers=AGENT)
    in_next = create(client, project, parent_id=parent["id"], column="next", headers=AGENT)

    for response in (by_agent, in_next):
        assert response.status_code == 201, response.text
        assert response.json()["column"] == "intake"
        assert response.json()["taken_on_at"] is None


def test_a_child_task_stays_in_intake_through_a_change_of_parent_and_a_deletion(
    client: TestClient, project: dict
) -> None:
    other = waiting(client, project, "other")
    parent = waiting(client, project, "parent")
    first, second = (
        create(client, project, parent_id=parent["id"], headers=AGENT).json() for _ in range(2)
    )

    taken_out = set_parent(client, first["id"], None, headers=AGENT).json()

    assert (taken_out["column"], taken_out["taken_on_at"]) == ("intake", None)
    assert client.delete(f"/api/tasks/{parent['id']}").status_code == 204
    released = read(client, second["id"])
    assert (released["column"], released["taken_on_at"]) == ("intake", None)
    positions = [read(client, t["id"])["position"] for t in (other, first, second)]
    assert positions == sorted(set(positions))  # each has its own place, the later below


@pytest.mark.parametrize("column", ["next", "later"])
def test_an_agent_does_not_take_a_task_an_agent_made_out_of_its_parent(
    client: TestClient, project: dict, column: str
) -> None:
    parent = make_task(client, project["id"], "parent", column=column)
    other = make_task(client, project["id"], "other")
    task = create(client, project, parent_id=parent["id"], headers=AGENT).json()

    response = set_parent(client, task["id"], None, headers=AGENT)

    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "agent_forbidden"
    assert response.json()["message"].startswith("An Agent may not ")
    assert read(client, task["id"])["parent_id"] == parent["id"]
    assert set_parent(client, task["id"], other["id"], headers=AGENT).status_code == 200
    taken_out = set_parent(client, task["id"], None)
    assert taken_out.status_code == 200, taken_out.text
    assert taken_out.json()["parent_id"] is None


def test_an_agent_takes_out_of_its_parent_what_stays_off_the_board_or_you_made(
    client: TestClient, project: dict
) -> None:
    held = waiting(client, project, "held")
    parent = make_task(client, project["id"], "parent")
    in_intake = create(client, project, parent_id=held["id"], headers=AGENT).json()
    mine = make_task(client, project["id"], "mine", parent_id=parent["id"])
    done = create(client, project, parent_id=parent["id"], headers=AGENT).json()
    assert client.post(f"/api/tasks/{done['id']}/finish", json={}).status_code == 200

    for task in (in_intake, mine, done):
        response = set_parent(client, task["id"], None, headers=AGENT)
        assert response.status_code == 200, response.text


@pytest.mark.parametrize("headers", [{}, AGENT], ids=["you", "an-agent"])
def test_a_task_with_an_open_taken_on_task_below_is_not_put_under_a_parent_in_intake(
    client: TestClient, project: dict, headers: dict
) -> None:
    held = waiting(client, project, "held")
    top = make_task(client, project["id"], "top")
    middle = make_task(client, project["id"], "middle", parent_id=top["id"])
    bottom = make_task(client, project["id"], "bottom", parent_id=middle["id"])
    moved(client, bottom["id"], "done")
    moved(client, middle["id"], "done")
    moved(client, top["id"], "done")
    moved(client, bottom["id"], "later")

    refused(set_parent(client, top["id"], held["id"], headers=headers), "parent_in_intake")

    assert read(client, top["id"])["parent_id"] is None
    choices = client.get(f"/api/tasks/{top['id']}/parent-choices").json()
    assert held["id"] not in [c["id"] for c in choices]
    # Nor with all of them in Done: taken on is enough.
    moved(client, bottom["id"], "done")
    refused(set_parent(client, top["id"], held["id"], headers=headers), "parent_in_intake")


@pytest.mark.parametrize("headers", [{}, AGENT], ids=["you", "an-agent"])
def test_a_taken_on_task_in_done_is_not_put_under_a_parent_in_intake(
    client: TestClient, project: dict, headers: dict
) -> None:
    held = waiting(client, project, "held")
    task = make_task(client, project["id"], "mine")
    moved(client, task["id"], "done")

    refused(set_parent(client, task["id"], held["id"], headers=headers), "parent_in_intake")

    assert read(client, task["id"])["parent_id"] is None
    choices = client.get(f"/api/tasks/{task['id']}/parent-choices").json()
    assert held["id"] not in [c["id"] for c in choices]


# --- A Child Task in Intake under a Parent Task that is not --------------------------------


def with_a_child_in_intake(client: TestClient, project: dict, **parent) -> tuple[dict, dict]:
    """A Parent Task on the board whose only Child Task is in Intake."""
    top = make_task(client, project["id"], "parent", **parent)
    child = make_task(client, project["id"], "child", parent_id=top["id"])
    into_intake(client, child["id"])
    return read(client, top["id"]), read(client, child["id"])


def test_a_child_in_intake_is_listed_under_its_parent_but_not_counted(
    client: TestClient, project: dict, cdeck_cli
) -> None:
    top, child = with_a_child_in_intake(client, project)

    assert [(c["id"], c["column"]) for c in top["children"]] == [(child["id"], "intake")]
    assert (top["child_progress"], top["inside"]) == (None, None)
    done = make_task(client, project["id"], "done one", parent_id=top["id"])
    moved(client, done["id"], "done")
    assert read(client, top["id"])["child_progress"] == {"done": 1, "total": 1}
    client.delete(f"/api/tasks/{done['id']}")
    shown = cdeck_cli("show", f"T-{top['number']}", "--project", project["name"])
    assert shown.code == 0, shown.err
    assert f"T-{child['number']}  intake" in shown.out


@pytest.mark.parametrize("headers", [{}, AGENT], ids=["you", "an-agent"])
def test_a_child_in_intake_does_not_hold_up_its_parents_finish(
    client: TestClient, project: dict, headers: dict
) -> None:
    top, child = with_a_child_in_intake(client, project)
    ready = client.get(f"/api/projects/{project['id']}/tasks?ready=true").json()
    assert top["id"] in [t["id"] for t in ready]

    finished = client.post(f"/api/tasks/{top['id']}/finish", json={}, headers=headers)

    assert finished.status_code == 200, finished.text
    child = read(client, child["id"])
    assert (child["column"], child["taken_on_at"]) == ("intake", None)
    assert child["id"] in [t["id"] for t in board(client, project["id"])["intake"]]
    taken = client.post(
        f"/api/tasks/{child['id']}/take-on",
        json={"approved": {"title": "child", "body": ""}, "triage": False},
    )
    assert taken.status_code == 202, taken.text
    for thread in [t for t in threading.enumerate() if t.name == "take-on"]:
        thread.join(20)
    assert child["id"] in [t["id"] for t in board(client, project["id"])["later"]]


def test_a_parent_with_only_children_in_intake_is_an_ordinary_task_to_run(
    client: TestClient, project: dict
) -> None:
    top, child = with_a_child_in_intake(client, project, column="next")

    run_next = client.get(f"/api/projects/{project['id']}/run-next").json()
    assert "parent_task" not in [o["reason"] for o in run_next["left_out"]]
    plan = client.get(f"/api/tasks/{top['id']}/run-children").json()
    assert (plan["refusal"]["reason"], plan["left_out"]) == ("nothing_to_run", [])


def test_run_children_names_a_child_in_intake_without_holding_a_merge_for_it(
    client: TestClient, project: dict
) -> None:
    updated(client, project["id"], github_repo=REPO, merge_without_you=True)
    top, child = with_a_child_in_intake(client, project)
    make_task(client, project["id"], "other", parent_id=top["id"])
    client.post(f"/api/tasks/{top['id']}/labels", json={"name": "ready-for-agent"})
    other = read(client, top["id"])["children"][1]["id"]
    client.post(f"/api/tasks/{other}/labels", json={"name": "ready-for-agent"})

    plan = client.get(f"/api/tasks/{top['id']}/run-children").json()

    assert [(o["task_id"], o["reason"]) for o in plan["left_out"]] == [
        (child["id"], "task_in_intake")
    ]
    assert plan["merge_unavailable"] is None


def test_a_parent_in_intake_still_counts_and_asks_about_its_children(
    client: TestClient, project: dict
) -> None:
    held = waiting(client, project, "held")
    create(client, project, parent_id=held["id"], headers=AGENT)

    assert read(client, held["id"])["child_progress"] == {"done": 0, "total": 1}
    refused(client.post(f"/api/tasks/{held['id']}/finish", json={}), "children_open")


# --- What an Agent keeps, and leaving Done -------------------------------------------------


def test_an_agent_keeps_reading_noting_labelling_editing_linking_and_finishing(
    client: TestClient, project: dict, cdeck_cli
) -> None:
    task = waiting(client, project)
    blocker = make_task(client, project["id"], "first")
    parent = waiting(client, project, "parent")
    api = f"/api/tasks/{task['id']}"

    for response in (
        client.get(api, headers=AGENT),
        client.post(f"{api}/notes", json={"text": "seen"}, headers=AGENT),
        client.post(f"{api}/labels", json={"name": "needs-info"}, headers=AGENT),
        client.patch(api, json={"body": "more"}, headers=AGENT),
        client.post(f"{api}/blockers", json={"blocker_id": blocker["id"]}, headers=AGENT),
        set_parent(client, task["id"], parent["id"], headers=AGENT),
    ):
        assert response.status_code in (200, 201), response.text
    shown = cdeck_cli("show", f"T-{task['number']}", "--project", project["name"])
    assert shown.code == 0, shown.err
    assert "Column: intake" in shown.out
    finished = client.post(f"{api}/finish", json={}, headers=AGENT)
    assert finished.status_code == 200, finished.text
    assert (finished.json()["column"], finished.json()["taken_on_at"]) == ("done", None)


def test_the_command_finds_a_task_in_intake_by_its_issue(
    client: TestClient, project: dict, github, git: FakeGit, tmp_path: Path, cdeck_cli
) -> None:
    updated(client, project["id"], github_repo=REPO)
    github.open_issue(REPO, 7, "Filed by a stranger")
    sync(client, project["id"])
    [task] = board(client, project["id"])["intake"]

    shown = cdeck_cli("show", "#7", "--project", project["name"])

    assert shown.code == 0, shown.err
    assert "Filed by a stranger" in shown.out


def test_a_turned_down_task_you_move_out_of_done_is_taken_on(
    client: TestClient, project: dict
) -> None:
    task = waiting(client, project)
    finished = client.post(f"/api/tasks/{task['id']}/finish", json={"wontfix": True})
    assert finished.json()["taken_on_at"] is None

    back = moved(client, task["id"], "later")

    assert back["taken_on_at"] is not None
    assert dispatch(client, task["id"], "go").status_code == 201
    assert get_run(client, runs_of(client, task["id"])[0]["id"])["state"] == "at_gate"
