"""A Repeat step (ADR-0063): the file's rules for it, and a Run of it in Passes."""

import json
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, wait_for_calls
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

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


def flow(steps: list[dict], version: int = 2) -> str:
    return yaml.safe_dump({"version": version, "projects": ["mine"], "steps": steps})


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
    sequence = [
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


def test_a_run_that_failed_in_a_repeat_is_not_retried_yet(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), {"note": "n1"}, needs_fix("b"), {"note": "n2"})
    run = run_of(client, tmp_path, workflows, [repeat()])

    response = client.post(f"/api/runs/{run['id']}/retry", json={})

    assert response.status_code == 409, response.text
    assert "Repeat" in json.dumps(response.json())
