"""What each Answer at a Gate will do: a Gate's `answers` as names or `{answer, does}` objects,
and the effect `GET /api/runs/{id}` reports for each (#448).
"""

from pathlib import Path

import pytest
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run
from test_delegate_steps import PARENT, children_commit, delegating  # noqa: F401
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
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    flow = """\
  - id: decided
    type: condition
    value: ok.answer
    cases:
      go:
        - {id: make, type: task, create: {from: plan.subtasks}}
        - {id: hand, type: delegate, tasks: make, workflow: child, approved_by: ok}
    otherwise: []
"""
    items = [
        {"title": "A", "body": "a"},
        {"title": "B", "body": "b", "blocked_by": 0},
        {"title": "C", "body": "c", "blocked_by": 1},
    ]
    head, _, _ = PARENT.partition("  - id: make")
    _, run = delegating(client, tmp_path, workflows, claude, plan=items, parent=head + flow)

    by_answer = effects(run)
    assert by_answer["go"] == (
        "Creates 3 Child Tasks and begins a Child Run of Child flow on each, one at a time. "
        "2 build on an earlier one, as a stack."
    )
    assert by_answer["no"] is None


@pytest.mark.usefixtures("children_commit")
def test_a_delegates_gate_without_a_condition_gives_every_answer_the_effect(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude)

    expected = (
        "Creates 3 Child Tasks and begins a Child Run of Child flow on each, one at a time. "
        "None build on an earlier one."
    )
    assert effects(run) == {"go": expected, "no": expected}


GUARD = """\
    guard:
      when: {answer: ACCEPTED}
      otherwise: "Stopped."
"""
DELEGATED = (
    "Creates 3 Child Tasks and begins a Child Run of Child flow on each, one at a time. "
    "None build on an earlier one."
)
ENDS = "Ends the Run here."


def guarded_parent(answers: str, accepted: str) -> str:
    """The delegating Workflow as version 2, with a Guard on the Gate the Delegate step names."""
    return PARENT.replace("version: 1", "version: 2").replace(
        "    answers: [go, no]\n",
        f"    answers: {answers}\n" + GUARD.replace("ACCEPTED", accepted),
    )


@pytest.mark.usefixtures("children_commit")
@pytest.mark.parametrize(
    ("answers", "stopped"),
    [
        ("[go, stop]", ENDS),
        ("[go, {answer: stop, does: Nothing is written.}]", "Nothing is written."),
        ("[go, {answer: stop, does: ''}]", ENDS),
    ],
)
def test_an_answer_a_delegates_gates_guard_stops_does_not_get_the_delegation_effect(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    answers: str,
    stopped: str,
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, parent=guarded_parent(answers, "[go]"))

    assert effects(run) == {"go": DELEGATED, "stop": stopped}


@pytest.mark.usefixtures("children_commit")
@pytest.mark.parametrize(
    ("accepted", "go"),
    [("[go, also]", DELEGATED), ("[also]", ENDS)],
)
def test_the_delegation_effect_needs_an_answer_past_both_the_guard_and_the_condition(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    accepted: str,
    go: str,
) -> None:
    head, _, _ = guarded_parent("[go, also, stop]", accepted).partition("  - id: make")
    flow = """\
  - id: decided
    type: condition
    value: ok.answer
    cases:
      go:
        - {id: make, type: task, create: {from: plan.subtasks}}
        - {id: hand, type: delegate, tasks: make, workflow: child, approved_by: ok}
    otherwise: []
"""
    _, run = delegating(client, tmp_path, workflows, claude, parent=head + flow)

    assert effects(run) == {"go": go, "also": None, "stop": ENDS}


def test_an_answer_an_ordinary_gates_guard_stops_says_the_run_ends(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    flow = (
        "version: 2\nprojects: [mine]\nsteps:\n"
        "  - id: ask\n    type: gate\n    message: Sure\n"
        "    answers: [go, stop, {answer: drop, does: Nothing is written.}]\n"
        + GUARD.replace("ACCEPTED", "[go]")
        + "  - {id: after, type: notify, message: Going}\n"
    )

    run = gate_of(client, tmp_path, workflows, flow)

    assert effects(run) == {"go": None, "stop": ENDS, "drop": "Nothing is written."}


def test_the_track_gate_derives_the_old_and_new_track_and_the_workflow(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert effects(run) == {
        "go": (
            "Saves the new Assessment and changes the Track from trivial to large and begins a "
            "Run of the Workflow large."
        ),
        "no": "Keeps the Assessment and leaves the Track at trivial, and ends the Run.",
    }
    assert run["gate"]["track"] == "trivial"
    assert answer(client, run["id"], "no").status_code == 200
