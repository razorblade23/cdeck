"""A step's list of findings (ADR-0070, ADR-0075): the `findings` key, the checks on the list, how
it reads as text, and `{{ open_tasks }}`. A Project with no git repository, no GitHub and no tests.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
import test_repeat_steps
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session
from test_asking import answered
from test_notes import notes_of
from test_projects import make_project
from test_repeat_steps import prompts, returns, run_of
from test_run_notifications import sent
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.workflows import findings
from cdeck.workflows.models import Run

check = test_repeat_steps.check  # the fixture

FIELDS = (
    "number",
    "title",
    "grade",
    "basis",
    "where",
    "problem",
    "trigger",
    "path",
    "outcome",
    "older",
    "state",
    "reason",
    "covered_by",
)


def finding(number: int = 1, **more) -> dict:
    """A finding that breaks no rule: an open blocking one against the spec."""
    return {
        "number": number,
        "title": "Total is wrong",
        "grade": "blocking",
        "basis": "spec",
        "where": "lib/total.kt:7",
        "problem": "It adds twice.",
        "trigger": "",
        "path": "",
        "outcome": "",
        "older": False,
        "state": "open",
        "reason": "",
        "covered_by": "",
    } | more


def review(step_id: str = "review", **more) -> dict:
    return {
        "id": step_id,
        "type": "agent",
        "changes_files": False,
        "prompt": "Review.",
        "findings": "findings",
        "output": {
            "type": "object",
            "required": ["verdict", "findings"],
            "properties": {
                "verdict": {"type": "string", "enum": ["clean", "fix"]},
                "findings": {"type": "array"},
            },
        },
        **more,
    }


def gives(*found: dict, verdict: str = "fix") -> dict:
    return {"verdict": verdict, "findings": list(found)}


def agent(step_id: str, prompt: str) -> dict:
    return {"id": step_id, "type": "agent", "changes_files": False, "prompt": prompt}


# --- The file ---------------------------------------------------------------------------------


def test_an_agent_and_a_model_step_may_name_an_array_field_of_their_output(check) -> None:
    model = review("sort", type="model")
    del model["changes_files"]

    entry = check([review(), model])

    assert entry["usable"] is True, entry


@pytest.mark.parametrize(
    "step, words",
    [
        (review(findings="missing"), "must be an array field"),
        (review(findings="verdict"), "must be an array field"),
        ({k: v for k, v in review().items() if k != "output"}, "must be an array field"),
        (
            review(
                output={
                    "type": "object",
                    "properties": {"findings": {"type": "array", "items": {"type": "string"}}},
                }
            ),
            "cdeck fills in",
        ),
        ({"id": "n", "type": "notify", "message": "x", "findings": "a"}, "findings"),
    ],
)
def test_wrong_use_of_the_key_is_refused_with_a_reason(check, step: dict, words: str) -> None:
    entry = check([step])

    assert entry["usable"] is False
    assert words in entry["unusable_reason"]


def test_open_tasks_is_a_reference_any_text_may_name(check) -> None:
    entry = check([agent("a", "{{ open_tasks }}")])

    assert entry["usable"] is True, entry


# --- The shape and the rules ------------------------------------------------------------------


def test_the_agent_is_given_the_shape_of_a_finding_with_every_field_required(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, gives(finding()))
    step = review()
    step["output"]["required"] = ["verdict"]

    run = run_of(client, tmp_path, workflows, [step])

    assert run["state"] == "completed", run
    argv = stand_in_claude.calls(claude)[-1]["argv"]
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["required"] == ["verdict", "findings"]
    items = schema["properties"]["findings"]["items"]
    assert tuple(items["properties"]) == FIELDS
    assert items["required"] == list(FIELDS)
    assert items["additionalProperties"] is False


WRONG = dict(basis="wrong_behaviour", trigger="t", path="p", outcome="o")


@pytest.mark.parametrize(
    "output, words",
    [
        (gives(finding(3), finding(3)), "#3: its number is used twice"),
        (gives(finding(3, basis="none")), "#3 is blocking, and its basis is `none`"),
        (gives(finding(3, **WRONG | {"trigger": " "})), "#3 lacks a trigger"),
        (gives(finding(3, **WRONG | {"path": ""})), "#3 lacks a path"),
        (gives(finding(3, **WRONG | {"outcome": ""})), "#3 lacks an outcome"),
        (
            gives(finding(3, grade="other", state="deferred", reason="older", basis="none")),
            "#3 lacks a trigger, a path and an outcome",
        ),
        (gives(finding(3, state="rejected")), "#3 is rejected without a reason"),
        (
            gives(finding(3, grade="tidy_up", state="deferred", reason=" ")),
            "#3 is deferred without a reason",
        ),
        (gives(finding(3, grade="other", basis="none")), "#3 is of the grade `other` and open"),
        (
            gives(finding(3, state="deferred", reason="later")),
            "#3 is blocking and deferred",
        ),
        (gives(finding(3), verdict="clean"), "`clean`, and finding #3 is blocking and open"),
    ],
)
def test_a_list_that_breaks_a_rule_fails_the_attempt_and_names_the_finding(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    output: dict,
    words: str,
) -> None:
    returns(claude, output)

    run = run_of(client, tmp_path, workflows, [review()])

    assert run["state"] == "failed", run
    [step] = run["steps"]
    assert step["failure_reason"] == "output_not_matching_schema"
    assert words in step["failure_message"]
    assert step["output"] is None


def test_every_rule_is_checked_and_each_broken_one_is_told(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, gives(finding(1, basis="none"), finding(2, state="rejected"), verdict="clean"))

    run = run_of(client, tmp_path, workflows, [review()])

    message = run["steps"][0]["failure_message"]
    assert "#1 is blocking, and its basis" in message
    assert "#2 is rejected without a reason" in message
    assert "#1 is blocking and open" in message


@pytest.mark.parametrize(
    "output",
    [
        gives(verdict="clean"),
        gives(finding(1, **WRONG)),
        gives(
            finding(1, state="fixed"),
            finding(2, grade="tidy_up", basis="none"),
            finding(3, grade="other", basis="none", state="rejected", reason="Only listed"),
            verdict="clean",
        ),
    ],
)
def test_a_list_that_keeps_the_rules_is_taken_as_it_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, output: dict
) -> None:
    returns(claude, output)

    run = run_of(client, tmp_path, workflows, [review()])

    assert run["state"] == "completed", run
    assert run["steps"][0]["output"] == output


def test_a_blocking_finding_may_be_deferred_once_you_answered_a_question_of_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    step = review(ask={"when": {"verdict": ["needs_info"]}, "questions": "questions"})
    step["output"]["required"] = ["verdict", "findings", "questions"]
    step["output"]["properties"]["verdict"]["enum"] = ["clean", "fix", "needs_info"]
    step["output"]["properties"]["questions"] = {"type": "string"}
    returns(
        claude,
        {"verdict": "needs_info", "findings": [finding()], "questions": "Now or later?"},
        gives(finding(state="deferred", reason="You said later.", **WRONG), verdict="clean")
        | {"questions": ""},
    )
    run = run_of(client, tmp_path, workflows, [step])
    assert run["state"] == "asking", run

    answered(client, run, "Later.")
    run = finished(client, run["id"])

    assert run["state"] == "completed", run


# --- As text ----------------------------------------------------------------------------------


LIST = [
    finding(3, title="Total is wrong"),
    finding(
        4,
        title="Old crash",
        grade="other",
        basis="wrong_behaviour",
        where="",
        problem="It crashes.\n\nGuard it.",
        trigger="An empty cart",
        path="checkout > total",
        outcome="500",
        older=True,
        state="deferred",
        reason="Older than the change.",
        covered_by="T-12",
    ),
]
AS_TEXT = """\
#3 blocking, open: Total is wrong
Basis: spec
Where: lib/total.kt:7
Problem: It adds twice.

