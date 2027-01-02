"""A Merge step that waits for the checks of the commit it will merge (ADR-0042): through the HTTP
API with the fake GitHub, the fake git, and a clock the test moves.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run, retry_run
from test_combine_steps import ended, step_of
from test_gate_steps import answer
from test_join_steps import settle
from test_merge_steps import (  # noqa: F401  (fixtures)
    BUILD_GATE_MERGE,
    BUILT,
    Scene,
    kinds,
    run_of,
    task_of,
)
from test_run_restarts import restarted
from test_sync import REPO, sync
from test_tasks import make_task
from track_helpers import NO_LONGER, lanes, no_longer
from worktree_helpers import updated

from cdeck.github import Checks, FailedCheck

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]


@pytest.fixture
def scene(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
) -> Scene:
    """As in the Merge step's tests: a Run held At a Gate just before its Merge step."""
    updated(client, project["id"], merge_without_you=True)
    github.add_repo(REPO)
    task, run = run_of(client, project, workflows, claude, BUILD_GATE_MERGE)
    run = settle(client, run["id"], "at_gate")
    return Scene(client, git, github, project, task, run)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def app_clock(clock: Clock) -> Clock:
    """The app's Runs ask the time of the test's clock."""
    return clock


def look(client: TestClient) -> None:
    client.app.state.runs.look()


def the_step(client: TestClient, scene: Scene) -> dict:
    return step_of(get_run(client, scene.run["id"]), "merge")


def begin(scene: Scene) -> dict:
    """Answer the Gate and look until the Merge step is waiting or the Run ended."""
    assert answer(scene.client, scene.run["id"], "go").status_code == 200
    for _ in range(3):
        look(scene.client)
    return the_step(scene.client, scene)


def waits(scene: Scene, github: FakeGitHub, checks: Checks | None = None) -> dict:
    github.set_checks(REPO, scene.head, checks or Checks("running"))
    step = begin(scene)
    assert step["state"] == "running", step
    assert step["checks_wait_started_at"] is not None
    # The fake GitHub shows the Pull request it opened at no real commit: show it at the pushed one.
    github.open_pull_request_on(REPO, scene.branch, number_of(step), head=scene.head)
    return step


def number_of(step: dict) -> int:
    return int(step["output"]["pull_request"].rsplit("/", 1)[1])


def by_hand(github: FakeGitHub, scene: Scene, step: dict) -> None:
    github.merge_pull_request(
        REPO, scene.branch, number_of(step), head_commit=scene.head, merge_commit="a" * 40
    )


def settled(client: TestClient, scene: Scene) -> dict:
    return get_run(client, scene.run["id"])


def test_checks_that_are_running_make_the_step_wait_with_the_run_running(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    step = waits(scene, github)

    assert settled(client, scene)["state"] == "running"
    assert "merge" not in kinds(github)
    assert step["checks_seen"] is True
    assert datetime.fromisoformat(step["checks_wait_started_at"]).replace(tzinfo=UTC) == clock.now


def test_the_step_merges_at_a_later_look_once_the_checks_passed_without_pushing_again(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, client: TestClient
) -> None:
    waits(scene, github)
    pushes, opened = len(git.pushed), kinds(github).count("create_ready_pull_request")
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1
    assert len(git.pushed) == pushes
    assert kinds(github).count("create_ready_pull_request") == opened
    assert task_of(client, scene.task)["column"] == "done"


def test_a_check_that_passed_at_once_is_not_trusted_until_others_had_time_to_appear(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github, Checks("passed"))
    clock.advance(seconds=30)
    look(client)
    assert "merge" not in kinds(github)

    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("slower"),)))
    clock.advance(seconds=31)
    done = ended(client, scene.run["id"])

    assert done["state"] == "failed"
    assert step_of(done, "merge")["failure_reason"] == "merge_check_failed"
    assert "merge" not in kinds(github)


