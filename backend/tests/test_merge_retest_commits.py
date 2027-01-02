# ruff: noqa: F401, F811  (the fixtures are imported, and the tests take them by name)
"""Which commits of a Merge step's own, made by `fix_checks`, a Retry takes as tested, and which
it has the step named by `tested` test again (ADR-0073).
"""

import pytest
from fake_github import FakeGitHub
from run_helpers import retry_run
from test_combine_steps import ended, step_of
from test_join_steps import settle
from test_merge_fixing import fail_the_checks, pushed_fix, until_step
from test_merge_retest import offer
from test_merge_steps import Scene
from test_merge_verdict import (
    BUILT,
    CLEAN,
    HOLD,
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
from test_merge_waiting import Clock, app_clock, clock, waits
from test_sync import REPO

from cdeck.github import Checks

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]


def fixed_by_the_merge_step(ran: Ran, github: FakeGitHub, clock: Clock) -> Scene:
    """A Run whose Merge step has pushed a `fix_checks` commit and waits for its checks."""
    run = settle(ran.client, ran.run["id"], "at_gate")
    scene = Scene(ran.client, ran.git, github, ran.project, ran.task, run)
    waits(scene, github)
    first_head = scene.head
    fail_the_checks(scene, clock, ran.claude)
    ran.git.agent_commits = True
    step = until_step(scene, lambda s: s["output"] and s["output"].get("head") != first_head)
    ran.git.agent_commits = False
    pushed_fix(scene, step)
    return scene


def fixing_steps() -> list[dict]:
    last = {**merge(**KEYS, fix_checks={"rounds": 1}), "id": "merge"}
    return [build(), looked(), proves(), HOLD, last]


@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_commit_of_the_merge_step_that_no_check_passed_on_is_tested_again(
    clock: Clock, start, github: FakeGitHub
) -> None:
    ran = start(fixing_steps(), BUILT, CLEAN, PASSED)
    scene = fixed_by_the_merge_step(ran, github, clock)
    done = ended(scene.client, scene.run["id"])
    assert step_of(done, "merge")["failure_reason"] == "merge_not_tested", done

    assert offer(ran)["from_key"] == "prove"


def test_a_commit_of_the_merge_step_whose_check_failed_waits_for_the_checks_again(
    clock: Clock, start, github: FakeGitHub
) -> None:
    ran = start(fixing_steps(), BUILT, CLEAN, PASSED)
    scene = fixed_by_the_merge_step(ran, github, clock)
    github.set_checks(REPO, scene.head, Checks("failed"))
    clock.advance(seconds=16)
    done = ended(scene.client, scene.run["id"])
    assert step_of(done, "merge")["failure_reason"] == "merge_check_failed", done

    assert offer(ran)["from_key"] is None


def test_a_commit_of_the_merge_step_that_its_check_passed_on_is_not_tested_again(
    clock: Clock, start, github: FakeGitHub
) -> None:
    ran = start(fixing_steps(), BUILT, CLEAN, PASSED)
    scene = fixed_by_the_merge_step(ran, github, clock)
    github.set_checks(REPO, scene.head, Checks("passed"))
    github.merge_failure = "Branch protection refused it."
    clock.advance(seconds=61)
    done = ended(scene.client, scene.run["id"])
    assert step_of(done, "merge")["failure_reason"] == "merge_refused"

    offered = offer(ran)

    assert (offered["from_key"], offered["note"]) == (None, None)


@pytest.mark.parametrize("state", ["passed", "failed"])
def test_a_retry_still_knows_the_commit_the_merge_step_made(
    clock: Clock, start, github: FakeGitHub, state: str
) -> None:
    ran = start(fixing_steps(), BUILT, CLEAN, PASSED)
    scene = fixed_by_the_merge_step(ran, github, clock)
    github.set_checks(REPO, scene.head, Checks("failed"))
    clock.advance(seconds=16)
    assert ended(scene.client, scene.run["id"])["state"] == "failed"
    github.set_checks(REPO, scene.head, Checks(state))

    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    until_step(scene, lambda s: s["checks_wait_started_at"])
    clock.advance(seconds=61)
    done = ended(scene.client, scene.run["id"])

    assert [s["key"] for s in done["steps"]].count("prove") == 1
    merged = step_of(done, "merge")
    if state == "passed":
        assert merged["state"] == "succeeded", done
        assert verdict(done)["ready"] is True
    else:
        assert merged["failure_reason"] == "merge_check_failed", done