#4 other, deferred: Old crash
Basis: wrong_behaviour
Problem: It crashes.
Guard it.
Trigger: An empty cart
Path: checkout > total
Outcome: 500
Older than the change
Reason: Older than the change.
Covered by: T-12"""


def test_the_list_reads_as_text_in_a_prompt_a_note_a_message_and_the_history(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    returns(claude, gives(*LIST), {}, {})
    steps = [
        review(),
        agent("fix", "BEGIN\n{{ review.findings }}\nEND"),
        {"id": "keep", "type": "task", "note": "{{ review.findings }}"},
        {"id": "tell", "type": "notify", "message": "{{ review.findings }}"},
        agent("report", "{{ history }}"),
    ]

    run = run_of(client, tmp_path, workflows, steps)

    assert run["state"] == "completed", run
    assert f"BEGIN\n{AS_TEXT}\nEND" in prompts(claude)[-2]
    assert f"findings:\n{AS_TEXT}" in prompts(claude)[-1]
    notes = notes_of(client, run["task_id"])
    assert [note["text"] for note in notes] == [AS_TEXT]
    assert any("#3 blocking, open: Total is wrong" in m["body"] for m in sent(push_sender))


def test_two_steps_keep_lists_of_their_own_and_the_latest_of_each_is_read(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    again = {
        "id": "polish",
        "type": "repeat",
        "max": 2,
        "until": {"value": "review.verdict", "in": ["clean"]},
        "steps": [review(prompt="Before: [{{ review.findings }}]"), agent("fix", "Fix.")],
    }
    returns(
        claude,
        gives(finding(1)),
        {},
        gives(finding(1, state="fixed"), verdict="clean"),
        gives(finding(1, title="Unseen", state="fixed"), verdict="clean"),
        {},
    )
    steps = [again, review("pages"), agent("report", "{{ review.findings }}|{{ pages.findings }}")]

    run = run_of(client, tmp_path, workflows, steps)

    assert run["state"] == "completed", run
    # Pass 1's prompt had no list yet, Pass 2's had Pass 1's.
    assert "Before: []" in prompts(claude)[0]
    assert "Before: [#1 blocking, open: Total is wrong" in prompts(claude)[2]
    first, second = prompts(claude)[-1].split("|")
    assert first.startswith("#1 blocking, fixed: Total is wrong")
    assert second.startswith("#1 blocking, fixed: Unseen")
    with Session(client.app.state.engine) as db:
        lists = findings.of_run(db, db.get_one(Run, run["id"]))
    assert [(one.key, one.field, one.pass_number) for one in lists] == [
        ("review", "findings", 2),
        ("pages", "findings", None),
    ]
    assert [one.findings[0]["state"] for one in lists] == ["fixed", "fixed"]
    assert get_run(client, run["id"])["state"] == "completed"


# --- Open Tasks -------------------------------------------------------------------------------


def open_tasks_told(
    client: TestClient, workflows: Path, claude: Path, task: dict, project: str = "mine"
) -> str:
    write_workflow(
        workflows,
        "list",
        json.dumps(
            {
                "version": 1,
                "projects": [project],
                "steps": [agent("a", "BEGIN\n{{ open_tasks }}\nEND")],
            }
        ),
    )
    returns(claude, {})
    run = finished(client, dispatched(client, task["id"], "list")["id"])
    assert run["state"] == "completed", run
    return prompts(claude)[-1].split("BEGIN\n", 1)[1].rsplit("\nEND", 1)[0]


def test_open_tasks_lists_the_other_unfinished_tasks_of_the_project(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    other = make_project(client, elsewhere, "other")
    own = make_task(client, project["id"], "Own")
    assert open_tasks_told(client, workflows, claude, own) == "(no other open Tasks)"
    later = make_task(client, project["id"], "Later  one")
    now = make_task(client, project["id"], "Now one")
    moved(client, now["id"], "next")
    done = make_task(client, project["id"], "Done one")
    moved(client, done["id"], "done")
    make_task(client, other["id"], "Another Project's")

    text = open_tasks_told(client, workflows, claude, own)

    assert text == f"T-{later['number']} Later one\nT-{now['number']} Now one"


def test_at_most_200_open_tasks_are_listed_and_the_rest_counted(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    own = make_task(client, project["id"], "Own")
    for number in range(202):
        make_task(client, project["id"], f"Task {number}")

    lines = open_tasks_told(client, workflows, claude, own).split("\n")

    assert len(lines) == 201
    assert lines[-1] == "and 2 more"
