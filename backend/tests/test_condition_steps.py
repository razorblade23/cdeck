"""A Condition step: it takes a branch, the Run rejoins after it, and the Steps not reached are
recorded as Skipped.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

OUTCOME = {"outcome": "needs_info", "comment": "What version?"}
OUTPUT = (
    "output:",
    "  type: object",
    "  required: [outcome, comment]",
    "  properties:",
    "    outcome: {type: string, enum: [ready, needs_info, blocked]}",
    "    comment: {type: string}",
)
HEAD = "version: 1\nprojects: [mine]\nsteps:\n"


def agent(step_id: str, prompt: str, indent: str = "  ") -> str:
    """A read-only Agent step, written at the indent of its `-`."""
    lines = (
        f"- id: {step_id}",
        "  type: agent",
        "  changes_files: false",
        f"  prompt: {json.dumps(prompt)}",
        *(f"  {line}" for line in OUTPUT),
    )
    return "".join(f"{indent}{line}\n" for line in lines)


TRIAGE = agent("triage", "Triage it.")
WRAP_UP = agent("wrap_up", "Wrap up.")

BRANCHING = (
    HEAD
    + TRIAGE
    + "  - id: which\n    type: condition\n    value: triage.outcome\n    cases:\n"
    + "      ready:\n"
    + agent("implement", "Do it.", "        ")
    + "      needs_info:\n"
    + agent("ask", "Ask: {{ triage.comment }}", "        ")
    + "    otherwise: []\n"
    + WRAP_UP
)


def returns(claude: Path, output: dict) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init([]), stand_in_claude.result(output)])


def run_with(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)


def steps_of(run: dict) -> list[tuple[str, str]]:
    return [(s["key"], s["state"]) for s in run["steps"]]


def test_a_condition_takes_the_branch_its_value_matches_skips_the_other_and_rejoins(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, OUTCOME)

    run = run_with(client, tmp_path, workflows, BRANCHING)

    assert run["state"] == "completed"
    assert steps_of(run) == [
        ("triage", "succeeded"),
        ("which", "succeeded"),
        ("implement", "skipped"),
        ("ask", "succeeded"),
        ("wrap_up", "succeeded"),
    ]
    condition = run["steps"][1]
    assert (condition["branch"], condition["took_otherwise"]) == ("needs_info", False)
    assert run["steps"][0]["branch"] is None
    calls = stand_in_claude.calls(claude)
    assert len(calls) == 3  # triage, ask and wrap_up; not implement
    assert "Ask: What version?" in calls[1]["stdin"]
    assert run["steps"][2]["attempts"] == []


def test_a_value_no_case_names_takes_otherwise_which_may_be_empty(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, {"outcome": "blocked", "comment": "x"})

    run = run_with(client, tmp_path, workflows, BRANCHING)

    assert run["state"] == "completed"
    assert steps_of(run) == [
        ("triage", "succeeded"),
        ("which", "succeeded"),
        ("implement", "skipped"),
        ("ask", "skipped"),
        ("wrap_up", "succeeded"),
    ]
    assert (run["steps"][1]["branch"], run["steps"][1]["took_otherwise"]) == (None, True)


def test_a_condition_in_a_branch_not_taken_is_skipped_along_with_what_it_holds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = (
        HEAD
        + TRIAGE
        + "  - id: outer\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      ready:\n"
        + "        - id: inner\n          type: condition\n          value: triage.outcome\n"
        + "          cases:\n            ready:\n"
        + agent("deep", "Deep.", "              ")
        + "          otherwise: []\n"
        + "    otherwise: []\n"
        + WRAP_UP
    )
    returns(claude, OUTCOME)

    run = run_with(client, tmp_path, workflows, text)

    assert run["state"] == "completed"
    assert steps_of(run) == [
        ("triage", "succeeded"),
        ("outer", "succeeded"),
        ("inner", "skipped"),
        ("deep", "skipped"),
        ("wrap_up", "succeeded"),
    ]


def test_a_condition_inside_a_branch_that_is_taken_goes_on_inside_it_then_rejoins(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = (
        HEAD
        + TRIAGE
        + "  - id: outer\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      needs_info:\n"
        + "        - id: inner\n          type: condition\n          value: triage.outcome\n"
        + "          cases:\n            needs_info:\n"
        + agent("deep", "Deep.", "              ")
        + "          otherwise: []\n"
        + "    otherwise: []\n"
        + WRAP_UP
    )
    returns(claude, OUTCOME)

    run = run_with(client, tmp_path, workflows, text)

    assert steps_of(run) == [
        ("triage", "succeeded"),
        ("outer", "succeeded"),
        ("inner", "succeeded"),
        ("deep", "succeeded"),
        ("wrap_up", "succeeded"),
    ]


def test_a_failed_step_before_a_condition_fails_the_run_and_reaches_nothing_after(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init([])], exit_code=1)

    run = run_with(client, tmp_path, workflows, BRANCHING)

    assert run["state"] == "failed"
    assert steps_of(run) == [("triage", "failed")]


def test_a_workflow_with_a_condition_is_usable_and_a_run_of_it_is_read_back_with_its_branch(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", BRANCHING)
    task = make_task(client, project["id"])
    returns(claude, OUTCOME)

    [entry] = listed(client, task["id"])
    run = finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)
    [listed_run] = client.get(f"/api/tasks/{task['id']}/runs").json()

    assert entry["usable"] is True
    assert listed_run == run
    assert run["steps"][1]["branch"] == "needs_info"


@pytest.mark.parametrize(
    ("cases", "complaint"),
    [("{ready: [], nope: []}", "nope"), ("{typo: []}", "typo")],
)
def test_a_case_that_is_not_a_value_of_the_enum_it_reads_makes_the_file_unusable(
    client: TestClient, tmp_path: Path, workflows: Path, cases: str, complaint: str
) -> None:
    project = make_project(client, tmp_path, "mine")
    text = (
        HEAD
        + TRIAGE
        + f"  - {{id: c, type: condition, value: triage.outcome, cases: {cases}, otherwise: []}}\n"
    )
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"])

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]
    assert "enum" in entry["unusable_reason"]
