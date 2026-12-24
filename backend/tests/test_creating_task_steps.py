"""A Task step that creates an approved list as Child Tasks of the Run's Task (ADR-0036)."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from sqlmodel import Session, select
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_gate_steps import answer
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow
from worktree_helpers import updated

from cdeck.board import tasks as board_tasks
from cdeck.workflows import run_blockers
from cdeck.workflows.created_tasks import CreatedTask
from cdeck.workflows.models import Run, Step

ITEMS = [
    {"title": "First piece", "body": "Do the first piece.\n\n- [ ] it works"},
    {"title": "Second piece", "body": "Do the second piece.", "blocked_by": 0},
    {"title": "Third piece", "body": "Do the third piece.", "blocked_by": [0, 1]},
]

FLOW = """\
version: 1
projects: [mine]
steps:
  - id: plan
    type: agent
    changes_files: false
    prompt: Plan it.
    output:
      type: object
      required: [subtasks]
      properties:
        subtasks: {{type: array}}
  - id: ok
    type: gate
    message: Create them
    answers: [go, no]
  - id: make
    type: task
    create: {{from: plan.subtasks{extra}}}
"""


BRANCHING = FLOW.replace(
    "  - id: make\n    type: task\n    create: {{from: plan.subtasks{extra}}}\n",
    "  - id: decided\n    type: condition\n    value: ok.answer\n    cases:\n      go:\n"
    "        - id: make\n          type: task\n          create: {{from: plan.subtasks{extra}}}\n"
    "    otherwise: []\n",
)


def creating(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    items: list | None = None,
    extra: str = "",
    flow: str = FLOW,
) -> tuple[dict, dict, dict]:
    """A Local Task and a Run of the creating Workflow, At its Gate with `items` planned.
    Returns the Project, the Task and the Run.
    """
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "the big one")
    write_workflow(workflows, "flow", flow.format(extra=extra))
    output = {"subtasks": ITEMS if items is None else items}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])
    run = dispatched(client, task["id"], "flow")
    at_gate = finished(client, run["id"], timeout=60)
    assert at_gate["state"] == "at_gate", at_gate
    return project, task, at_gate


def approve(client: TestClient, run: dict) -> dict:
    assert answer(client, run["id"], "go").status_code == 200
    return finished(client, run["id"])


def children_of(client: TestClient, task: dict) -> list[dict]:
    found = client.get(
        f"/api/projects/{task['project_id']}/tasks", params={"parent_id": task["id"]}
    )
    assert found.status_code == 200, found.text
    return found.json()


def test_the_items_become_child_tasks_of_the_runs_task_in_list_order(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude)

    done = approve(client, run)

    assert done["state"] == "completed"
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("plan", "succeeded"),
        ("ok", "succeeded"),
        ("make", "succeeded"),
    ]
    children = children_of(client, task)
    assert [c["title"] for c in children] == [i["title"] for i in ITEMS]
    assert [c["body"] for c in children] == [i["body"] for i in ITEMS]
    assert all(c["issue_number"] is None and c["parent_id"] == task["id"] for c in children)
    [make] = [s for s in done["steps"] if s["key"] == "make"]
    assert make["output"] == {
        "items": [
            {"index": i, "task_id": c["id"], "task_number": c["number"]}
            for i, c in enumerate(children)
        ]
    }
    assert all(c["column"] == "later" for c in children)


def test_every_blocker_an_item_names_becomes_a_blocker_of_the_task(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude)

    approve(client, run)

    first, second, third = children_of(client, task)
    ids = {c["title"]: c["id"] for c in (first, second, third)}
    blocked = {c["title"]: [b["id"] for b in c["blocked_by"]] for c in (first, second, third)}
    assert blocked == {
        "First piece": [],
        "Second piece": [ids["First piece"]],
        "Third piece": [ids["First piece"], ids["Second piece"]],
    }
    assert [c["blocked"] for c in (first, second, third)] == [False, True, True]


def test_the_labels_come_from_the_file_with_origin_cdeck_and_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(
        client, tmp_path, workflows, claude, extra=", add: [ready-for-agent, spec-child]"
    )

    done = approve(client, run)

    for child in children_of(client, task):
        assert {(x["name"], x["origin"], x["run_id"]) for x in child["labels"]} == {
            ("ready-for-agent", "cdeck", done["id"]),
            ("spec-child", "cdeck", done["id"]),
        }


@pytest.mark.parametrize("blocker", [2, 5, -1, "0", True, 1.5, {"a": 0}, [0, 2], [[0]], [1, 1.5]])
def test_a_blocked_by_that_is_not_valid_fails_the_step_before_anything_is_created(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, blocker: object
) -> None:
    items = [{"title": "A", "body": ""}, {"title": "B", "body": ""}, {"title": "C", "body": ""}]
    items[2]["blocked_by"] = blocker
    _, task, run = creating(client, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["state"] == "failed"
    assert done["steps"][-1]["failure_reason"] == "list_invalid"
    assert children_of(client, task) == []


def test_a_blocker_named_twice_is_one_blocker(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = [{"title": "A", "body": ""}, {"title": "B", "body": "", "blocked_by": [0, 0]}]
    _, task, run = creating(client, tmp_path, workflows, claude, items=items)

    approve(client, run)

    assert [len(c["blocked_by"]) for c in children_of(client, task)] == [0, 1]


def test_without_max_a_long_list_is_created_whole(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items: list[dict] = [{"title": f"Slice {n}", "body": ""} for n in range(25)]
    items[1]["blocked_by"] = 0
    items[20]["blocked_by"] = [3]
    _, task, run = creating(client, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["state"] == "completed", done
    children = children_of(client, task)
    assert [child["title"] for child in children] == [item["title"] for item in items]
    assert [b["id"] for b in children[1]["blocked_by"]] == [children[0]["id"]]
    assert [b["id"] for b in children[20]["blocked_by"]] == [children[3]["id"]]


def test_a_list_longer_than_max_fails_the_step_before_anything_is_created(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude, extra=", max: 2")

    done = approve(client, run)

    assert done["steps"][-1]["failure_reason"] == "list_too_long"
    assert children_of(client, task) == []


def test_an_item_without_a_title_fails_the_step_before_anything_is_created(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = [{"title": "A", "body": ""}, {"title": "  ", "body": "x"}]
    _, task, run = creating(client, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["steps"][-1]["failure_reason"] == "list_invalid"
    assert children_of(client, task) == []


def test_nothing_is_created_while_the_run_waits_at_the_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, _ = creating(client, tmp_path, workflows, claude)

    assert children_of(client, task) == []


def test_a_no_at_the_gate_creates_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude, flow=BRANCHING)
    assert answer(client, run["id"], "no").status_code == 200

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert children_of(client, task) == []


def test_a_failure_part_way_leaves_nothing_and_a_retry_creates_each_item_once(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude)
    real = board_tasks.add_task
    made: list[str] = []

    def failing_on_the_third(*args: object, **kwargs: object):
        if len(made) == 2:
            raise board_tasks.InvalidInput("column_unknown", "The board refused it.")
        made.append("x")
        return real(*args, **kwargs)

    monkeypatch.setattr(board_tasks, "add_task", failing_on_the_third)
    failed = approve(client, run)
    assert failed["state"] == "failed"
    assert failed["steps"][-1]["failure_reason"] == "column_unknown"
    assert children_of(client, task) == []
    with Session(client.app.state.engine) as db:
        assert db.exec(select(CreatedTask)).all() == []

    monkeypatch.setattr(board_tasks, "add_task", real)
    retried = client.post(
        f"/api/runs/{run['id']}/retry", json={"approved": approved_text("the big one")}
    )
    assert retried.status_code == 200, retried.text
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert [c["title"] for c in children_of(client, task)] == [i["title"] for i in ITEMS]


def test_a_step_carried_out_again_after_a_restart_creates_only_what_is_missing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude)
    done = approve(client, run)
    before = [c["id"] for c in children_of(client, task)]
    # A restart caught the step after it wrote and before it was saved as done; the Task of the
    # last item is gone with its row's Task.
    client.delete(f"/api/tasks/{before[-1]}")
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == done["id"], Step.key == "make")).one()
        step.state, step.finished_at, step.output = "running", None, None
        db.get(Run, done["id"]).state = "running"
        db.commit()

    again = finished(client, done["id"])

    assert again["state"] == "completed"
    now = children_of(client, task)
    assert [c["id"] for c in now[:2]] == before[:2]
    assert [c["title"] for c in now] == [i["title"] for i in ITEMS]
    assert [b["id"] for b in now[2]["blocked_by"]] == before[:2]
    with Session(client.app.state.engine) as db:
        rows = db.exec(select(CreatedTask).where(CreatedTask.run_id == done["id"])).all()
    assert sorted(r.position for r in rows) == [0, 1, 2]


def test_deleting_a_created_task_forgets_which_item_it_was(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = creating(client, tmp_path, workflows, claude)
    approve(client, run)
    first = children_of(client, task)[0]

    assert client.delete(f"/api/tasks/{first['id']}").status_code == 204

    with Session(client.app.state.engine) as db:
        assert {r.task_id for r in db.exec(select(CreatedTask)).all()}.isdisjoint({first["id"]})


def test_a_creating_task_step_is_refused_with_a_note_or_labels_beside_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    for extra in ("note: hi", "add: [x]", "remove: [x]"):
        write_workflow(
            workflows,
            "flow",
            HEAD + PLAN + GATE + f"  - id: make\n    type: task\n    {extra}\n"
            "    create: {from: plan.items}\n",
        )
        [entry] = listed(client, task["id"])
        assert entry["usable"] is False, extra


def test_a_creating_task_step_a_list_can_reach_without_a_gate_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    text = HEAD + PLAN + CREATE
    write_workflow(workflows, "flow", text)

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "no Gate in between" in entry["unusable_reason"]


def test_a_creating_task_step_after_a_gate_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", HEAD + PLAN + GATE + CREATE)

    [entry] = listed(client, task["id"])

    assert entry["unusable_reason"] is None


# --- A Delegate step on Child Tasks ----------------------------------------------------------

DELEGATING = (
    FLOW
    + """\
  - id: hand
    type: delegate
    tasks: make
    workflow: child
    approved_by: ok
