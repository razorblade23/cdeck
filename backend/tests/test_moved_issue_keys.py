"""An Issue step only comments (ADR-0036): a file whose Issue step still adds or removes labels or
creates is refused with the Task step that replaces it, a Run that began with such a file fails at
that step, and Runs that ended long ago still open.
"""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatched, finished, get_run
from sqlmodel import Session, select
from test_creating_task_validation import GATE, HEAD, PLAN
from test_gate_steps import answer
from test_projects import make_project
from test_sync import REPO
from test_tasks import board, make_task
from workflow_helpers import listed, write_workflow

from cdeck.workflows.models import Run, Step


def entry_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    return entry


@pytest.mark.parametrize(
    ("step", "named", "replacement"),
    [
        ("{id: a, type: issue, add: [bug]}", "`add`", "type: task\n    add: [bug]"),
        ("{id: a, type: issue, remove: [x]}", "`remove`", "type: task\n    remove: [x]"),
        (
            "{id: a, type: issue, add: [y], remove: [x]}",
            "`add`, `remove`",
            "type: task\n    add: [y]\n    remove: [x]",
        ),
        (
            "{id: a, type: issue, create: {from: plan.items, add: [c], max: 3}}",
            "`create`",
            "type: task\n    create:\n      from: plan.items\n      add: [c]\n      max: 3",
        ),
    ],
)
def test_an_issue_step_that_labels_or_creates_is_refused_with_the_task_step_to_write(
    client: TestClient, tmp_path: Path, workflows: Path, step: str, named: str, replacement: str
) -> None:
    text = HEAD + PLAN + GATE + f"  - {step}\n"

    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    reason = entry["unusable_reason"]
    assert named in reason
    assert "Replace it with:" in reason
    assert f"  - id: a\n    {replacement}" in reason
    assert "only comments" in reason


