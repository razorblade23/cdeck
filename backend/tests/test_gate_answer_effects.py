"""What each Answer at a Gate will do: a Gate's `answers` as names or `{answer, does}` objects,
and the effect `GET /api/runs/{id}` reports for each (#448).
"""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run
from test_delegate_steps import children_commit, delegating  # noqa: F401
from test_projects import make_project
from test_run_notifications import sent
from test_tasks import make_task
from test_track_gate import answer, held
from test_track_handover import triaging
from test_web_push import register
from test_workflow_files import validate
from workflow_helpers import write_workflow

FLOW = """\
version: 1
projects: [mine]
steps:
  - id: ask
    type: gate
    message: "Post it?"
    answers:
      - go
      - {answer: no, does: "Nothing is written."}
      - {answer: later}
  - id: which
    type: condition
    value: ask.answer
    cases:
      go:
        - {id: say_go, type: notify, message: "Going: {{ ask.answer }}"}
      no: []
    otherwise: []
"""


def gate_of(client: TestClient, tmp_path: Path, workflows: Path, text: str = FLOW) -> dict:
    register(client)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"], "Fix it")
    run = dispatched(client, task["id"], "flow")
    assert run["state"] == "at_gate", run
    return run


def effects(run: dict) -> dict[str, str | None]:
    return {e["answer"]: e["effect"] for e in run["gate"]["effects"]}


@pytest.fixture
def web(client: TestClient, tmp_path: Path) -> dict:
    return make_project(client, tmp_path, "web")


def file_with(answers: str) -> str:
    return (
        "version: 1\nprojects: [web]\nsteps:\n"
        f"  - {{id: g, type: gate, message: Sure, answers: {answers}}}\n"
    )


@pytest.mark.parametrize(
    "answers",
    ["[go, {answer: no, does: Leaves it}]", "[{answer: go}]", "[{answer: go, does: ''}]"],
)
def test_answers_may_be_names_or_objects_with_an_optional_does(
    client: TestClient, workflows: Path, web: dict, answers: str
) -> None:
    write_workflow(workflows, "triage", file_with("[go]"))
    assert validate(client, "triage", file_with(answers)) is None


@pytest.mark.parametrize(
    "answers",
    [
        "[go, {answer: go, does: Again}]",  # a duplicate by name
        "[{answer: go}, {answer: go}]",
        "[go, go]",
        "[{answer: ''}]",  # an empty name
        "[{does: Leaves it}]",  # no name
        "[{answer: go, does: 3}]",  # `does` is text
        "[{answer: go, doing: x}]",  # nothing else
    ],
)
def test_an_empty_name_or_a_duplicate_by_name_is_refused(
    client: TestClient, workflows: Path, web: dict, answers: str
) -> None:
    write_workflow(workflows, "triage", file_with("[go]"))
    assert validate(client, "triage", file_with(answers))


def test_a_condition_case_must_be_a_name_of_the_gate_with_objects_too(
    client: TestClient, workflows: Path, web: dict
) -> None:
    flow = file_with("[go, {answer: no, does: x}]") + (
        "  - id: c\n    type: condition\n    value: g.answer\n    cases:\n"
        "      CASE: []\n    otherwise: []\n"
    )
    write_workflow(workflows, "triage", file_with("[go]"))
    assert validate(client, "triage", flow.replace("CASE", "no")) is None
    assert validate(client, "triage", flow.replace("CASE", "maybe"))


def test_the_gate_lists_the_names_and_the_answer_check_and_reference_use_them(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    run = gate_of(client, tmp_path, workflows)
    sent(push_sender)

    assert run["gate"]["answers"] == ["go", "no", "later"]
    refused = client.post(f"/api/runs/{run['id']}/answer", json={"answer": "Nothing is written."})
    assert refused.status_code == 422
    assert client.post(f"/api/runs/{run['id']}/answer", json={"answer": "go"}).status_code == 200
    done = get_run(client, run["id"])
    assert done["steps"][0]["output"] == {"answer": "go", "note": ""}
    assert done["steps"][1]["branch"] == "go"
    assert sent(push_sender, 2)[1]["text"] == "Going: go"


def test_each_answer_reports_its_does_or_none(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    run = gate_of(client, tmp_path, workflows)

    assert run["gate"]["effects"] == [
        {"answer": "go", "effect": None},
        {"answer": "no", "effect": "Nothing is written."},
        {"answer": "later", "effect": None},
    ]


def test_the_gate_carries_the_track_the_workflow_and_its_gate_count(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    run = gate_of(client, tmp_path, workflows)

    assert run["gate"]["track"] is None
    assert run["gate"]["workflow_name"] == run["workflow_name"]
    assert run["gate"]["workflow_gate_count"] == 1


@pytest.mark.usefixtures("children_commit")
def test_at_a_delegates_gate_the_effect_is_derived_for_the_answer_that_goes_on(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    flow = """\
  - id: decided
    type: condition
    value: ok.answer
    cases:
      go:
        - {id: make, type: issue, create: {from: plan.subtasks}}
        - {id: hand, type: delegate, tasks: make, workflow: child, approved_by: ok}
    otherwise: []
"""
    items = [
        {"title": "A", "body": "a"},
        {"title": "B", "body": "b", "blocked_by": 0},
        {"title": "C", "body": "c", "blocked_by": 1},
    ]
    import test_delegate_steps as base

    original = base.PARENT
    head, _, _ = original.partition("  - id: make")
    base.PARENT = head + flow
    try:
        _, run = delegating(client, github, tmp_path, workflows, claude, plan=items)
    finally:
        base.PARENT = original

    by_answer = effects(run)
    assert by_answer["go"] == (
        "Creates 3 Sub-issues and begins a Child Run of Child flow on each, one at a time. "
        "2 build on an earlier one, as a stack."
    )
    assert by_answer["no"] is None


@pytest.mark.usefixtures("children_commit")
def test_a_delegates_gate_without_a_condition_gives_every_answer_the_effect(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude)

    expected = (
        "Creates 3 Sub-issues and begins a Child Run of Child flow on each, one at a time. "
        "None build on an earlier one."
    )
    assert effects(run) == {"go": expected, "no": expected}


def test_the_track_gate_derives_the_old_and_new_track_and_the_workflow(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert effects(run) == {
        "go": "Changes the Track from trivial to large and begins a Run of the Workflow large.",
        "no": "Leaves the Track at trivial and ends the Run.",
    }
    assert run["gate"]["track"] == "trivial"
    assert answer(client, run["id"], "no").status_code == 200
