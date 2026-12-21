"""A Repeat step (ADR-0063): the file's rules for it, and a Run of it in Passes."""

import json
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, wait_for_calls
from test_failure_retry import retry
from test_gate_steps import answer
from test_post_step_checks import accept
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_run_notifications import sent
from test_steering import until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import listed, write_workflow
from worktree_helpers import switched_on

from cdeck.workflows import step_reads, step_sentences

REVIEW = {
    "id": "review",
    "type": "agent",
    "changes_files": False,
    "prompt": "Review. Last fix: [{{ fix.note }}] Pass {{ polish.pass }}.",
    "output": {
        "type": "object",
        "required": ["verdict", "brief"],
        "properties": {
            "verdict": {"type": "string", "enum": ["clean", "fix"]},
            "brief": {"type": "string"},
        },
    },
}
FIX = {
    "id": "fix",
    "type": "agent",
    "changes_files": False,
    "prompt": "Fix: {{ review.brief }}",
    "output": {
        "type": "object",
        "required": ["note"],
        "properties": {"note": {"type": "string"}},
    },
}
WRAP_UP = {
    "id": "wrap_up",
    "type": "agent",
    "changes_files": False,
    "prompt": "Done after {{ polish.pass }} Passes, met {{ polish.met }}: {{ review.brief }}",
}


def repeat(max_: int = 2, steps: list[dict] | None = None, **more) -> dict:
    return {
        "id": "polish",
        "type": "repeat",
        "max": max_,
        "until": {"value": "review.verdict", "in": ["clean"]},
        "steps": [REVIEW, FIX] if steps is None else steps,
        **more,
    }


def flow(steps: list[dict], version: int = 2, project: str = "mine") -> str:
    return yaml.safe_dump({"version": version, "projects": [project], "steps": steps})


@pytest.fixture
def check(client: TestClient, tmp_path: Path, workflows: Path):
    """The listing entry of a file of these Steps, whose version is 2 unless said."""
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])

    def entry_of(steps: list[dict], version: int = 2) -> dict:
        write_workflow(workflows, "flow", flow(steps, version))
        [entry] = listed(client, task["id"])
        return entry

    return entry_of


def problem_of(check, steps: list[dict]) -> str:
    entry = check(steps)
    assert entry["usable"] is False
    return entry["unusable_reason"]


# --- The file ---------------------------------------------------------------------------------


def test_a_repeat_step_in_a_version_2_file_is_usable_and_its_body_may_name_later_steps(
    check,
) -> None:
    # `review` names `fix`, which follows it: in Pass 1 it has no output and reads empty.
    entry = check([repeat(), WRAP_UP])

    assert entry["usable"] is True, entry


@pytest.mark.parametrize("max_", [0, 4, "2"])
def test_max_must_be_a_whole_number_from_1_to_3(check, max_) -> None:
    assert "steps[0].max" in problem_of(check, [repeat(max_)])


def test_max_is_required(check) -> None:
    step = repeat()
    del step["max"]

    assert "max" in problem_of(check, [step])


@pytest.mark.parametrize(
    "kind",
    [
        {"id": "m", "type": "merge"},
        {"id": "m", "type": "issue", "comment": "Hi"},
        {"id": "m", "type": "task", "note": "Hi"},
        {"id": "m", "type": "join", "delegate": "d"},
        {"id": "m", "type": "combine", "join": "j"},
        {"id": "m", "type": "delegate", "tasks": "t", "workflow": "w", "approved_by": "g"},
    ],
)
def test_the_body_may_not_hold_a_merge_issue_task_delegate_join_or_combine_step(
    check, kind: dict
) -> None:
    reason = problem_of(check, [repeat(steps=[REVIEW, kind])])

    assert "'m'" in reason and "may not hold" in reason


