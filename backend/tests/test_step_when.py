"""`when` on a step of a version 2 file (ADR-0080): the Step runs only when an earlier Step's value
calls for it, and is otherwise Skipped with that reason while the Run goes on.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_gate_steps import answer
from test_projects import make_project
from test_repeat_steps import FIX, REVIEW, clean, flow, needs_fix, prompts, returns, run_of, shape
from test_workflow_error_location import validate

WORK = {
    "id": "work",
    "type": "agent",
    "changes_files": False,
    "prompt": "Do it.",
    "output": {
        "type": "object",
        "required": ["page_check", "text"],
        "properties": {
            "page_check": {"type": "string", "enum": ["needed", "not_needed"]},
            "text": {"type": "string"},
            "items": {"type": "array"},
        },
    },
}
LOOK_FIRST = {"value": "work.page_check", "in": ["needed"]}


def notify(id_: str = "tell", when: dict | None = None, message: str = "Done") -> dict:
    step = {"id": id_, "type": "notify", "message": message}
    return step if when is None else {**step, "when": when}


@pytest.fixture
def check(client: TestClient, tmp_path: Path, workflows: Path):
    """The validator's answer for a file of these Steps, whose version is 2 unless said."""
    make_project(client, tmp_path, "mine")
    return lambda steps, version=2: validate(client, workflows, flow(steps, version))


def reason(check, steps: list[dict], version: int = 2) -> str:
    answer_ = check(steps, version)
    assert answer_["error"] is not None, "the file was accepted"
    return answer_["error"]


# --- The file ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "step",
    [
        {"id": "s", "type": "agent", "prompt": "Look."},
        {"id": "s", "type": "model", "prompt": "Look.", "output": {"type": "object"}},
        {"id": "s", "type": "gate", "message": "Go?", "answers": ["go", "stop"]},
        {"id": "s", "type": "task", "note": "Seen."},
        {"id": "s", "type": "notify", "message": "Seen."},
    ],
    ids=lambda step: step["type"],
)
def test_when_is_taken_on_the_five_kinds(check, step: dict) -> None:
    assert check([WORK, {**step, "when": LOOK_FIRST}])["error"] is None


@pytest.mark.parametrize(
    "step",
    [
        {"id": "s", "type": "condition", "value": "work.page_check", "cases": {}, "otherwise": []},
        {"id": "s", "type": "issue", "comment": "Hi"},
        {"id": "s", "type": "merge"},
        {"id": "s", "type": "repeat", "max": 1, "steps": [FIX]}
        | {"until": {"value": "fix.note", "in": ["x"]}},
    ],
    ids=lambda step: step["type"],
)
def test_when_is_refused_on_other_kinds(check, step: dict) -> None:
    assert "when" in reason(check, [WORK, {**step, "when": LOOK_FIRST}])


def test_a_version_1_file_with_when_is_refused(check) -> None:
    said = reason(check, [WORK, notify(when=LOOK_FIRST)], version=1)

    assert "Use version 2" in said and "`when`" in said


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("nobody.page_check", "no earlier Step"),
        ("tell.page_check", "no earlier Step"),
        ("work.nothing", "no earlier Step"),
        ("work.text", "`enum`"),
        ("later.page_check", "no earlier Step"),
    ],
)
def test_the_value_must_be_an_enum_field_of_an_earlier_step(check, value: str, why: str) -> None:
    later = {**WORK, "id": "later"}
    said = reason(check, [WORK, notify(when={"value": value, "in": ["needed"]}), later])

    assert why in said and value in said


def test_a_value_the_enum_does_not_have_is_refused_at_its_place(check) -> None:
    answered = check([WORK, notify(when={"value": "work.page_check", "in": ["needed", "maybe"]})])

    assert "'maybe'" in answered["error"]
    assert answered["location"] == {"step": [1], "field": ["when", "in", 1]}


def test_a_gates_answer_and_a_joins_like_enum_may_be_named(check) -> None:
    gate = {"id": "ok", "type": "gate", "message": "Go?", "answers": ["go", "stop"]}

    assert check([gate, notify(when={"value": "ok.answer", "in": ["go"]})])["error"] is None


