# ruff: noqa: F401, F811  (the `start` fixture is imported, and the tests take it by name)
"""The findings of a review after a Retry went back over records (ADR-0073, ADR-0075): an Answer
given before it says nothing of what is found after it. The Project is `alpha`, and its Steps are
named like none of cdeck's own.
"""

import pytest
from run_helpers import retry_run
from test_combine_steps import ended
from test_findings import finding
from test_gate_overruling import answer, states
from test_join_steps import settle
from test_merge_verdict import (
    BUILT,
    KEYS,
    PASSED,
    Ran,
    build,
    looked,
    merge,
    proves,
    start,
    verdict,
)

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

OVERRULE = {
    "id": "overrule",
    "type": "gate",
    "message": "Still blocked.",
    "answers": [
        {"answer": "wrong", "findings": "rejected"},
        {"answer": "defer", "findings": "deferred"},
        "go",
    ],
}
SUITE_FIRST = [build(), proves(), looked(), OVERRULE, merge(**KEYS)]
REVIEW_FIRST = [build(), looked(), proves(), OVERRULE, merge(**KEYS)]


def blocked(title: str) -> dict:
    return {"verdict": "fix", "list": [finding(1, title=title)]}


def listed(run: dict) -> list[tuple[int, str]]:
    return [(f["number"], f["title"]) for f in run["gate"]["findings"]["listed"]]


def answered(ran: Ran, run: dict, text: str, note: str = "") -> dict:
    response = answer(ran.client, run, text, note)
    assert response.status_code == 200, response.text
    return ended(ran.client, ran.run["id"])


def asked_again(ran: Ran, first: str) -> dict:
    """Give the first Answer with a commit made in a Session, Retry, and wait at the Gate."""
    run = settle(ran.client, ran.run["id"], "at_gate")
    ran.git.commit(ran.worktree)
    assert answered(ran, run, first, "Old note.")["state"] == "failed"
    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    return settle(ran.client, ran.run["id"], "at_gate")


def test_an_old_answer_does_not_overrule_what_a_new_review_finds(start) -> None:
    ran = start(SUITE_FIRST, BUILT, PASSED, blocked("First"), PASSED, blocked("Second"))

    waiting = asked_again(ran, "wrong")

    assert listed(waiting) == [(1, "Second")]
    done = answered(ran, waiting, "go")
    assert states(done)[("look", 1)][::2] == ("open", False)
    assert verdict(done)["ready"] is False


def test_a_gate_that_asks_again_lists_the_finding_you_deferred_before(start) -> None:
    ran = start(REVIEW_FIRST, BUILT, blocked("First"), PASSED, PASSED)

    waiting = asked_again(ran, "defer")

    assert listed(waiting) == [(1, "First")]
    done = answered(ran, waiting, "go")
    assert states(done)[("look", 1)][::2] == ("open", False)
    assert verdict(done)["ready"] is False


def test_the_new_answer_is_the_one_that_counts(start) -> None:
    ran = start(REVIEW_FIRST, BUILT, blocked("First"), PASSED, PASSED)

    done = answered(ran, asked_again(ran, "defer"), "wrong", "New note.")

    assert states(done)[("look", 1)] == ("rejected", "New note.", True)
    assert verdict(done)["ready"] is True
