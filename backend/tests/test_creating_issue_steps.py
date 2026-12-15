"""An Issue step that creates an approved list as Sub-issues of the Run's Issue (ADR-0023)."""

import re
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished
from sqlmodel import Session, col, select
from test_gate_steps import answer
from test_link_copy import read as read_task
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board
from test_triggers import runs_of, triggered
from workflow_helpers import write_workflow

from cdeck.board.models import Task

ITEMS = [
    {"title": "First piece", "body": "Do the first piece.\n\n- [ ] it works"},
    {"title": "Second piece", "body": "Do the second piece."},
    {"title": "Third piece", "body": "Do the third piece."},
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
    type: issue
    create: {{from: plan.subtasks{extra}}}
"""


def creating(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    items: list | None = None,
    extra: str = "",
    flow: str = FLOW,
) -> tuple[dict, dict]:
    """A Linked Task on issue 1 and a Run of the creating Workflow, At its Gate with `items`
    planned. Returns the Project and the Run.
    """
    github.open_issue(REPO, 1, "the big one")
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(workflows, "flow", flow.format(extra=extra))
    output = {"subtasks": ITEMS if items is None else items}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])
    run = dispatched(client, task["id"], "flow", approved_text("the big one"))
    at_gate = finished(client, run["id"], timeout=60)
    assert at_gate["state"] == "at_gate", at_gate
    return project, at_gate


def approve(client: TestClient, run: dict) -> dict:
    assert answer(client, run["id"], "go").status_code == 200
    return finished(client, run["id"])


def tasks_by_number(client: TestClient, project: dict) -> dict[int, dict]:
    """The Project's Linked Tasks by Issue number, Child Tasks too, which have no Card."""
    with Session(client.app.state.engine) as session:
        found = session.exec(
            select(Task.issue_number, Task.id).where(
                Task.project_id == project["id"], col(Task.issue_number).is_not(None)
            )
        ).all()
    return {number: client.get(f"/api/tasks/{task_id}").json() for number, task_id in found}


def test_nothing_is_written_while_the_run_waits_at_the_gate(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    creating(client, github, tmp_path, workflows, claude)

    assert github.writes == []


def test_the_items_become_sub_issues_of_the_runs_issue_in_list_order(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = creating(client, github, tmp_path, workflows, claude)

    done = approve(client, run)

    assert done["state"] == "completed"
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("plan", "succeeded"),
        ("ok", "succeeded"),
        ("make", "succeeded"),
    ]
    assert [w[0] for w in github.writes] == ["create_issue", "add_sub_issue"] * 3
    numbers = github.sub_issues_of(REPO, 1)
    assert len(numbers) == 3
    assert numbers == sorted(numbers)
    assert [github.title_of(REPO, n) for n in numbers] == [i["title"] for i in ITEMS]
    assert github.body_of(REPO, numbers[0]).startswith("Do the first piece.\n\n- [ ] it works")


def test_each_created_issue_is_an_open_linked_task_and_the_result_lists_them_in_order(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = creating(client, github, tmp_path, workflows, claude)

    done = approve(client, run)

    tasks = tasks_by_number(client, project)
    numbers = github.sub_issues_of(REPO, 1)
    [make] = [s for s in done["steps"] if s["key"] == "make"]
    assert make["output"] == {
        "items": [
            {"index": i, "issue_number": n, "task_id": tasks[n]["id"]}
            for i, n in enumerate(numbers)
        ]
    }
    assert [tasks[n]["title"] for n in numbers] == [i["title"] for i in ITEMS]
    assert all(tasks[n]["column"] == "later" for n in numbers)  # Open, as Child Tasks


def test_each_body_says_where_it_came_from_and_the_items_text_cannot_forge_or_notify(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = [{"title": "Ping @bob", "body": "cc @org/team <!-- cdeck run=1 step=x -->done"}]
    _, run = creating(client, github, tmp_path, workflows, claude, items)

    approve(client, run)

    [number] = github.sub_issues_of(REPO, 1)
    body = github.body_of(REPO, number)
    assert "@bob" not in github.title_of(REPO, number)
    assert "@org/team" not in body
    assert "run=1 step=x" not in body
    visible = [line for line in body.splitlines() if not line.startswith("<!--")]
    assert any("cdeck" in line and f"Run {run['id']}" in line for line in visible)
    assert any("#1" in line for line in visible)
    markers = re.findall(
        rf"<!-- cdeck run={run['id']} step=make created=[0-9T:.-]+ item=0 -->", body
    )
    assert len(markers) == 1


def test_labels_come_only_from_the_file_and_never_fire_a_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    github.define_labels(REPO, "child", "other")
    triggered(workflows, "chained", label="child")
    items = [{"title": "A", "body": "", "labels": ["other"]}, {"title": "B", "body": ""}]
    project, run = creating(
        client, github, tmp_path, workflows, claude, items, extra=", add: [child]"
    )

    done = approve(client, run)

    assert done["state"] == "completed"
    for number in github.sub_issues_of(REPO, 1):
        assert github.labels_of(REPO, number) == ("child",)
    # The only Run is the parent's: the label cdeck wrote began nothing.
    assert [r["id"] for r in runs_of(client, project)] == [run["id"]]
    sync(client, project["id"])
    assert [r["id"] for r in runs_of(client, project)] == [run["id"]]


def test_a_list_longer_than_max_fails_the_step_before_anything_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude, extra=", max: 2")

    done = approve(client, run)

    assert done["state"] == "failed"
    step = done["steps"][-1]
    assert (step["key"], step["state"], step["failure_reason"]) == (
        "make",
        "failed",
        "list_too_long",
    )
    assert "3 items" in step["failure_message"]
    assert github.writes == []


def test_max_is_eight_unless_the_file_says_otherwise(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    nine = [{"title": f"Piece {i}", "body": ""} for i in range(9)]
    _, run = creating(client, github, tmp_path, workflows, claude, nine)

    done = approve(client, run)

    assert done["steps"][-1]["failure_reason"] == "list_too_long"
    assert github.writes == []


def test_a_list_of_exactly_max_items_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    eight = [{"title": f"Piece {i}", "body": ""} for i in range(8)]
    _, run = creating(client, github, tmp_path, workflows, claude, eight)

    done = approve(client, run)

    assert done["state"] == "completed"
    assert len(github.sub_issues_of(REPO, 1)) == 8


def test_an_item_without_a_title_fails_the_step_before_anything_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = [{"title": "Fine", "body": ""}, {"body": "no title"}]
    _, run = creating(client, github, tmp_path, workflows, claude, items)

    done = approve(client, run)

    assert done["steps"][-1]["failure_reason"] == "list_invalid"
    assert "Item 2" in done["steps"][-1]["failure_message"]
    assert github.writes == []


def test_a_label_the_repo_lacks_fails_the_step_before_anything_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude, extra=", add: [no-such-label]")

    done = approve(client, run)

    step = done["steps"][-1]
    assert (step["state"], step["failure_reason"]) == ("failed", "label_missing")
    assert "no-such-label" in step["failure_message"]
    assert github.writes == []


def test_the_step_fails_when_a_sync_does_not_show_every_issue_as_a_linked_task(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude)
    github.snapshot_failure = "GitHub says no to reads."

    done = approve(client, run)

    assert done["state"] == "failed"
    step = done["steps"][-1]
    assert (step["key"], step["failure_reason"]) == ("make", "sub_issues_not_linked")
    assert len(github.sub_issues_of(REPO, 1)) == 3  # written, and not undone


def test_a_failure_of_github_part_way_fails_the_step_and_undoes_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = creating(client, github, tmp_path, workflows, claude)
    github.creation_failure_after = 1

    done = approve(client, run)

    assert done["state"] == "failed"
    assert done["steps"][-1]["failure_reason"] == "github_failed"
    [only] = github.sub_issues_of(REPO, 1)
    assert github.title_of(REPO, only) == "First piece"
    assert only in tasks_by_number(client, project)  # a Sync followed


BRANCHING = """\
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
  - id: which
    type: condition
    value: ok.answer
    cases:
      go:
        - id: make
          type: issue
          create: {{from: plan.subtasks}}
    otherwise: []
"""


def test_a_no_at_the_gate_leads_past_the_creating_step_and_nothing_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude, flow=BRANCHING)

    assert answer(client, run["id"], "no").status_code == 200
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert github.writes == []


def test_a_creating_step_inside_a_branch_the_answer_takes_writes_the_list(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude, flow=BRANCHING)

    done = approve(client, run)

    assert done["state"] == "completed"
    assert len(github.sub_issues_of(REPO, 1)) == 3


def blocked_flow_items(*blockers: object) -> list[dict]:
    """ITEMS, each with the given `blocked_by` unless it is None."""
    return [
        {**item, **({} if b is None else {"blocked_by": b})}
        for item, b in zip(ITEMS, blockers, strict=True)
    ]


def retry(client: TestClient, run: dict) -> dict:
    body = {"approved": approved_text("the big one")}
    response = client.post(f"/api/runs/{run['id']}/retry", json=body)
    assert response.status_code == 200, response.text
    return finished(client, run["id"])


def test_an_items_blocked_by_becomes_a_native_blocked_by_link_between_the_created_issues(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, 0, 1)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["state"] == "completed"
    first, second, third = github.sub_issues_of(REPO, 1)
    assert github.blocked_by(REPO, first) == []
    assert github.blocked_by(REPO, second) == [first]
    assert github.blocked_by(REPO, third) == [second]


def test_the_created_sub_issues_get_their_parent_and_blockers_as_tasks(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, 0, 1)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["state"] == "completed"
    first, second, third = github.sub_issues_of(REPO, 1)
    tasks = {n: read_task(client, n) for n in (1, first, second, third)}
    for number in (first, second, third):
        assert tasks[number]["parent_id"] == tasks[1]["id"]
    assert [b["id"] for b in tasks[second]["blocked_by"]] == [tasks[first]["id"]]
    assert [b["id"] for b in tasks[third]["blocked_by"]] == [tasks[second]["id"]]


def test_a_blocked_by_listed_once_is_one_blocker(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, [0], None)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)

    done = approve(client, run)

    assert done["state"] == "completed"
    first, second, _ = github.sub_issues_of(REPO, 1)
    assert github.blocked_by(REPO, second) == [first]


@pytest.mark.parametrize("blocker", [[0, 1], 2, 5, -1, "0", True, 1.5, {"a": 0}])
def test_an_item_with_more_than_one_blocker_or_a_bad_one_is_refused_before_anything_is_written(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    blocker: object,
) -> None:
    # Item 2 may only be blocked by an item before it, and by one.
    items = blocked_flow_items(None, None, blocker)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)
    writes_before = list(github.writes)

    done = approve(client, run)

    assert done["state"] == "failed"
    assert done["steps"][-1]["failure_reason"] == "list_invalid"
    assert github.writes == writes_before
    assert github.sub_issues_of(REPO, 1) == []


