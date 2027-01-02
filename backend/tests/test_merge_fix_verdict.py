# ruff: noqa: F401, F811  (the fixtures are imported, and the tests take them by name)
"""The verdict of a Merge step that Failed while its own Agent worked (ADR-0073): it is judged on
the branch as it is, so that a later commit ends it as any verdict's.
"""

import time

import pytest
from fake_github import FakeGitHub
from test_combine_steps import ended, step_of
from test_join_steps import settle
from test_merge_fixing import CANNOT, fail_the_checks
from test_merge_retest_commits import fixing_steps
from test_merge_steps import Scene
from test_merge_verdict import BUILT, CLEAN, PASSED, start, verdict
from test_merge_waiting import REPO, Clock, app_clock, clock, waits
from test_readiness import notes_of, press, run_readiness

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]


def judged(client, run_id: int) -> dict:
    """The Run once the branch was looked at, which follows the commit of its failure."""
    deadline = time.monotonic() + 60
    while (run := ended(client, run_id))["merge_verdict"]["commit"] is None:
        assert time.monotonic() < deadline, run["merge_verdict"]
        time.sleep(0.05)
    return run


@pytest.mark.parametrize("said", [CANNOT, {"nonsense": True}], ids=["gives_up", "fails"])
def test_the_commit_is_judged_and_a_later_one_ends_the_verdict(
    clock: Clock, start, github: FakeGitHub, client, said: dict
) -> None:
    ran = start(fixing_steps(), BUILT, CLEAN, PASSED)
    run = settle(client, ran.run["id"], "at_gate")
    scene = Scene(client, ran.git, github, ran.project, ran.task, run)
    waits(scene, github)
    ran.git.agent_commits = False  # the Agent commits nothing
    tested = ran.head
    fail_the_checks(scene, clock, ran.claude, said)

    done = judged(client, ran.run["id"])

    assert step_of(done, "merge")["state"] == "failed", done
    found = verdict(done)
    assert (found["ready"], found["commit"]) == (False, tested)
    assert (found["test"]["holds"], found["commits_since_review"]) == (True, [])
    assert found["reason"] == step_of(done, "merge")["failure_message"]

    ran.git.commit(ran.worktree)  # as in a Session
    shown = run_readiness(client, ran)
    assert (shown["ready"], shown["reason"], shown["moved"]) == (None, None, True)
    # As GitHub shows it once the press has pushed: the press waits for that commit's checks.
    later = ran.git.branch_head(str(ran.worktree), scene.branch)
    github.open_pull_request_on(REPO, scene.branch, head=later)
    press(client, ran)
    assert notes_of(client, ran) == []