def test_the_body_may_hold_a_model_condition_gate_and_notify_step(check) -> None:
    body = [
        {**REVIEW, "prompt": "Review."},
        {"id": "ask", "type": "gate", "message": "Go on?", "answers": ["go", "stop"]},
        {"id": "tell", "type": "notify", "message": "Pass {{ polish.pass }}"},
        {
            "id": "sort",
            "type": "model",
            "prompt": "Sort {{ review.brief }}",
            "output": {"type": "object", "properties": {"x": {"type": "string"}}},
        },
        {
            "id": "branch",
            "type": "condition",
            "value": "ask.answer",
            "cases": {"go": [{"id": "inner", "type": "notify", "message": "Going."}]},
            "otherwise": [],
        },
    ]

    entry = check([repeat(steps=body)])

    assert entry["usable"] is True, entry


def test_a_repeat_may_not_hold_another_repeat(check) -> None:
    inner = {
        **repeat(steps=[{**REVIEW, "id": "r2"}]),
        "id": "inner_loop",
        "until": {"value": "r2.verdict", "in": ["clean"]},
    }

    reason = problem_of(check, [repeat(steps=[REVIEW, inner])])

    assert "inner_loop" in reason and "another" in reason


def test_a_repeat_may_not_hold_another_even_inside_a_condition(check) -> None:
    inner = {
        **repeat(steps=[{**REVIEW, "id": "r2"}]),
        "id": "inner_loop",
        "until": {"value": "r2.verdict", "in": ["clean"]},
    }
    branch = {
        "id": "b",
        "type": "condition",
        "value": "review.verdict",
        "cases": {"clean": []},
        "otherwise": [inner],
    }

    reason = problem_of(check, [repeat(steps=[REVIEW, branch])])

    assert "inner_loop" in reason


def test_until_names_a_step_directly_in_the_body(check) -> None:
    outside = {**repeat(), "until": {"value": "other.verdict", "in": ["clean"]}}

    reason = problem_of(check, [{**REVIEW, "id": "other"}, outside])

    assert "'other.verdict'" in reason and "directly in its `steps`" in reason


def test_until_may_not_name_a_step_inside_one_of_the_bodys_conditions(check) -> None:
    deep = {**REVIEW, "id": "deep"}
    branch = {
        "id": "b",
        "type": "condition",
        "value": "review.verdict",
        "cases": {"clean": [deep]},
        "otherwise": [],
    }
    step = {**repeat(steps=[REVIEW, branch]), "until": {"value": "deep.verdict", "in": ["clean"]}}

    reason = problem_of(check, [step])

    assert "inside one of its Conditions" in reason


def test_until_names_a_field_with_an_enum_and_values_of_it(check) -> None:
    no_enum = {**repeat(), "until": {"value": "review.brief", "in": ["x"]}}
    missing = {**repeat(), "until": {"value": "review.nothing", "in": ["x"]}}
    stray = {**repeat(), "until": {"value": "review.verdict", "in": ["clean", "great"]}}

    assert "`enum`" in problem_of(check, [no_enum])
    assert "`enum`" in problem_of(check, [missing])
    assert "'great'" in problem_of(check, [stray])


def test_until_may_read_a_gates_answer(check) -> None:
    gate = {"id": "ask", "type": "gate", "message": "Again?", "answers": ["again", "enough"]}
    step = {**repeat(steps=[gate]), "until": {"value": "ask.answer", "in": ["enough"]}}

    assert check([step])["usable"] is True


def test_step_ids_are_unique_across_the_file_bodies_included(check) -> None:
    reason = problem_of(check, [{**FIX, "id": "review"}, repeat()])

    assert "'review'" in reason and "more than once" in reason


def test_a_reference_after_the_repeat_reads_a_step_up_to_the_one_until_names_and_its_own_fields(
    check,
) -> None:
    fix_after = {**WRAP_UP, "prompt": "{{ fix.note }}"}

    assert check([repeat(), WRAP_UP])["usable"] is True
    assert "fix.note" in problem_of(check, [repeat(), fix_after])


def test_a_version_1_file_may_not_have_a_repeat_step(check) -> None:
    entry = check([repeat()], version=1)

    assert "Use version 2" in entry["unusable_reason"]


