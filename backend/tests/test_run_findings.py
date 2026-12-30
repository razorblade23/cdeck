"""The findings of a Run as its page is given them (T-1160): each step's latest list, never merged,
for a Run whose Workflow has a `findings` key. A Project with no git repository, no GitHub and no
tests.
"""

from pathlib import Path

import test_repeat_steps
from fastapi.testclient import TestClient
from test_findings import agent, finding, gives, review
from test_repeat_steps import returns, run_of

check = test_repeat_steps.check  # the fixture


def test_each_steps_list_is_that_of_its_latest_pass_and_lists_are_never_merged(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    again = {
        "id": "polish",
        "type": "repeat",
        "max": 2,
        "until": {"value": "review.verdict", "in": ["clean"]},
        "steps": [review(), agent("fix", "Fix.")],
    }
    deferred = finding(
        2,
        grade="other",
        state="deferred",
        reason="Not part of this Task",
        trigger="t",
        path="p",
        outcome="o",
    )
    returns(
        claude,
        gives(finding(1)),
        {},
        gives(finding(1, state="fixed"), deferred, verdict="clean"),
        # The second step reports the same fault: it is listed again.
        gives(finding(1)),
    )

    run = run_of(client, tmp_path, workflows, [again, review("pages")])

    assert run["state"] == "completed", run
    review_list, pages_list = run["findings"]
    assert (review_list["step_key"], review_list["pass_number"]) == ("review", 2)
    assert [(f["number"], f["state"]) for f in review_list["findings"]] == [
        (1, "fixed"),
        (2, "deferred"),
    ]
    second = review_list["findings"][1]
    made = second.pop("task")
    assert second == deferred | {"not_fixed": False, "overruled": False} and not made["covers"]
    assert (pages_list["step_key"], pages_list["pass_number"]) == ("pages", None)
    assert [(f["title"], f["state"]) for f in pages_list["findings"]] == [
        ("Total is wrong", "open")
    ]


def test_a_run_with_the_key_and_no_list_yet_has_an_empty_one_and_a_run_without_has_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    gate = {"id": "go", "type": "gate", "message": "Start?", "answers": ["go", "no"]}

    run = run_of(client, tmp_path, workflows, [gate, review()])

    assert run["state"] == "at_gate", run
    assert run["findings"] == []


def test_a_run_of_a_workflow_without_the_key_has_no_findings(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, {})

    run = run_of(client, tmp_path, workflows, [agent("a", "Work.")])

    assert run["state"] == "completed", run
    assert run["findings"] is None