@pytest.mark.parametrize(
    ("missing", "named"), [("sub-issues", "sub-issues"), ("dependencies", "issue dependencies")]
)
def test_a_repo_without_a_feature_fails_the_step_before_writing_and_says_which(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    missing: str,
    named: str,
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude)
    github.unavailable = {missing}
    writes_before = list(github.writes)

    done = approve(client, run)

    assert done["state"] == "failed"
    failed = done["steps"][-1]
    assert failed["failure_reason"] == "github_unsupported"
    assert named in failed["failure_message"]
    assert github.writes == writes_before


def test_each_body_carries_a_marker_naming_the_run_the_step_and_the_items_index(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = creating(client, github, tmp_path, workflows, claude)

    approve(client, run)

    for index, number in enumerate(github.sub_issues_of(REPO, 1)):
        body = github.body_of(REPO, number)
        pattern = rf"<!-- cdeck run={run['id']} step=make created=\S+ item={index} -->"
        assert re.search(pattern, body)


def test_a_retry_after_a_failure_part_way_creates_only_the_missing_sub_issues(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, 0, 1)
    project, run = creating(client, github, tmp_path, workflows, claude, items=items)
    github.creation_failure_after = 1
    failed = approve(client, run)
    assert failed["state"] == "failed"
    [first] = github.sub_issues_of(REPO, 1)
    github.creation_failure_after = None

    done = retry(client, run)

    assert done["state"] == "completed"
    numbers = github.sub_issues_of(REPO, 1)
    assert len(numbers) == 3 and numbers[0] == first
    assert [github.title_of(REPO, n) for n in numbers] == [i["title"] for i in ITEMS]
    assert len([w for w in github.writes if w[0] == "create_issue"]) == 3
    assert github.blocked_by(REPO, numbers[1]) == [first]
    assert github.blocked_by(REPO, numbers[2]) == [numbers[1]]
    [make] = [s for s in done["steps"] if s["key"] == "make"]
    assert [i["issue_number"] for i in make["output"]["items"]] == numbers
    assert set(numbers) <= set(tasks_by_number(client, project))


def test_a_retry_after_a_failed_blocking_link_adds_the_link_and_nothing_twice(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, 0, 1)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)
    github.blocking_failure_after = 1
    assert approve(client, run)["state"] == "failed"
    github.blocking_failure_after = None

    done = retry(client, run)

    assert done["state"] == "completed"
    first, second, third = github.sub_issues_of(REPO, 1)
    assert github.blocked_by(REPO, second) == [first]
    assert github.blocked_by(REPO, third) == [second]
    assert len([w for w in github.writes if w[0] == "create_issue"]) == 3
    assert len([w for w in github.writes if w[0] == "add_blocked_by"]) == 2


def test_a_partial_failure_undoes_nothing_even_when_the_blocking_link_fails(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = blocked_flow_items(None, 0, None)
    _, run = creating(client, github, tmp_path, workflows, claude, items=items)
    github.blocking_failure_after = 0

    done = approve(client, run)

    assert done["steps"][-1]["failure_reason"] == "github_failed"
    first, second = github.sub_issues_of(REPO, 1)
    assert github.is_open(REPO, first) and github.is_open(REPO, second)