def test_the_example_in_the_spec_is_usable(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    spec = (Path(__file__).parents[2] / "docs" / "workflows" / "spec.md").read_text()
    example = spec.split("### Repeat steps and Passes")[1].split("```yaml\n")[1].split("```")[0]
    # The example's steps that change files need Parallel Sessions, which this Project has off.
    example = example.replace(
        "    prompt: Implement", "    changes_files: false\n    prompt: Implement"
    )
    example = example.replace(
        '        prompt: "Fix what', '        changes_files: false\n        prompt: "Fix what'
    )
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", example)

    [entry] = listed(client, task["id"])

    assert entry["usable"] is True, entry["unusable_reason"]


def test_the_editors_reads_and_sentences_cover_the_steps_inside_a_repeat() -> None:
    document = {"version": 2, "projects": ["mine"], "steps": [repeat(), WRAP_UP]}

    reading, used_by = step_reads.reads(document)

    assert reading["polish"] == ["review"]
    assert reading["fix"] == ["review"]
    assert used_by["review"] == ["polish", "fix", "wrap_up"]
    assert step_sentences.sentences(document)["polish"] == (
        "Runs its Steps again until review.verdict, at most 2 times."
    )
    assert "fix" in step_sentences.sentences(document)


# --- A Run ------------------------------------------------------------------------------------


def returns(claude: Path, *outputs: dict) -> None:
    """What the stand-in Agent returns for each call from here on, the calls already made being
    left behind (it plays its nth scenario for the nth call).
    """
    sequence = [{}] * len(stand_in_claude.calls(claude)) + [
        {"lines": [stand_in_claude.init([]), stand_in_claude.result(output)]} for output in outputs
    ]
    stand_in_claude.script(claude, sequence=sequence)


def clean(brief: str = "all good") -> dict:
    return {"verdict": "clean", "brief": brief}


def needs_fix(brief: str) -> dict:
    return {"verdict": "fix", "brief": brief}


def run_of(client: TestClient, tmp_path: Path, workflows: Path, steps: list[dict]) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow(steps))
    task = make_task(client, project["id"])
    return finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)


def shape(run: dict) -> list[tuple[str, int | None, str]]:
    return [(s["key"], s["pass_number"], s["state"]) for s in run["steps"]]


def prompts(claude: Path) -> list[str]:
    return [call["stdin"] for call in stand_in_claude.calls(claude)]


def test_a_clean_review_in_pass_1_ends_the_repeat_and_skips_the_fix(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, clean())

    run = run_of(client, tmp_path, workflows, [repeat()])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
    ]
    polish, _, fix = run["steps"]
    assert polish["output"] == {"pass": 1, "met": True}
    assert polish["max_passes"] == 2
    assert "review.verdict matched" in fix["skip_reason"]
    assert len(prompts(claude)) == 1


def test_a_fix_verdict_runs_the_fix_and_a_second_pass_that_reads_the_passes_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(
        claude, needs_fix("tighten it"), {"note": "tightened"}, clean("now fine"), {"note": "-"}
    )

    run = run_of(client, tmp_path, workflows, [repeat(), WRAP_UP])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
        ("wrap_up", None, "succeeded"),
    ]
    first, fixer, second, wrap_up = (prompts(claude)[i] for i in range(4))
    # In Pass 1 the fix follows the review, so the review reads nothing of it yet.
    assert "Last fix: [] Pass 1." in first
    assert "Fix: tighten it" in fixer
    # In Pass 2 the review reads the fix of Pass 1, and the Pass number.
    assert "Last fix: [tightened] Pass 2." in second
    # After the Repeat: the last Pass's review, the number of Passes and whether `until` matched.
    assert "Done after 2 Passes, met true: now fine" in wrap_up
    assert run["steps"][0]["output"] == {"pass": 2, "met": True}


def test_each_passes_attempts_and_outputs_stay(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("one"), {"note": "n1"}, clean("two"))

    run = run_of(client, tmp_path, workflows, [repeat()])

    reviews = [s for s in run["steps"] if s["key"] == "review"]
    assert [s["output"]["brief"] for s in reviews] == ["one", "two"]
    assert [len(s["attempts"]) for s in reviews] == [1, 1]
    assert len({s["id"] for s in run["steps"]}) == len(run["steps"])