"""
)
CHILD = """\
version: 1
projects: [mine]
name: Child flow
steps:
  - id: build
    type: agent
    prompt: |
      Build "{{ task.title }}".

      {{ task }}
    output:
      type: object
      required: [summary]
      properties:
        summary: {type: string}
"""


def delegating(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, items: list, git: FakeGit
) -> tuple[dict, dict]:
    git.make_repository(tmp_path)
    git.commits_on_add = True
    project = make_project(client, tmp_path, "mine")
    updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "the big one")
    write_workflow(workflows, "child", CHILD)
    write_workflow(workflows, "flow", DELEGATING.format(extra=""))
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result({"summary": "built"})]}
    planned = stand_in_claude.result({"subtasks": items})
    stand_in_claude.script(
        claude, sequence=[{"lines": [stand_in_claude.init(), planned]}, built, built, built]
    )
    run = dispatched(client, task["id"], "flow")
    at_gate = finished(client, run["id"], timeout=60)
    assert at_gate["state"] == "at_gate", at_gate
    return task, at_gate


def test_the_gate_says_the_child_tasks_it_will_create(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, git: FakeGit
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, ITEMS[:2], git)

    effects = get_run(client, run["id"])["gate"]["effects"]

    assert [e["effect"] for e in effects if e["answer"] == "go"][0].startswith(
        "Creates 2 Child Tasks and begins a Child Run of Child flow on each"
    )


def test_a_delegate_step_begins_a_child_run_on_each_child_task_as_approved(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, git: FakeGit
) -> None:
    task, run = delegating(client, tmp_path, workflows, claude, ITEMS[:2], git)

    parent = approve(client, run)

    assert parent["state"] == "completed"
    children = [get_run(client, c["run_id"]) for c in get_run(client, run["id"])["children"]]
    made = children_of(client, task)
    assert [c["task_id"] for c in children] == [t["id"] for t in made]
    assert [c["task_title"] for c in children] == ["First piece", "Second piece"]
    assert [c["issue_number"] for c in children] == [None, None]
    with Session(client.app.state.engine) as db:
        held = [db.get(Run, c["id"]) for c in children]
    assert [r.task_body for r in held] == [ITEMS[0]["body"], ITEMS[1]["body"]]
    assert held[1].blocked_by_run_id == children[0]["id"]
    assert children[0]["approval"]["answer"] == "go"


def test_a_delegate_step_begins_a_child_run_on_an_item_with_several_blockers(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, git: FakeGit
) -> None:
    task, run = delegating(client, tmp_path, workflows, claude, ITEMS, git)

    parent = approve(client, run)

    assert parent["state"] == "completed"
    runs = [get_run(client, c["run_id"]) for c in parent["children"]]
    assert [r["task_title"] for r in runs] == ["First piece", "Second piece", "Third piece"]
    with Session(client.app.state.engine) as db:
        assert run_blockers.blockers_of(db, db.get(Run, runs[2]["id"])) == [
            runs[0]["id"],
            runs[1]["id"],
        ]
    assert len(children_of(client, task)) == 3


def test_the_gate_does_not_warn_of_an_item_with_several_blockers(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, git: FakeGit
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, ITEMS, git)

    effects = get_run(client, run["id"])["gate"]["effects"]

    [go] = [e["effect"] for e in effects if e["answer"] == "go"]
    assert go.startswith("Creates 3 Child Tasks and begins a Child Run of Child flow on each")
    assert "fails the Delegate step" not in go
    assert "2 build on an earlier one" in go