def test_a_step_in_one_branch_cannot_be_named_after_the_condition(check) -> None:
    branch = {
        "id": "which",
        "type": "condition",
        "value": "work.page_check",
        "cases": {"needed": [{**WORK, "id": "inner"}]},
        "otherwise": [],
    }
    named = {"value": "inner.page_check", "in": ["needed"]}

    assert "no earlier Step" in reason(check, [WORK, branch, notify(when=named)])


def loop(*body: dict, max_: int = 2) -> dict:
    return {
        "id": "polish",
        "type": "repeat",
        "max": max_,
        "until": {"value": "review.verdict", "in": ["clean"]},
        "steps": [{**REVIEW, "prompt": "Review."}, *body],
    }


@pytest.mark.parametrize(
    "when",
    [{"value": "polish.pass", "in": [1, 2]}, {"value": "polish.met", "in": [False]}],
)
def test_a_repeats_pass_and_met_may_be_named_inside_it_and_after_it(check, when: dict) -> None:
    steps = [loop(notify("in_loop", when)), notify("after", when)]

    assert check(steps)["error"] is None


@pytest.mark.parametrize(
    "when",
    [{"value": "polish.pass", "in": [3]}, {"value": "polish.met", "in": ["perhaps"]}],
)
def test_a_value_a_repeat_can_never_give_is_refused(check, when: dict) -> None:
    assert "polish" in reason(check, [loop(), notify(when=when)])


def test_in_a_body_when_names_only_the_steps_before(check) -> None:
    body = [notify("early", {"value": "fix.note", "in": ["x"]}), {**FIX}]

    assert "no earlier Step" in reason(check, [loop(*body)])


def test_a_step_with_when_in_a_body_may_be_named_after_the_repeat(check) -> None:
    look = {**WORK, "id": "look", "when": {"value": "review.verdict", "in": ["fix"]}}
    steps = [
        loop(look),
        notify("after", {"value": "look.page_check", "in": ["needed"]}, "{{ look.text }}"),
    ]

    assert check(steps)["error"] is None


MERGE = {"id": "ship", "type": "merge"}


def test_an_agent_with_when_is_not_what_a_merge_step_needs_before_it(check) -> None:
    gate = {"id": "ok", "type": "gate", "message": "Go?", "answers": ["go", "stop"]}
    work = {"id": "w", "type": "agent", "prompt": "x", "when": {"value": "ok.answer", "in": ["go"]}}

    said = reason(check, [gate, work, MERGE])

    assert "Merge step needs" in said and "`when`" in said
    assert check([{"id": "a", "type": "agent", "prompt": "x"}, gate, work, MERGE])["error"] is None


PLAN = {
    "id": "plan",
    "type": "agent",
    "changes_files": False,
    "prompt": "Plan.",
    "output": {
        "type": "object",
        "required": ["list", "go"],
        "properties": {"list": {"type": "array"}, "go": {"type": "string", "enum": ["y", "n"]}},
    },
}
SEE = {"id": "see", "type": "gate", "message": "{{ plan.list }}", "answers": ["go", "stop"]}
MAKE = {"id": "make", "type": "task", "create": {"from": "plan.list"}}
HAND_OUT = {"id": "out", "type": "delegate", "tasks": "make", "workflow": "w", "approved_by": "see"}
IF_GO = {"value": "plan.go", "in": ["y"]}


def test_a_gate_with_when_is_not_the_delegates_approved_by(check) -> None:
    said = reason(check, [PLAN, SEE, {**SEE, "id": "see2"}, MAKE, {**HAND_OUT, "approved_by": "g"}])
    assert "approved_by" in said

    steps = [PLAN, {**SEE, "when": IF_GO}, {**SEE, "id": "other"}, MAKE, HAND_OUT]
    said = reason(check, steps)
    assert "approved_by" in said and "`when`" in said


def test_a_gate_with_when_does_not_guard_a_list_of_tasks(check) -> None:
    said = reason(check, [PLAN, {**SEE, "when": IF_GO}, MAKE])

    assert "no Gate in between" in said


def test_a_delegate_needs_a_creating_step_that_is_certain_to_run(check) -> None:
    said = reason(check, [PLAN, SEE, {**MAKE, "when": IF_GO}, HAND_OUT])

    assert "`tasks`" in said


def test_the_editors_cards_say_that_the_step_reads_the_one_when_names(
    client: TestClient, check
) -> None:
    said = check([WORK, notify(when=LOOK_FIRST)])

    assert said["reads"]["tell"] == ["work"]
    assert said["used_by"]["work"] == ["tell"]