def test_max_spent_without_a_match_fails_the_repeat_with_repeat_spent(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"), {"note": "n2"})

    run = run_of(client, tmp_path, workflows, [repeat(), WRAP_UP])

    assert run["state"] == "failed"
    assert shape(run) == [
        ("polish", None, "failed"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
    ]
    assert run["steps"][0]["failure_reason"] == "repeat_spent"
    assert "Passes" in run["steps"][0]["failure_message"]
    assert len(prompts(claude)) == 4


def test_a_match_in_the_last_pass_is_not_spent(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, clean())

    run = run_of(client, tmp_path, workflows, [repeat(max_=2)])

    assert run["state"] == "completed"
    assert run["steps"][0]["output"] == {"pass": 2, "met": True}


def test_a_repeat_in_a_condition_branch_runs_in_passes_too(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    pick = {
        "id": "pick",
        "type": "model",
        "prompt": "Pick.",
        "output": {
            "type": "object",
            "required": ["which"],
            "properties": {"which": {"type": "string", "enum": ["loop", "skip"]}},
        },
    }
    branch = {
        "id": "branch",
        "type": "condition",
        "value": "pick.which",
        "cases": {"loop": [repeat()]},
        "otherwise": [],
    }
    returns(claude, {"which": "loop"}, clean())

    run = run_of(client, tmp_path, workflows, [pick, branch])

    assert run["state"] == "completed", run
    assert [k for k, _, _ in shape(run)] == ["pick", "branch", "polish", "review", "fix"]


def test_cancelling_during_a_pass_cancels_the_run_and_the_repeat(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow([repeat()]))
    task = make_task(client, project["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init([])], hang=True)
    run = dispatched(client, task["id"], "flow")
    wait_for_calls(claude, 1)

    response = client.post(f"/api/runs/{run['id']}/cancel")

    assert response.status_code == 200, response.text
    wait_for_supervisor_to_end(client)
    run = get_run(client, run["id"])
    assert run["state"] == "cancelled"
    assert shape(run) == [("polish", None, "cancelled"), ("review", 1, "cancelled")]


GUARD = {"when": {"met": [True]}, "otherwise": "Not clean after {{ polish.pass }} Passes."}


# --- A Guard on a Repeat ----------------------------------------------------------------------


@pytest.mark.parametrize("values", [[True], ["true"], [False, True]])
def test_a_guard_on_a_repeat_reads_met_with_true_or_false(check, values: list) -> None:
    entry = check([repeat(guard={**GUARD, "when": {"met": values}})])

    assert entry["usable"] is True, entry


def test_a_guard_on_a_repeat_may_read_only_met(check) -> None:
    reason = problem_of(check, [repeat(guard={**GUARD, "when": {"pass": ["1"]}})])

    assert "'pass'" in reason and "enum" in reason and "`met`" in reason


def test_a_guard_on_a_repeat_may_not_give_a_value_met_cannot_have(check) -> None:
    reason = problem_of(check, [repeat(guard={**GUARD, "when": {"met": ["maybe"]}})])

    assert "'maybe'" in reason


def test_max_spent_with_a_guard_on_met_ends_the_run_completed_with_the_guards_message(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"), {"note": "n2"})

    run = run_of(client, tmp_path, workflows, [repeat(guard=GUARD), WRAP_UP])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
        ("wrap_up", None, "skipped"),
    ]
    polish = run["steps"][0]
    assert polish["output"] == {"pass": 2, "met": False}
    assert polish["guard_message"] == "Not clean after 2 Passes."
    assert polish["failure_reason"] is None
    assert "polish" in run["steps"][-1]["skip_reason"]
    assert [m["text"] for m in sent(push_sender) if m["event"] == "notify"] == [
        "Not clean after 2 Passes."
    ]


def test_a_guard_on_met_lets_a_repeat_that_matched_carry_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, clean("fine"), {"note": "-"})

    run = run_of(client, tmp_path, workflows, [repeat(guard=GUARD), WRAP_UP])

    assert run["state"] == "completed"
    assert run["steps"][0]["output"] == {"pass": 2, "met": True}
    assert run["steps"][0]["guard_message"] is None
    assert shape(run)[-1] == ("wrap_up", None, "succeeded")


def test_a_guard_on_met_that_matched_in_pass_1_skips_the_rest_of_the_pass_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, clean())
    stopping = {**GUARD, "when": {"met": [False]}, "otherwise": "Clean in {{ polish.pass }}."}

    run = run_of(client, tmp_path, workflows, [repeat(guard=stopping), WRAP_UP])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
        ("wrap_up", None, "skipped"),
    ]
    assert run["steps"][0]["guard_message"] == "Clean in 1."


# --- A Gate and Asking in a body --------------------------------------------------------------

APPROVE = {"id": "approve", "type": "gate", "message": "Fix it?", "answers": ["go", "stop"]}


def test_a_gate_in_a_body_asks_again_in_each_pass_and_keeps_the_answer_of_the_pass_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"))
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow([repeat(steps=[REVIEW, APPROVE, FIX])]))
    task = make_task(client, project["id"])
    run = finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)
    assert (run["state"], shape(run)[-1]) == ("at_gate", ("approve", 1, "waiting"))

    assert answer(client, run["id"], "go", "now").status_code == 200

    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "at_gate"
    assert shape(run)[1:] == [
        ("review", 1, "succeeded"),
        ("approve", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("approve", 2, "waiting"),
    ]
    first, second = (s for s in run["steps"] if s["key"] == "approve")
    assert first["output"] == {"answer": "go", "note": "now"}
    assert second["output"] is None
    assert answer(client, run["id"], "stop").status_code == 200
    run = finished(client, run["id"], timeout=60)
    assert [s["output"]["answer"] for s in run["steps"] if s["key"] == "approve"] == ["go", "stop"]


def test_a_step_in_a_body_that_asks_asks_again_in_the_next_pass(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    unsure = {
        **REVIEW,
        "output": {
            "type": "object",
            "required": ["verdict", "brief"],
            "properties": {
                "verdict": {"type": "string", "enum": ["clean", "fix", "unsure"]},
                "brief": {"type": "string"},
            },
        },
        "ask": {"when": {"verdict": ["unsure"]}, "questions": "brief"},
    }
    returns(claude, {"verdict": "unsure", "brief": "Which file?"})
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow([repeat(steps=[unsure, FIX])]))
    task = make_task(client, project["id"])
    run = finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)
    assert run["state"] == "asking" and run["asking"]["questions"] == "Which file?"
    returns(claude, needs_fix("a"), {"note": "n1"}, {"verdict": "unsure", "brief": "And now?"})
    body = {"attempt_id": run["asking"]["attempt_id"], "choice": "answer", "text": "This one."}

    assert client.post(f"/api/runs/{run['id']}/asking", json=body).status_code == 200

    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "asking"
    assert run["asking"]["questions"] == "And now?"
    assert shape(run)[1:] == [
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "waiting"),
    ]
    first = next(s for s in run["steps"] if s["key"] == "review" and s["pass_number"] == 1)
    assert [a["answer"] for a in first["attempts"]] == ["This one.", None]
    second = next(s for s in run["steps"] if s["key"] == "review" and s["pass_number"] == 2)
    assert [a["answer"] for a in second["attempts"]] == [None]