def test_an_issue_step_that_also_comments_keeps_its_comment_as_a_step_of_its_own(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "  - {id: a, type: issue, add: [bug], comment: Thanks}\n"

    reason = entry_of(client, tmp_path, workflows, text)["unusable_reason"]

    assert "  - id: a\n    type: task\n    add: [bug]" in reason
    assert "  - id: a-comment\n    type: issue\n    comment: Thanks" in reason


def test_every_stale_issue_step_of_the_file_is_explained_at_once(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "  - {id: a, type: issue, add: [bug]}\n"
        + "  - {id: b, type: issue, remove: [x], comment: Hi}\n"
        + "  - {id: c, type: issue, comment: Fine}\n"
    )

    reason = entry_of(client, tmp_path, workflows, text)["unusable_reason"]

    assert reason.count("An Issue step only comments") == 1
    assert "Step 'a' is an Issue step with `add`" in reason
    assert "Step 'b' is an Issue step with `remove`" in reason
    assert "b-comment" in reason
    assert "Step 'c'" not in reason


def test_the_error_names_the_step_inside_a_condition_and_where_it_is(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(
        workflows,
        "flow",
        HEAD
        + PLAN.replace("note: {type: string}", "kind: {type: string, enum: [go]}").replace(
            "required: [items, note]", "required: [items, kind]"
        )
        + "  - id: which\n    type: condition\n    value: plan.kind\n    cases:\n"
        + "      go:\n        - {id: deep, type: issue, add: [bug]}\n    otherwise: []\n",
    )

    checked = client.post(
        "/api/workflow-files/flow/validate",
        json={"text": (workflows / "flow.yaml").read_text()},
    )

    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert "Step 'deep'" in body["error"]
    assert body["location"] == {"step": [1, 0, 0], "field": ["add"]}
    assert project


def test_a_task_step_in_its_place_is_valid_and_so_is_a_comment_only_issue_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + PLAN
        + GATE
        + "  - {id: a, type: task, create: {from: plan.items, add: [c]}}\n"
        + "  - {id: a-comment, type: issue, comment: Thanks}\n"
    )

    entry = entry_of(client, tmp_path, workflows, text)

    assert "Task step" not in (entry["unusable_reason"] or "")
    assert "only comments" not in (entry["unusable_reason"] or "")


OLD = """\
version: 1
projects: [mine]
steps:
  - id: wait
    type: gate
    message: Go on?
    answers: [go]
  - id: relabel
    type: issue
    add: [needs-info]
    remove: [triage]
    comment: "Need more."
"""


def test_a_run_of_an_old_file_fails_at_the_old_step_with_the_explanation_and_writes_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1", labels=("triage",))
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(
        workflows, "flow", OLD.replace("    add: [needs-info]\n    remove: [triage]\n", "")
    )
    run = dispatched(client, task["id"], "flow", approved_text("issue 1"))
    assert finished(client, run["id"])["state"] == "at_gate"
    # The file was valid when the Run began; this is the copy it holds, from before the upgrade.
    with Session(client.app.state.engine) as db:
        held = db.get(Run, run["id"])
        assert held is not None
        held.workflow = {**held.workflow, "steps": _old_steps()}
        db.add(held)
        db.commit()

    assert answer(client, run["id"], "go").status_code == 200
    done = finished(client, run["id"])

    assert done["state"] == "failed"
    failed = done["steps"][-1]
    assert (failed["key"], failed["failure_reason"]) == ("relabel", "issue_step_moved")
    assert "`add`, `remove`" in failed["failure_message"]
    assert (
        "  - id: relabel\n    type: task\n    add: [needs-info]\n    remove: [triage]"
        in (failed["failure_message"])
    )
    assert github.writes == []
    assert github.labels_of(REPO, 1) == ("triage",)
    # Its page and record still open.
    assert get_run(client, run["id"])["state"] == "failed"
    assert client.get(f"/api/projects/{project['id']}/run-summaries").status_code == 200


def _old_steps() -> list[dict]:
    return [
        {"id": "wait", "type": "gate", "message": "Go on?", "answers": ["go"]},
        {
            "id": "relabel",
            "type": "issue",
            "add": ["needs-info"],
            "remove": ["triage"],
            "comment": "Need more.",
        },
    ]


def test_a_run_that_ended_with_a_creating_issue_step_still_renders_its_items(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "the big one")
    steps = [
        {"id": "make", "type": "issue", "create": {"from": "plan.items", "add": ["child"]}},
        {
            "id": "hand",
            "type": "delegate",
            "tasks": "make",
            "workflow": "child",
            "approved_by": "ok",
        },
    ]
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task["id"],
            workflow_id="old",
            workflow_name="old",
            workflow={"version": 1, "projects": ["mine"], "steps": steps},
            state="completed",
            task_title="the big one",
            issue_number=1,
            issue_url="https://github.com/octo/alpha/issues/1",
            issue_edit_note="The Issue was edited after cdeck wrote it.",
        )
        db.add(run)
        db.flush()
        items = {"items": [{"index": 0, "issue_number": 5, "task_id": task["id"]}]}
        db.add(
            Step(
                run_id=run.id, key="make", position=0, type="issue", state="succeeded", output=items
            )
        )
        db.add(Step(run_id=run.id, key="hand", position=1, type="delegate", state="succeeded"))
        db.commit()
        run_id = run.id
        assert db.exec(select(Run).where(Run.id == run_id)).one()

    shown = get_run(client, run_id)

    assert [s["key"] for s in shown["steps"]] == ["make", "hand"]
    assert shown["steps"][0]["output"] == {
        "items": [{**items["items"][0], "task_number": task["number"]}]
    }
    assert shown["issue_edit_note"] == "The Issue was edited after cdeck wrote it."
    assert client.get(f"/api/projects/{project['id']}/run-summaries").status_code == 200
    assert client.get(f"/api/tasks/{task['id']}/runs").status_code == 200
