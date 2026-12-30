"""A list in a Repeat step's `until`, and `last_pass: check_only` (ADR-0080). The Projects here
have no GitHub repo and no tests of their own.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_repeat_steps import FIX, REVIEW, clean, flow, needs_fix, returns, run_of, shape
from test_workflow_error_location import validate

from cdeck.workflows import step_reads, step_sentences

LOOK = {
    "id": "look",
    "type": "agent",
    "changes_files": False,
    "prompt": "Look.",
    "output": {
        "type": "object",
        "required": ["seen"],
        "properties": {
            "seen": {"type": "string", "enum": ["fine", "broken"]},
            "extra": {"type": "string", "enum": ["yes", "no"]},
        },
    },
}
CLEAN = {"value": "review.verdict", "in": ["clean"]}
SEEN = {"value": "look.seen", "in": ["fine"]}
# `look` runs only where the review calls for it, so a later Pass may Skip it.
LOOK_IF_FIX = {**LOOK, "when": {"value": "review.verdict", "in": ["fix"]}}
AFTER = {"id": "after", "type": "notify", "message": "Past the Repeat: {{ polish.met }}."}
PLAIN_FIX = {**FIX, "prompt": "Fix."}


def seen(value: str = "fine") -> dict:
    return {"seen": value}


def note() -> dict:
    return {"note": "n"}


def loop(until, *body: dict, max_: int = 2, **more) -> dict:
    steps = list(body) or [REVIEW, LOOK, FIX]
    return {"id": "polish", "type": "repeat", "max": max_, "until": until, "steps": steps, **more}


@pytest.fixture
def check(client: TestClient, tmp_path: Path, workflows: Path):
    """The validator's answer for a file of these Steps, whose version is 2 unless said."""
    make_project(client, tmp_path, "mine")
    return lambda steps, version=2: validate(client, workflows, flow(steps, version))


# --- The file ---------------------------------------------------------------------------------


@pytest.mark.parametrize("until", [CLEAN, [CLEAN], [CLEAN, SEEN]])
def test_until_takes_one_value_or_a_list(check, until) -> None:
    assert check([loop(until)])["error"] is None


def test_last_pass_check_only_is_accepted(check) -> None:
    assert check([loop(CLEAN, last_pass="check_only")])["error"] is None


@pytest.mark.parametrize(
    ("until", "why", "field"),
    [
        ([], "non-empty", ["until"]),
        ("review.verdict", "object", ["until"]),
        ([CLEAN, {"value": "look.seen"}], "'in' is a required", ["until", 1, "in"]),
        ([CLEAN, {**SEEN, "more": 1}], "'more' was unexpected", ["until", 1]),
        ([CLEAN, [SEEN]], "object", ["until", 1]),
        ([CLEAN, {**SEEN, "value": "nobody.seen"}], "not one of its Steps", ["until", 1, "value"]),
        ([CLEAN, {**SEEN, "value": "look.other"}], "`enum`", ["until", 1, "value"]),
        ([CLEAN, {**SEEN, "in": ["fine", "odd"]}], "'odd'", ["until", 1, "in", 1]),
    ],
)
def test_a_wrong_until_is_refused_with_a_reason(check, until, why: str, field: list) -> None:
    answered = check([loop(until)])

    assert why in (answered["error"] or ""), answered
    assert answered["location"] == {"step": [0], "field": field}


def test_another_last_pass_is_refused(check) -> None:
    answered = check([loop(CLEAN, last_pass="fix_too")])

    assert "check_only" in answered["error"]
    assert answered["location"] == {"step": [0], "field": ["last_pass"]}


@pytest.mark.parametrize("repeat", [loop([CLEAN, SEEN]), loop(CLEAN, last_pass="check_only")])
def test_a_version_1_file_with_a_list_or_last_pass_is_refused(check, repeat: dict) -> None:
    assert "Use version 2" in check([repeat], version=1)["error"]