# --- Retry inside a Pass ----------------------------------------------------------------------

BOOM = {**FIX, "fails_on": {"note": ["boom"]}}


def failed_in_pass_2(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"), {"note": "boom"})
    return run_of(client, tmp_path, workflows, [repeat(3, [REVIEW, BOOM]), WRAP_UP])


def test_retry_of_a_step_that_failed_in_pass_2_carries_on_in_pass_2_and_keeps_pass_1(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = failed_in_pass_2(client, tmp_path, workflows, claude)
    assert run["state"] == "failed"
    assert shape(run)[-1] == ("fix", 2, "failed")
    before = [(s["id"], s["output"]) for s in run["steps"]]
    returns(claude, {"note": "fixed"}, clean("good now"), {"note": "-"})

    response = retry(client, run["id"])

    assert response.status_code == 200, response.text
    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
        ("review", 3, "succeeded"),
        ("fix", 3, "skipped"),
        ("wrap_up", None, "succeeded"),
    ]
    assert [(s["id"], s["output"]) for s in run["steps"][1:4]] == before[1:4]  # Pass 1 and review 2
    fix_2 = run["steps"][4]
    assert fix_2["id"] == before[4][0] and fix_2["output"] == {"note": "fixed"}
    assert [a["number"] for a in fix_2["attempts"]] == [1, 2]
    assert run["steps"][0]["output"] == {"pass": 3, "met": True}


def test_a_retry_may_raise_the_limits_of_a_step_in_a_pass(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = failed_in_pass_2(client, tmp_path, workflows, claude)
    returns(claude, {"note": "fixed"}, clean("good now"), {"note": "-"})

    response = retry(client, run["id"], limits={"usd": 9})

    assert response.status_code == 200, response.text
    run = finished(client, run["id"], timeout=60)
    fix_2 = next(s for s in run["steps"] if s["key"] == "fix" and s["pass_number"] == 2)
    first, second = fix_2["attempts"]
    assert second["limits"] == {**first["limits"], "usd": 9}


def cancelled_in_pass_2(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow([repeat(3)]))
    task = make_task(client, project["id"])
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(needs_fix("a"))]},
            {"lines": [stand_in_claude.init([]), stand_in_claude.result({"note": "n1"})]},
            {"lines": [stand_in_claude.init([])], "hang": True},
        ],
    )
    run = dispatched(client, task["id"], "flow")
    until(lambda: client.app.state.runs.look() or len(stand_in_claude.calls(claude)) >= 3)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()
    return get_run(client, run["id"])