def test_a_failed_check_fails_the_step_with_its_code_at_a_later_look(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci / test"),)))
    clock.advance(seconds=16)

    done = ended(client, scene.run["id"])

    step = step_of(done, "merge")
    assert (done["state"], step["failure_reason"]) == ("failed", "merge_check_failed")
    assert "ci / test" in step["failure_message"]
    assert "merge" not in kinds(github)


def test_checks_still_running_keep_the_step_waiting_and_github_is_asked_every_15_seconds(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    asked = len(github.merged_reads)

    for _ in range(5):  # no time passes
        look(client)
    assert len(github.merged_reads) == asked
    clock.advance(seconds=14)
    look(client)
    assert len(github.merged_reads) == asked
    clock.advance(seconds=1)
    look(client)

    assert len(github.merged_reads) == asked + 1
    assert settled(client, scene)["state"] == "running"
    assert the_step(client, scene)["state"] == "running"


# --- no check appears; the limits ------------------------------------------------------------


def test_no_check_at_the_first_look_is_not_yet_none(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github, Checks("none"))

    clock.advance(seconds=59)
    look(client)

    assert the_step(client, scene)["state"] == "running"
    assert "merge" not in kinds(github)


def test_no_check_at_a_look_after_60_seconds_means_there_are_none_and_the_step_merges(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github, Checks("none"))

    clock.advance(seconds=60)
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_a_check_that_appeared_and_is_gone_is_not_none(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)  # running: seen
    github.set_checks(REPO, scene.head, Checks("none"))

    clock.advance(seconds=120)
    look(client)

    assert the_step(client, scene)["state"] == "running"
    assert "merge" not in kinds(github)


def test_checks_still_running_after_60_minutes_fail_the_step_with_a_timeout(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)

    clock.advance(minutes=59, seconds=50)
    look(client)
    assert the_step(client, scene)["state"] == "running"
    clock.advance(seconds=15)  # the next look is at 60 minutes and 5 seconds
    done = ended(client, scene.run["id"])

    step = step_of(done, "merge")
    assert (done["state"], step["failure_reason"]) == ("failed", "merge_checks_timeout")
    assert "merge" not in kinds(github)


def test_checks_that_passed_while_cdeck_was_down_are_merged_not_timed_out(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.set_checks(REPO, scene.head, Checks("passed"))

    clock.advance(hours=3)
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_a_github_that_cannot_be_asked_while_waiting_is_asked_again(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.checks_failure = "rate limited"
    clock.advance(minutes=30)
    look(client)
    assert the_step(client, scene)["state"] == "running"

    github.checks_failure = None
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done


def test_a_github_that_cannot_be_asked_for_60_minutes_fails_the_step_saying_so(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.checks_failure = "rate limited"

    clock.advance(minutes=60)
    done = ended(client, scene.run["id"])

    step = step_of(done, "merge")
    assert step["failure_reason"] == "merge_checks_unread"
    assert "could not be asked" in step["failure_message"] or step["failure_message"] is None
    assert "merge" not in kinds(github)


# --- the world changes while it waits --------------------------------------------------------


def test_a_branch_that_moved_while_waiting_fails_the_step(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, client: TestClient
) -> None:
    waits(scene, github)
    pushed = scene.head
    git.commit(Path(scene.worktree))
    github.set_checks(REPO, pushed, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_branch_moved"
    assert "merge" not in kinds(github)


def test_a_conflict_that_arose_while_waiting_fails_the_step(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, client: TestClient
) -> None:
    waits(scene, github)
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.txt"]
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_conflict"
    assert "merge" not in kinds(github)


def test_uncommitted_work_that_arose_while_waiting_fails_the_step(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    (Path(scene.worktree) / "notes.txt").write_text("not committed")
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_worktree_dirty"
    assert "merge" not in kinds(github)


def test_a_branch_that_moved_on_github_while_waiting_fails_the_step(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    step = waits(scene, github)
    github.open_pull_request_on(REPO, scene.branch, number_of(step), head="9" * 40)
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_branch_moved"
    assert "merge" not in kinds(github)


def test_a_merge_the_user_made_by_hand_while_waiting_succeeds_without_merging_again(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    step = waits(scene, github)
    by_hand(github, scene, step)
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci"),)))
    clock.advance(seconds=16)

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert "merge" not in kinds(github)
    assert task_of(client, scene.task)["column"] == "done"


def test_a_sync_while_waiting_leaves_the_task_alone(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    step = waits(scene, github)
    by_hand(github, scene, step)

    sync(client, scene.project["id"])

    assert task_of(client, scene.task)["column"] != "done"
    assert settled(client, scene)["state"] == "running"


# --- Cancel, restart, Retry, the switches -----------------------------------------------------


def test_cancel_while_waiting_merges_nothing(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)

    assert client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(minutes=5)
    look(client)

    assert settled(client, scene)["state"] == "cancelled"
    assert "merge" not in kinds(github)


def test_the_wait_survives_a_restart_with_its_original_start(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    git: FakeGit,
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    push_sender: FakePushSender,
) -> None:
    before = waits(scene, github)
    clock.advance(minutes=2)

    with restarted(tmp_path, database_file, github, git, push_sender, now=clock) as again:
        again.app.state.runs.look()
        after = step_of(get_run(again, scene.run["id"]), "merge")
        assert after["state"] == "running"
        assert after["checks_wait_started_at"] == before["checks_wait_started_at"]
        github.set_checks(REPO, scene.head, Checks("passed"))
        clock.advance(seconds=61)
        done = ended(again, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_retry_after_a_timeout_looks_afresh_and_merges_once_the_checks_passed(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    clock.advance(minutes=61)
    assert ended(client, scene.run["id"])["state"] == "failed"
    github.set_checks(REPO, scene.head, Checks("passed"))

    assert retry_run(client, scene.run["id"]).status_code == 200
    look(client)  # the new wait begins
    clock.advance(seconds=61)
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_retry_after_a_failed_check_starts_a_new_wait(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci"),)))
    clock.advance(seconds=16)
    assert ended(client, scene.run["id"])["state"] == "failed"
    github.set_checks(REPO, scene.head, Checks("running"))
    clock.advance(hours=2)

    assert retry_run(client, scene.run["id"]).status_code == 200
    look(client)
    look(client)

    step = the_step(client, scene)
    assert step["state"] == "running"
    assert datetime.fromisoformat(step["checks_wait_started_at"]).replace(tzinfo=UTC) == clock.now


def test_retry_succeeds_without_merging_again_if_the_branch_was_merged_meanwhile(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    step = waits(scene, github)
    clock.advance(minutes=61)
    assert ended(client, scene.run["id"])["state"] == "failed"
    by_hand(github, scene, step)

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert "merge" not in kinds(github)


def test_the_switch_turned_off_while_waiting_skips_the_step_and_merges_nothing(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    updated(client, scene.project["id"], merge_without_you=False)
    github.set_checks(REPO, scene.head, Checks("passed"))

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["state"] == "skipped"
    assert "merge" not in kinds(github)


def test_with_wait_for_checks_off_the_checks_are_not_read_and_the_step_merges(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    updated(client, scene.project["id"], wait_for_checks=False)
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci"),)))
    reads: list[str] = []
    real = github.checks
    github.checks = lambda repo, commit: reads.append(commit) or real(repo, commit)  # type: ignore[method-assign]

    done = scene.go()

    assert done["state"] == "completed", done
    assert not [r for r in reads if r == scene.head]
    assert kinds(github).count("merge") == 1


def test_with_wait_for_checks_off_githubs_refusal_fails_the_step_with_its_reason(
    clock: Clock, scene: Scene, github: FakeGitHub
) -> None:
    updated(scene.client, scene.project["id"], wait_for_checks=False)
    github.merge_failure = "Required status check is expected"

    step = scene.stopped("merge_refused")

    assert "Required status check" in step["failure_message"]


def test_a_sync_during_the_wait_does_not_finish_the_task_even_with_the_step_waiting(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    sync(client, scene.project["id"])
    sync(client, scene.project["id"])

    assert task_of(client, scene.task)["column"] != "done"


def test_a_waiting_step_takes_no_place_under_the_step_limit(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    client: TestClient,
    workflows: Path,
    claude: Path,
) -> None:
    from workflow_helpers import write_workflow

    waits(scene, github)
    write_workflow(
        workflows,
        "plain",
        "version: 1\nprojects: [alpha]\nsteps:\n  - {id: build, type: agent, prompt: Build.}\n",
    )
    stand_in_claude.script(claude, **BUILT)
    other = make_task(client, scene.project["id"], "other")

    run = dispatched(client, other["id"], "plain")
    for _ in range(100):
        look(client)
        if get_run(client, run["id"])["state"] == "completed":
            break
    assert get_run(client, run["id"])["state"] == "completed"
    assert the_step(client, scene)["state"] == "running"


# An Agent that says it fixed the checks, and commits nothing: its round ends the step at once.
FIXED_NOTHING = {
    "lines": [
        stand_in_claude.init(),
        stand_in_claude.result(
            {"outcome": "fixed", "summary": "Done.", "reason": "", "questions": ""}
        ),
    ]
}
FIXING = BUILD_GATE_MERGE.replace("    type: merge\n", "    type: merge\n    fix_checks: {}\n")
STILL_RUNNING = Checks("failed", (FailedCheck("ci / test"),), running=True)


@pytest.fixture
def fixing_scene(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
) -> Scene:
    """As `scene`, with a Merge step that has `fix_checks`."""
    updated(client, project["id"], merge_without_you=True)
    github.add_repo(REPO)
    task, run = run_of(client, project, workflows, claude, FIXING)
    run = settle(client, run["id"], "at_gate")
    return Scene(client, git, github, project, task, run)


def test_with_fix_checks_a_failure_keeps_the_step_waiting_while_another_check_runs(
    clock: Clock, fixing_scene: Scene, github: FakeGitHub, client: TestClient, claude: Path
) -> None:
    waits(fixing_scene, github)
    github.set_checks(REPO, fixing_scene.head, STILL_RUNNING)
    clock.advance(seconds=16)
    look(client)

    assert settled(client, fixing_scene)["state"] == "running"
    assert the_step(client, fixing_scene)["state"] == "running"

    github.set_checks(
        REPO, fixing_scene.head, Checks("failed", (FailedCheck("ci / test"), FailedCheck("lint")))
    )
    stand_in_claude.script(claude, **FIXED_NOTHING)
    clock.advance(seconds=16)
    done = ended(client, fixing_scene.run["id"])

    step = step_of(done, "merge")
    assert (done["state"], step["failure_reason"]) == ("failed", "merge_check_failed")
    assert step["failure_message"].endswith("Failed:\nci / test\nlint")
    assert "merge" not in kinds(github)


def test_with_fix_checks_the_wait_limit_with_checks_still_running_gives_up_and_starts_no_round(
    clock: Clock, fixing_scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(fixing_scene, github)
    github.set_checks(REPO, fixing_scene.head, STILL_RUNNING)
    clock.advance(minutes=61)

    done = ended(client, fixing_scene.run["id"])

    step = step_of(done, "merge")
    assert (done["state"], step["failure_reason"]) == ("failed", "merge_check_failed")
    assert "ci / test" in step["failure_message"]
    assert step["attempts"] == []


def test_without_fix_checks_the_step_fails_at_the_first_failed_check(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    github.set_checks(REPO, scene.head, STILL_RUNNING)
    clock.advance(seconds=16)

    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_check_failed"


def test_a_merged_step_has_an_empty_fixes_in_its_output(
    clock: Clock, fixing_scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(fixing_scene, github)
    github.set_checks(REPO, fixing_scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, fixing_scene.run["id"])

    assert step_of(done, "merge")["output"]["fixes"] == []


@pytest.mark.parametrize("how", NO_LONGER)
def test_a_track_that_stops_allowing_it_while_the_step_waits_merges_nothing(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    git: FakeGit,
    client: TestClient,
    how: str,
) -> None:
    lanes(client, scene.project["id"])
    waits(scene, github)
    pushes = len(git.pushed)
    no_longer(client, scene.project["id"], how)
    github.set_checks(REPO, scene.head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    assert step["state"] == "skipped", step
    assert "Track" in step["skip_reason"]
    assert "merge" not in kinds(github) and len(git.pushed) == pushes
