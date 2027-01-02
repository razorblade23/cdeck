# ruff: noqa: F401, F811  (the `start` fixture is imported, and the tests take it by name)
"""A Retry of a Failed Merge step whose branch has moved since the step named by `tested` ran goes
back to that step (ADR-0073): through the HTTP API with the fake git and GitHub and
`stand_in_claude`. The Project is `alpha`, and its Steps are named like none of cdeck's own.
"""

import pytest
from run_helpers import get_run, retry_run
from test_combine_steps import ended, step_of
from test_join_steps import settle
from test_merge_steps import kinds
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
    standard,
    start,
    verdict,
)

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

FAILED = {"result": "failed"}
GUARDED = {"guard": {"when": {"result": ["passed"]}, "otherwise": "The proof failed."}}


def records(run: dict, key: str) -> list[dict]:
    return [step for step in run["steps"] if step["key"] == key]


def retried(ran: Ran) -> dict:
    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    return ended(ran.client, ran.run["id"])


def offer(ran: Ran) -> dict:
    return get_run(ran.client, ran.run["id"])["retry"]


def commits_once(ran: Ran) -> None:
    """Have the next Attempt that changes files commit once, while it is at work."""
    ran.git.agent_commits = False
    before = ran.git.ignore_rules

    def ignore_rules(directory: str) -> dict[str, str]:
        ran.git.ignore_rules = before
        ran.git.commit(ran.worktree)
        return before(directory)

    ran.git.ignore_rules = ignore_rules


def test_a_branch_moved_since_the_suite_ran_is_tested_again_and_then_merged(start) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, FAILED, PASSED)
    ended(ran.client, ran.run["id"])
    ran.git.commit(ran.worktree)
    mended = ran.head

    offered = offer(ran)
    assert (offered["offered"], offered["step_key"], offered["from_key"]) == (True, "ship", "prove")
    assert "`prove` runs again" in offered["note"]
    done = retried(ran)

    assert done["state"] == "completed", done
    assert [s["state"] for s in records(done, "prove")] == ["succeeded", "succeeded"]
    assert [s["replaced"] for s in records(done, "prove")] == [True, False]
    assert [s["state"] for s in records(done, "ship")] == ["failed", "succeeded"]
    assert records(done, "ship")[-1]["output"]["head"] == mended
    assert (verdict(done)["ready"], verdict(done)["test"]["commit"]) == (True, mended)
    assert len(records(done, "craft")) == 1


def test_a_gate_after_the_suite_asks_again(start) -> None:
    steps = [build(), looked(), proves(), HOLD, merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED, PASSED)
    settle(ran.client, ran.run["id"], "at_gate")
    ran.git.commit(ran.worktree)
    ran.go()

    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    waiting = settle(ran.client, ran.run["id"], "at_gate")

    assert [s["state"] for s in records(waiting, "hold")] == ["succeeded", "waiting"]
    assert "merge" not in kinds(ran.github)
    done = ran.go()
    assert done["state"] == "completed", done
    assert verdict(done)["ready"] is True


def test_a_suite_that_fails_again_leaves_the_run_not_ready(start) -> None:
    steps = [build(), looked(), proves(**GUARDED), HOLD, merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED, FAILED)
    settle(ran.client, ran.run["id"], "at_gate")
    ran.git.commit(ran.worktree)
    ran.go()

    done = retried(ran)

    assert done["state"] == "completed", done
    assert (verdict(done)["ready"], verdict(done)["code"]) == (False, "stopped_by_guard")
    assert verdict(done)["reason"] == "The proof failed."
    assert "merge" not in kinds(ran.github)


def test_a_second_retry_starts_from_where_the_second_try_ended(start) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, FAILED, FAILED)
    ended(ran.client, ran.run["id"])
    ran.git.commit(ran.worktree)
    done = retried(ran)

    assert [s["state"] for s in records(done, "ship")] == ["failed", "failed"]
    offered = offer(ran)
    assert (offered["step_key"], offered["from_key"], offered["note"]) == ("ship", None, None)


def test_a_branch_that_did_not_move_is_retried_as_before(start) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, FAILED)
    ended(ran.client, ran.run["id"])

    offered = offer(ran)
    assert (offered["step_key"], offered["from_key"], offered["note"]) == ("ship", None, None)
    done = retried(ran)

    assert step_of(done, "ship")["failure_reason"] == "merge_not_tested", done
    assert len(records(done, "prove")) == 1


def test_a_commit_the_suite_step_made_is_not_a_move_since_it_ran(start) -> None:
    steps = [build(), looked(), HOLD, proves(changes_files=True), merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED)
    settle(ran.client, ran.run["id"], "at_gate")
    commits_once(ran)
    ran.go()

    offered = offer(ran)
    assert (offered["from_key"], offered["note"]) == (None, None)
    done = retried(ran)

    assert step_of(done, "ship")["failure_reason"] == "merge_not_tested", done
    assert len(records(done, "prove")) == 1


def test_without_tested_a_moved_branch_is_merged_as_it_stands(start) -> None:
    steps = [build(), looked(), HOLD, merge(reviewed="look.verdict")]
    ran = start(steps, BUILT, CLEAN)
    settle(ran.client, ran.run["id"], "at_gate")
    ran.git.commit(ran.worktree)
    ran.go()
    mended = ran.head

    assert offer(ran)["from_key"] is None
    done = retried(ran)

    assert records(done, "ship")[-1]["output"]["head"] == mended, done
    assert len(records(done, "hold")) == 1


def test_a_suite_inside_a_repeat_is_not_run_again_and_the_retry_says_so(start) -> None:
    round_ = {
        "id": "rounds",
        "type": "repeat",
        "max": 2,
        "until": {"value": "prove.result", "in": ["passed", "failed"]},
        "steps": [proves()],
    }
    ran = start([build(), looked(), round_, merge(**KEYS)], BUILT, CLEAN, FAILED)
    ended(ran.client, ran.run["id"])
    ran.git.commit(ran.worktree)

    offered = offer(ran)
    assert (offered["offered"], offered["from_key"]) == (True, None)
    assert "merge by hand" in offered["note"]
    done = retried(ran)

    failed = records(done, "ship")[-1]
    assert failed["failure_reason"] == "merge_not_tested", done
    assert "inside a Repeat" in failed["failure_message"]
    assert "merge by hand" in failed["failure_message"]
    assert len(records(done, "prove")) == 1
    assert "merge" not in kinds(ran.github)


def test_the_limits_of_a_retry_are_those_of_the_step_that_runs_again(start) -> None:
    steps = [build(), looked(), proves(limits={"usd": 2}), merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, FAILED, PASSED)
    ended(ran.client, ran.run["id"])
    ran.git.commit(ran.worktree)

    offered = offer(ran)
    assert offered["base_limits"]["usd"] == 2
    assert "usd" in offered["limit_names"]
    assert retry_run(ran.client, ran.run["id"], {"limits": {"usd": 7}}).status_code == 200
    done = ended(ran.client, ran.run["id"])

    assert records(done, "prove")[-1]["attempts"][-1]["limits"]["usd"] == 7, done
    assert done["state"] == "completed", done