def test_retry_of_a_run_cancelled_in_pass_2_begins_a_new_attempt_of_the_step_in_pass_2(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = cancelled_in_pass_2(client, tmp_path, workflows, claude)
    assert shape(run) == [
        ("polish", None, "cancelled"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "cancelled"),
    ]
    returns(claude, clean("fine"))

    response = retry(client, run["id"], limits={"usd": 9})

    assert response.status_code == 200, response.text
    assert get_run(client, run["id"])["steps"][0]["state"] == "running"
    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    first, second = run["steps"][3]["attempts"]
    assert (first["state"], second["number"], second["limits"]["usd"]) == ("cancelled", 2, 9)
    assert run["steps"][0]["output"] == {"pass": 2, "met": True}


def test_a_run_whose_repeat_spent_its_passes_is_not_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"), {"note": "n2"})
    run = run_of(client, tmp_path, workflows, [repeat()])

    response = retry(client, run["id"])

    assert response.status_code == 409, response.text
    assert "spent its Passes" in json.dumps(response.json())


# --- A Guard stopping the Run in and around a body --------------------------------------------

SURE = {
    **REVIEW,
    "output": {
        "type": "object",
        "required": ["verdict", "brief"],
        "properties": {
            "verdict": {"type": "string", "enum": ["clean", "fix", "unsure"]},
            "brief": {"type": "string"},
        },
    },
    "guard": {"when": {"verdict": ["clean", "fix"]}, "otherwise": "Unsure in {{ polish.pass }}."},
}


def test_a_guard_in_a_body_ends_the_run_and_skips_what_the_pass_had_still_to_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, {"verdict": "unsure", "brief": "?"})

    run = run_of(client, tmp_path, workflows, [repeat(3, [SURE, FIX]), WRAP_UP])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
        ("wrap_up", None, "skipped"),
    ]
    assert run["steps"][3]["guard_message"] == "Unsure in 2."
    assert run["steps"][0]["output"] == {"pass": 2, "met": False}
    assert run["steps"][0]["finished_at"] is not None
    assert len({(s["key"], s["pass_number"]) for s in run["steps"]}) == len(run["steps"])
    assert len(prompts(claude)) == 3


def test_a_guard_in_the_first_step_of_a_pass_skips_the_rest_of_that_pass_only(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, {"verdict": "unsure", "brief": "?"})

    run = run_of(client, tmp_path, workflows, [repeat(2, [SURE, FIX])])

    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
    ]


