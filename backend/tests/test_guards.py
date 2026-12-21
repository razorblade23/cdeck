"""A Guard on a step of a version 2 file (ADR-0063): the Run carries on where it matches, and
where it doesn't ends Completed with the Guard's message as its Notification and the Steps not
reached Skipped.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_gate_steps import answer
from test_projects import make_project
from test_run_notifications import sent
from test_tasks import make_task
from test_track_gate import WORK, says, working
from test_web_push import register
from test_workflow_error_location import validate as validate_text
from test_workflow_validation import only_entry
from workflow_helpers import write_workflow

OUTPUT = (
    "    output:\n      type: object\n      required: [outcome]\n      properties:\n"
    "        outcome: {type: string, enum: [done, blocked]}\n"
)


def flow(steps: str) -> str:
    return f"version: 2\nprojects: [mine]\nsteps:\n{steps}"


def implement(guard: str = "") -> str:
    return (
        "  - id: implement\n    type: agent\n    changes_files: false\n    prompt: Do it.\n"
        + OUTPUT
        + guard
    )


GUARD = (
    "    guard:\n      when: {outcome: [done]}\n"
    '      otherwise: "Stopped: {{ implement.outcome }}"\n'
)
LAST = "  - {id: last, type: notify, message: Finished}\n"


def returns(claude: Path, outcome: str) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init([]), stand_in_claude.result({"outcome": outcome})]
    )


def run_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    register(client)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)


def steps_of(run: dict) -> list[tuple[str, str]]:
    return [(s["key"], s["state"]) for s in run["steps"]]


# --- the file


@pytest.fixture
def validate(client: TestClient, tmp_path: Path, workflows: Path) -> Callable[[str], dict]:
    """Check a file's text, in a world that has the Project it names."""
    make_project(client, tmp_path, "mine")
    return lambda text: validate_text(client, workflows, text)