# --- A Run ------------------------------------------------------------------------------------


def out(page_check: str) -> dict:
    return {"page_check": page_check, "text": "t"}


def test_a_step_whose_when_matches_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, out("needed"), out("needed"))

    look = {
        "id": "look",
        "type": "agent",
        "changes_files": False,
        "prompt": "Look.",
        "when": LOOK_FIRST,
    }
    run = run_of(client, tmp_path, workflows, [WORK, look])

    assert run["state"] == "completed"
    assert shape(run) == [("work", None, "succeeded"), ("look", None, "succeeded")]


def test_a_step_whose_when_does_not_match_is_skipped_and_the_run_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    look = {
        "id": "look",
        "type": "agent",
        "changes_files": False,
        "prompt": "Look.",
        "when": LOOK_FIRST,
        "output": {
            "type": "object",
            "required": ["seen"],
            "properties": {"seen": {"type": "string", "enum": ["yes", "no"]}},
        },
        # Read only when the Step runs: it would stop the Run.
        "guard": {"when": {"seen": ["yes"]}, "otherwise": "Unseen."},
    }
    gate = {
        "id": "unseen",
        "type": "gate",
        "message": "Look yourself.",
        "answers": ["looked", "stop"],
        "when": {"value": "look.seen", "in": ["no"]},
    }
    last = {**WORK, "id": "last", "prompt": "Saw [{{ look.seen }}]."}

    returns(claude, out("not_needed"), out("needed"))

    run = run_of(client, tmp_path, workflows, [WORK, look, gate, last])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("work", None, "succeeded"),
        ("look", None, "skipped"),
        ("unseen", None, "skipped"),
        ("last", None, "succeeded"),
    ]
    looked, unseen = run["steps"][1], run["steps"][2]
    assert "work.page_check is not_needed" in looked["skip_reason"]
    assert "look.seen has no value" in unseen["skip_reason"]
    assert "Saw []." in prompts(claude)[1]


def test_a_task_step_skipped_by_when_writes_no_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, out("not_needed"))
    note = {"id": "note", "type": "task", "note": "Looked.", "when": LOOK_FIRST}

    run = run_of(client, tmp_path, workflows, [WORK, note])

    assert run["state"] == "completed"
    assert shape(run)[1] == ("note", None, "skipped")
    assert client.get(f"/api/tasks/{run['task_id']}/notes").json() == []


def test_a_step_that_creates_from_a_skipped_steps_list_creates_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, out("not_needed"))
    plan = {**PLAN, "when": LOOK_FIRST}

    run = run_of(client, tmp_path, workflows, [WORK, plan, SEE, MAKE])
    answered = answer(client, run["id"], "go")

    assert run["state"] == "at_gate", run
    assert answered.status_code == 200, answered.text
    client.app.state.runs.look()
    made = client.get(f"/api/runs/{run['id']}").json()
    assert made["state"] == "completed", made
    assert made["steps"][-1]["output"] == {"items": []}


def test_pass_picks_what_runs_in_each_pass_and_met_what_runs_after(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n"}, clean())
    steps = [
        loop(
            notify("first_only", {"value": "polish.pass", "in": [1]}),
            {**FIX},
        ),
        notify("stuck", {"value": "polish.met", "in": [False]}),
        notify("fine", {"value": "polish.met", "in": [True]}),
    ]

    run = run_of(client, tmp_path, workflows, steps)

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("first_only", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("first_only", 2, "skipped"),
        ("fix", 2, "skipped"),
        ("stuck", None, "skipped"),
        ("fine", None, "succeeded"),
    ]


def test_the_latest_output_of_any_pass_is_read(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    """`look` runs in Pass 1 only: after the Repeat its output of Pass 1 still counts."""
    look = {**WORK, "id": "look", "when": {"value": "polish.pass", "in": [1]}}
    returns(claude, needs_fix("a"), out("needed"), {"note": "n"}, clean())
    steps = [
        loop(look, {**FIX}),
        notify("after", {"value": "look.page_check", "in": ["needed"]}),
    ]

    run = run_of(client, tmp_path, workflows, steps)

    assert run["state"] == "completed", run
    assert shape(run)[-3:] == [
        ("look", 2, "skipped"),
        ("fix", 2, "skipped"),
        ("after", None, "succeeded"),
    ]