def test_a_guard_before_a_repeat_skips_its_body_outside_any_pass(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    before = {
        **SURE,
        "id": "before",
        "prompt": "Check.",
        "guard": {**SURE["guard"], "otherwise": "Stopped."},
    }
    returns(claude, {"verdict": "unsure", "brief": "?"})

    run = run_of(client, tmp_path, workflows, [before, repeat()])

    assert run["state"] == "completed"
    assert shape(run) == [
        ("before", None, "succeeded"),
        ("polish", None, "skipped"),
        ("review", None, "skipped"),
        ("fix", None, "skipped"),
    ]


# --- Steering and Accept inside a Pass --------------------------------------------------------


def test_a_running_step_in_pass_2_may_be_steered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", flow([repeat(3)]))
    task = make_task(client, project["id"])
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(needs_fix("a"))]},
            {"lines": [stand_in_claude.init([]), stand_in_claude.result({"note": "n1"})]},
            {"lines": [stand_in_claude.init([])], "hang": True},
        ],
    )
    run = dispatched(client, task["id"], "flow")
    until(lambda: client.app.state.runs.look() or len(stand_in_claude.calls(claude)) >= 3)
    running = until(
        lambda: next(
            (
                s
                for s in get_run(client, run["id"])["steps"]
                if s["key"] == "review" and s["pass_number"] == 2 and s["attempts"]
            ),
            None,
        )
    )

    response = client.post(
        f"/api/runs/{run['id']}/steer",
        json={"text": "Look at the tests too.", "attempt_id": running["attempts"][0]["id"]},
    )

    assert response.status_code == 200, response.text
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)


def test_a_step_in_pass_2_that_failed_for_changed_refs_is_accepted_and_the_run_carries_on(
    client: TestClient,
    git: FakeGit,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    parallel = switched_on(client, git, tmp_path)
    work = {**FIX, "changes_files": True}
    text = flow([repeat(3, [REVIEW, work])], project=parallel["name"])
    write_workflow(workflows, "flow", text)
    task = make_task(client, parallel["id"])
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(needs_fix("a"))]},
            {"lines": [stand_in_claude.init([]), stand_in_claude.result({"note": "n1"})]},
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(needs_fix("b"))]},
            {
                "lines": [stand_in_claude.init([]), stand_in_claude.result({"note": "n2"})],
                "wait_for": str(gate),
            },
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(clean())]},
        ],
    )
    run = dispatched(client, task["id"], "flow")
    until(lambda: client.app.state.runs.look() or len(stand_in_claude.calls(claude)) >= 4)
    git.make_tag(tmp_path / "repository", "v1")
    gate.touch()
    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "failed"
    assert (run["steps"][-1]["key"], run["steps"][-1]["pass_number"]) == ("fix", 2)
    assert run["steps"][-1]["failure_reason"] == "refs_changed"
    assert run["steps"][-1]["can_accept"] is True

    response = accept(client, run["id"])

    assert response.status_code == 200, response.text
    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "completed", run
    assert run["steps"][0]["output"] == {"pass": 3, "met": True}
    assert [(s["key"], s["pass_number"]) for s in run["steps"][-3:]] == [
        ("fix", 2),
        ("review", 3),
        ("fix", 3),
    ]
    assert run["steps"][-3]["accepted"] is True


# --- Keys that moved, inside a Repeat's body --------------------------------------------------


def test_a_moved_issue_key_inside_a_repeat_body_gets_the_moved_explanation(check) -> None:
    stale = {"id": "label", "type": "issue", "add": ["bug"]}

    reason = problem_of(check, [repeat(steps=[REVIEW, stale])])

    assert "only comments" in reason
    assert "Replace it with:" in reason


def test_a_moved_track_key_inside_a_repeat_body_gets_the_moved_explanation(check) -> None:
    stale = {"id": "triage", "type": "notify", "message": "hi", "track": {}}

    reason = problem_of(check, [repeat(steps=[REVIEW, stale])])

    assert "`track` is now `assess`" in reason
