# ruff: noqa: F811  (the `scene` fixtures are imported, and the tests take them by name)
"""A Merge step looked at directly (ADR-0054): `MERGE.look` against a test context, the fake
GitHub, the fake git and a clock the test moves. No HTTP once the Run is at its Merge step, no
supervisor and nothing patched on `Runs`.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from run_helpers import get_run
from sqlmodel import Session, select
from step_context import StepContext
from test_gate_steps import answer
from test_merge_fixing import FAILED, FIXED, scene  # noqa: F401
from test_merge_steps import Scene, kinds
from test_merge_waiting import REPO, Clock, number_of
from test_merge_waiting import scene as plain_scene  # noqa: F401

from cdeck.github import Checks
from cdeck.workflows.merge_step import MERGE
from cdeck.workflows.models import Attempt, Run, Step

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]


class Looking:
    """A test context with the clock, and a look at the Merge step of the Scene's Run."""

    def __init__(self, scene: Scene, clock: Clock) -> None:
        self.scene, self.clock = scene, clock
        self.ctx = StepContext(scene.client, now=clock)
        self.engine = scene.client.app.state.engine
        # The Gate is answered over HTTP, as a user does: the Run then stands at its Merge step.
        assert answer(scene.client, scene.run["id"], "go").status_code == 200

    def look(self) -> bool:
        with Session(self.engine) as db:
            run, step = self.rows(db)
            return MERGE.look(self.ctx, db, run, step)

    def rows(self, db: Session) -> tuple[Run, Step]:
        run = db.get_one(Run, self.scene.run["id"])
        [step] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "merge"))
        return run, step

    def step(self) -> Step:
        with Session(self.engine) as db:
            step = self.rows(db)[1]
            db.expunge(step)
            return step


@pytest.fixture
def clock() -> Clock:
    """Only the test's own StepContext asks it the time; the app's Runs keep the real clock."""
    return Clock()


@pytest.fixture
def looking(plain_scene: Scene, clock: Clock) -> Looking:
    return Looking(plain_scene, clock)


@pytest.fixture
def fixing(scene: Scene, clock: Clock) -> Looking:
    return Looking(scene, clock)


def test_a_look_at_pending_checks_records_the_wait_and_merges_nothing(
    looking: Looking, github: FakeGitHub
) -> None:
    scene = looking.scene
    github.set_checks(REPO, scene.head, Checks("running"))

    assert looking.look() is True

    step = looking.step()
    assert step.checks_wait_started_at is not None
    assert step.checks_looked_at is not None
    assert step.checks_wait_started_at.replace(tzinfo=looking.clock.now.tzinfo) == looking.clock.now
    assert step.state == "running"
    assert "merge" not in kinds(github)
    assert get_run(scene.client, scene.run["id"])["state"] == "running"


def test_a_look_within_fifteen_seconds_asks_github_nothing_and_a_later_one_merges_on_passed_checks(
    looking: Looking, github: FakeGitHub
) -> None:
    scene = looking.scene
    github.set_checks(REPO, scene.head, Checks("running"))
    looking.look()
    github.open_pull_request_on(REPO, scene.branch, pull_request_of(looking), head=scene.head)
    github.set_checks(REPO, scene.head, Checks("passed"))
    looking.clock.advance(seconds=14)
    assert looking.look() is False
    assert "merge" not in kinds(github)

    looking.clock.advance(seconds=47)  # past the time others have to show their checks
    assert looking.look() is True

    assert kinds(github).count("merge") == 1
    step = looking.step()
    assert step.state == "succeeded"
    assert step.finish_owed is True


def test_failed_checks_of_a_step_with_fix_checks_make_a_round_and_the_fix_is_merged(
    fixing: Looking, github: FakeGitHub, git: FakeGit
) -> None:
    scene = fixing.scene
    github.set_checks(REPO, scene.head, Checks("running"))
    fixing.look()
    number = pull_request_of(fixing)
    first_head = scene.head
    github.open_pull_request_on(REPO, scene.branch, number, head=first_head)
    github.set_checks(REPO, first_head, FAILED)
    fixing.clock.advance(seconds=16)

    assert fixing.look() is True  # Waiting -> Fix: the round is to begin

    step = fixing.step()
    assert step.checks_wait_started_at is None
    assert step.output["fixing"]["waits"] is True
    assert "merge" not in kinds(github)

    # The round's Attempt is what the Agent did: a commit on the branch, which is pushed next.
    git.commit(Path(scene.worktree))
    fixed_head = scene.head
    assert fixed_head != first_head
    with Session(fixing.engine) as db:
        run, step = fixing.rows(db)
        attempt = Attempt(step_id=step.id, number=1, state="running", directory=scene.worktree)
        MERGE.attempt_ended(fixing.ctx, db, run, step, attempt, FIXED, None)
        db.commit()
    assert fixing.step().output["fixes"][0]["commit"] == fixed_head

    assert fixing.look() is True  # the fix is pushed and its checks awaited
    assert (scene.worktree, scene.branch) in git.pushed
    github.open_pull_request_on(REPO, scene.branch, number, head=fixed_head)
    github.set_checks(REPO, fixed_head, Checks("passed"))
    fixing.clock.advance(seconds=61)

    assert fixing.look() is True  # Fix -> Merged

    done = fixing.step()
    assert done.state == "succeeded"
    assert done.output["head"] == fixed_head
    assert kinds(github).count("merge") == 1
    assert kinds(github).count("create_ready_pull_request") == 1


def pull_request_of(looking: Looking) -> int:
    return number_of({"output": looking.step().output})
