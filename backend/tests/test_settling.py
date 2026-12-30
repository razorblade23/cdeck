"""`settles` (ADR-0075): a fixer says of each tidy-up whether it fixed it or disputes it, and the
findings list shows that without another review. A Project with no git repository, no GitHub and
no tests.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
import test_repeat_steps
from fastapi.testclient import TestClient
from test_findings import agent, finding, gives, review
from test_repeat_steps import prompts, returns, run_of

check = test_repeat_steps.check  # the fixture


def tidy(step_id: str = "tidy", settles: str = "review", **more) -> dict:
    return {
        "id": step_id,
        "type": "agent",
        "changes_files": False,
        "prompt": "Fix the tidy-ups.",
        "settles": {"findings": settles, "from": "answers"},
        "output": {
            "type": "object",
            "properties": {"answers": {"type": "array"}},
        },
        **more,
    }


def tidy_up(number: int, **more) -> dict:
    return finding(number, grade="tidy_up", basis="none", title=f"Smell {number}", **more)


def said(number: int, result: str = "fixed", reason: str = "") -> dict:
    return {"number": number, "result": result, "reason": reason}


def states(run: dict, step_key: str = "review") -> list[tuple[int, str, bool, str]]:
    [one] = [s for s in run["findings"] if s["step_key"] == step_key]
    return [(f["number"], f["state"], f["not_fixed"], f["reason"]) for f in one["findings"]]


# --- The file ---------------------------------------------------------------------------------


def test_an_agent_step_may_settle_the_list_of_an_earlier_step(check) -> None:
    entry = check([review(), tidy()])

    assert entry["usable"] is True, entry


ANSWERS = {"type": "object", "properties": {"answers": {"type": "array"}}}


@pytest.mark.parametrize(
    "steps, words",
    [
        ([review(), tidy(settles="nobody")], "no earlier step with `findings`"),
        ([agent("review", "Look."), tidy()], "no earlier step with `findings`"),
        ([tidy(), review()], "no earlier step with `findings`"),
        ([review(), tidy(settles="tidy")], "no earlier step with `findings`"),
        ([review(), tidy(output={"type": "object"})], "must be an array field"),
        (
            [
                review(),
                tidy(output={"type": "object", "properties": {"answers": {"type": "string"}}}),
            ],
            "must be an array field",
        ),
        (
            [
                review(),
                tidy(
                    output={
                        "type": "object",
                        "properties": {"answers": {"type": "array", "items": {}}},
                    }
                ),
            ],
            "cdeck fills in",
        ),
        ([review(), tidy(findings="answers", output=ANSWERS)], "`findings` names that field"),
        ([review(), tidy(settles={"findings": "review"})], "settles"),
        ([review(), {**tidy(), "settles": {"from": "answers"}}], "settles"),
        (
            [review(), {"id": "n", "type": "notify", "message": "x", "settles": {}}],
            "settles",
        ),
        (
            [
                review(),
                {
                    "id": "m",
                    "type": "model",
                    "prompt": "x",
                    "settles": {"findings": "review", "from": "answers"},
                    "output": ANSWERS,
                },
            ],
            "settles",
        ),
    ],
)
def test_wrong_use_of_the_key_is_refused_with_a_reason(check, steps: list, words: str) -> None:
    entry = check(steps)

    assert entry["usable"] is False
    assert words in entry["unusable_reason"]


# --- The Run ----------------------------------------------------------------------------------


def test_the_agent_is_given_the_shape_of_an_answer_and_must_return_the_field(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, gives(tidy_up(1)), {"answers": []})

    run = run_of(client, tmp_path, workflows, [review(), tidy()])

    assert run["state"] == "completed", run
    argv = stand_in_claude.calls(claude)[-1]["argv"]
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["required"] == ["answers"]
    items = schema["properties"]["answers"]["items"]
    assert items["required"] == ["number", "result", "reason"]
    assert items["additionalProperties"] is False
    assert items["properties"]["result"]["enum"] == ["fixed", "disputed"]


def test_the_fixers_word_counts_for_the_open_tidy_ups_only(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    listed = gives(
        tidy_up(1),
        tidy_up(2),
        tidy_up(3),
        finding(4),
        tidy_up(5, state="rejected", reason="Meant so"),
    )
    answers = [
        said(1),
        said(2, "disputed", "The comment is right"),
        said(4),
        said(5),
        said(9),
    ]
    returns(claude, listed, {"answers": answers}, {})

    run = run_of(
        client,
        tmp_path,
        workflows,
        [review(), tidy(), agent("after", "{{ review.findings }}")],
    )

    assert run["state"] == "completed", run
    assert states(run) == [
        (1, "fixed", False, ""),
        (2, "rejected", False, "The comment is right"),
        (3, "open", True, ""),
        (4, "open", False, ""),
        (5, "rejected", False, "Meant so"),
    ]
    # A later step's text reads the same list.
    told = prompts(claude)[-1]
    assert "#1 tidy_up, fixed: Smell 1" in told
    assert "#2 tidy_up, rejected: Smell 2" in told
    assert "Reason: The comment is right" in told
    assert "#3 tidy_up, open: Smell 3" in told
    assert "#4 blocking, open:" in told


def test_a_newer_list_of_the_review_stands_over_an_earlier_settling(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    again = {
        "id": "polish",
        "type": "repeat",
        "max": 2,
        "until": {"value": "review.verdict", "in": ["clean"]},
        "steps": [review(), tidy("fix")],
    }
    returns(
        claude,
        gives(tidy_up(1)),
        {"answers": [said(1)]},
        gives(tidy_up(1), verdict="clean"),
    )

    run = run_of(client, tmp_path, workflows, [again])

    assert run["state"] == "completed", run
    assert states(run) == [(1, "open", False, "")]


def test_a_fixer_that_failed_settles_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    step = tidy(
        output={
            "type": "object",
            "required": ["outcome"],
            "properties": {
                "outcome": {"type": "string", "enum": ["done", "blocked"]},
                "answers": {"type": "array"},
            },
        },
        fails_on={"outcome": ["blocked"]},
    )
    returns(claude, gives(tidy_up(1)), {"outcome": "blocked", "answers": [said(1)]})

    run = run_of(client, tmp_path, workflows, [review(), step])

    assert run["state"] == "failed", run
    assert states(run) == [(1, "open", False, "")]


def test_a_review_that_was_skipped_leaves_nothing_to_settle(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    look = agent("work", "Work.") | {
        "output": {
            "type": "object",
            "required": ["look"],
            "properties": {"look": {"type": "string", "enum": ["yes", "no"]}},
        }
    }
    skipped = review(when={"value": "work.look", "in": ["yes"]})
    returns(claude, {"look": "no"}, {"answers": [said(1)]})

    run = run_of(client, tmp_path, workflows, [look, skipped, tidy()])

    assert run["state"] == "completed", run
    assert run["findings"] == []