def test_after_the_repeat_the_steps_up_to_the_last_one_until_names_may_be_read(check) -> None:
    def reading(of: str) -> list[dict]:
        tell = {"id": "tell", "type": "notify", "message": "{{ " + of + " }}"}
        return [loop([SEEN, CLEAN]), tell]

    assert check(reading("look.seen"))["error"] is None
    assert "fix.note" in check(reading("fix.note"))["error"]


def test_the_editors_reads_and_sentences_cover_a_list() -> None:
    document = {"version": 2, "projects": ["mine"], "steps": [loop([CLEAN, SEEN])]}

    reading, _ = step_reads.reads(document)

    assert reading["polish"] == ["review", "look"]
    assert step_sentences.sentences(document)["polish"] == (
        "Runs its Steps again until review.verdict and look.seen, at most 2 times."
    )


# --- A Run ------------------------------------------------------------------------------------


def test_all_of_the_list_must_match_for_the_repeat_to_end(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, clean(), seen("broken"), note(), clean(), seen(), note())

    run = run_of(client, tmp_path, workflows, [loop([CLEAN, SEEN])])

    assert run["state"] == "completed", run
    assert shape(run)[1:] == [
        ("review", 1, "succeeded"),
        ("look", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("look", 2, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    assert run["steps"][0]["output"] == {"pass": 2, "met": True}
    assert "review.verdict and look.seen matched" in run["steps"][-1]["skip_reason"]


def test_what_a_step_found_keeps_the_loop_open_though_it_was_not_asked_again(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), seen("broken"), note(), clean(), note())
    repeat = loop([CLEAN, SEEN], REVIEW, LOOK_IF_FIX, FIX, last_pass="check_only")

    run = run_of(client, tmp_path, workflows, [repeat, AFTER])

    assert run["state"] == "completed", run
    assert shape(run)[4:] == [
        ("review", 2, "succeeded"),
        ("look", 2, "skipped"),
        ("fix", 2, "skipped"),
        ("after", None, "succeeded"),
    ]
    assert run["steps"][0]["output"] == {"pass": 2, "met": False}


@pytest.mark.parametrize("until", [[CLEAN, SEEN], SEEN])
def test_a_step_with_no_output_counts_as_matching_and_is_checked_once_skipped(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, until
) -> None:
    returns(claude, clean())

    run = run_of(client, tmp_path, workflows, [loop(until, REVIEW, LOOK_IF_FIX, FIX)])

    assert run["state"] == "completed", run
    assert shape(run)[1:] == [
        ("review", 1, "succeeded"),
        ("look", 1, "skipped"),
        ("fix", 1, "skipped"),
    ]
    assert run["steps"][0]["output"] == {"pass": 1, "met": True}


def test_an_output_that_lacks_the_field_does_not_match(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, seen(), note())
    until = {"value": "look.extra", "in": ["yes"]}

    run = run_of(
        client, tmp_path, workflows, [loop(until, LOOK, PLAIN_FIX, max_=1, last_pass="check_only")]
    )

    assert run["steps"][0]["output"] == {"pass": 1, "met": False}


def test_check_only_ends_the_last_pass_at_the_check_and_the_run_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"), note(), needs_fix("b"), note())

    run = run_of(
        client, tmp_path, workflows, [loop(CLEAN, REVIEW, FIX, last_pass="check_only"), AFTER]
    )

    assert run["state"] == "completed", run
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
        ("after", None, "succeeded"),
    ]
    assert run["steps"][0]["output"] == {"pass": 2, "met": False}
    assert "review.verdict didn't match in the last Pass" in run["steps"][4]["skip_reason"]


def test_check_only_leaves_the_end_to_a_guard_on_met(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, needs_fix("a"))
    guard = {"when": {"met": [True]}, "otherwise": "Not clean."}
    repeat = loop(CLEAN, REVIEW, FIX, max_=1, last_pass="check_only", guard=guard)

    run = run_of(client, tmp_path, workflows, [repeat, AFTER])

    assert run["state"] == "completed", run
    assert shape(run) == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
        ("after", None, "skipped"),
    ]
    assert run["steps"][0]["output"] == {"pass": 1, "met": False}