def test_a_guard_on_each_allowed_kind_is_usable(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = flow(
        implement(GUARD)
        + "  - id: size\n    type: model\n    prompt: Size?\n"
        + OUTPUT
        + "    guard: {when: {outcome: [done]}, otherwise: Stop}\n"
        + "  - id: ask\n    type: gate\n    message: Go?\n    answers: [go, no]\n"
        + "    guard: {when: {answer: [go]}, otherwise: Stop}\n"
        + "  - id: which\n    type: condition\n    value: implement.outcome\n"
        + "    cases: {done: []}\n    otherwise: []\n"
        + "    guard: {when: {value: [done]}, otherwise: Stop}\n"
    )

    assert only_entry(client, tmp_path, workflows, text)["usable"] is True


def test_a_guard_naming_a_field_not_in_the_output_is_unusable_and_points_at_it(
    validate: Callable[[str], dict],
) -> None:
    found = validate(flow(implement(GUARD.replace("when: {outcome", "when: {nope"))))

    assert "nope" in found["error"]
    assert found["location"] == {"step": [0], "field": ["guard", "when", "nope"]}


def test_a_guard_value_not_in_the_enum_is_unusable(validate: Callable[[str], dict]) -> None:
    found = validate(flow(implement(GUARD.replace("[done]", "[done, lost]"))))

    assert "'lost'" in found["error"]
    assert found["location"] == {"step": [0], "field": ["guard", "when", "outcome"]}


def test_a_guard_value_may_be_a_number_of_an_enum_of_numbers(
    validate: Callable[[str], dict],
) -> None:
    step = (
        "  - id: rate\n    type: model\n    prompt: Rate it.\n"
        "    output:\n      type: object\n      required: [score]\n      properties:\n"
        "        score: {type: integer, enum: [1, 2, 3]}\n"
        "    guard:\n      when: {score: [2, 3]}\n      otherwise: Too low\n"
    )

    assert validate(flow(step))["error"] is None
    assert "'4'" in validate(flow(step.replace("[2, 3]", "[2, 4]")))["error"]


def test_a_gate_guard_must_name_the_answer_and_one_it_offers(
    validate: Callable[[str], dict],
) -> None:
    gate = "  - id: ask\n    type: gate\n    message: Go?\n    answers: [go, no]\n"
    field = "    guard: {when: {note: [go]}, otherwise: Stop}\n"
    value = "    guard: {when: {answer: [maybe]}, otherwise: Stop}\n"

    assert "'note'" in validate(flow(gate + field))["error"]
    assert "'maybe'" in validate(flow(gate + value))["error"]


def test_a_guard_message_may_name_only_what_is_known_there(
    validate: Callable[[str], dict],
) -> None:
    found = validate(flow(implement(GUARD.replace("implement.outcome", "later.x"))))

    assert "later.x" in found["error"]
    assert found["location"] == {"step": [0], "field": ["guard", "otherwise"]}


def test_a_guard_on_a_notify_step_is_unusable(validate: Callable[[str], dict]) -> None:
    guard = "guard: {when: {a: [b]}, otherwise: x}"

    assert validate(flow(f"  - {{id: t, type: notify, message: Hi, {guard}}}\n"))["error"]


# --- the Run


def test_a_guard_that_matches_carries_the_run_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    returns(claude, "done")

    run = run_of(client, tmp_path, workflows, flow(implement(GUARD) + LAST))

    assert run["state"] == "completed"
    assert steps_of(run) == [("implement", "succeeded"), ("last", "succeeded")]
    assert run["steps"][0]["guard_message"] is None
    assert [m["text"] for m in sent(push_sender)] == ["Finished"]


def test_a_guard_that_does_not_match_ends_the_run_completed_with_its_message(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    returns(claude, "blocked")

    run = run_of(client, tmp_path, workflows, flow(implement(GUARD) + LAST))

    assert run["state"] == "completed"
    assert steps_of(run) == [("implement", "succeeded"), ("last", "skipped")]
    assert run["steps"][0]["guard_message"] == "Stopped: blocked"
    assert run["steps"][0]["failure_message"] is None
    assert "implement" in run["steps"][1]["skip_reason"]
    [message] = sent(push_sender)
    assert (message["event"], message["text"]) == ("notify", "Stopped: blocked")


def test_a_guard_on_a_model_step_stops_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, "blocked")
    model = "  - id: size\n    type: model\n    prompt: Size?\n" + OUTPUT
    text = flow(model + "    guard: {when: {outcome: [done]}, otherwise: Too big}\n" + LAST)

    run = run_of(client, tmp_path, workflows, text)

    assert run["state"] == "completed"
    assert steps_of(run) == [("size", "succeeded"), ("last", "skipped")]
    assert run["steps"][0]["guard_message"] == "Too big"


def test_a_guard_on_a_condition_reads_the_value_it_tests_before_a_branch_is_taken(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, "blocked")
    condition = (
        "  - id: which\n    type: condition\n    value: implement.outcome\n"
        "    cases:\n      done: []\n      blocked:\n"
        "        - {id: inside, type: notify, message: In}\n"
        "    otherwise: []\n"
        "    guard: {when: {value: [done]}, otherwise: 'Not done: {{ implement.outcome }}'}\n"
    )

    run = run_of(client, tmp_path, workflows, flow(implement() + condition + LAST))

    assert run["state"] == "completed"
    assert steps_of(run) == [
        ("implement", "succeeded"),
        ("which", "succeeded"),
        ("inside", "skipped"),
        ("last", "skipped"),
    ]
    assert run["steps"][1]["guard_message"] == "Not done: blocked"


def test_a_guard_on_a_gate_reads_its_answer(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    register(client)
    project = make_project(client, tmp_path, "mine")
    gate = (
        "  - id: ask\n    type: gate\n    message: Go?\n    answers: [go, no]\n"
        "    guard: {when: {answer: [go]}, otherwise: 'You said {{ ask.answer }}'}\n"
    )
    write_workflow(workflows, "flow", flow(gate + LAST))
    task = make_task(client, project["id"])
    stopped = dispatched(client, task["id"], "flow")
    carried = dispatched(client, make_task(client, project["id"])["id"], "flow")

    assert answer(client, stopped["id"], "no").status_code == 200
    assert answer(client, carried["id"], "go").status_code == 200

    no, go = finished(client, stopped["id"]), finished(client, carried["id"])
    assert steps_of(no) == [("ask", "succeeded"), ("last", "skipped")]
    assert no["steps"][0]["guard_message"] == "You said no"
    assert steps_of(go) == [("ask", "succeeded"), ("last", "succeeded")]
    assert "You said no" in [m["text"] for m in sent(push_sender)]


# --- a Guard and assess on one step (ADR-0063): assess is applied first

GUARDED_WORK = WORK.replace("version: 1", "version: 2").replace(
    "  - id: tell",
    "    guard: {when: {outcome: [done]}, otherwise: Stopped by the Guard}\n  - id: tell",
)


def test_an_escalate_that_changes_the_track_is_not_stopped_by_the_guard(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task = working(client, tmp_path, workflows)
    write_workflow(workflows, "work", GUARDED_WORK)
    says(claude, effort="large")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "at_gate"  # the Gate cdeck adds, as without a Guard
    assert run["gate"]["track_change"]["to_track"] == "large"
    assert run["steps"][0]["guard_message"] is None
    assert all(b"Stopped by the Guard" not in payload for _, payload in push_sender.sent)


def test_an_escalate_that_leaves_the_track_is_stopped_by_the_guard(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task = working(client, tmp_path, workflows)
    write_workflow(workflows, "work", GUARDED_WORK)
    says(claude, areas=["ui"])

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "completed"
    assert steps_of(run) == [("work", "succeeded"), ("tell", "skipped")]
    assert run["steps"][0]["guard_message"] == "Stopped by the Guard"
    assert run["assessment_changes"][0]["after"]["areas"] == ["ui"]  # the change was made
    assert [m["text"] for m in sent(push_sender)] == ["Stopped by the Guard"]


def test_a_done_that_matches_the_guard_carries_on_without_assessing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task = working(client, tmp_path, workflows)
    write_workflow(workflows, "work", GUARDED_WORK)
    says(claude, outcome="done")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "completed"
    assert steps_of(run) == [("work", "succeeded"), ("tell", "succeeded")]
    assert run["steps"][0]["guard_message"] is None
    assert not run["assessment_changes"]
