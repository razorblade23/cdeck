"""The race rules of a step's transaction, tested once at the RunContext (ADR-0054), and an Issue
step run directly against a test context.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import approved_text
from sqlmodel import Session, select
from step_context import StepContext
from test_cancel_retry import cancelled, retried
from test_delegate_steps import delegating
from test_gate_steps import answer
from test_issue_steps import issue_run

from cdeck.workflows import delegating as delegating_module
from cdeck.workflows import files
from cdeck.workflows.branch_merging import branch as combine_branch
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import RunContext, _RunEnded


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


def an_issue_step(client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path) -> dict:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    return run


def rows(client: TestClient, db: Session, run: dict) -> tuple[Run, Step]:
    [step] = db.exec(select(Step).where(Step.run_id == run["id"]))
    return db.get_one(Run, run["id"]), step


def test_the_runs_implement_the_context(ctx: StepContext) -> None:
    context: RunContext = ctx
    assert context.git is not None


def test_relock_is_true_for_a_look_nothing_has_disturbed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        look = ctx.begin_look(step)
        db.commit()

        assert ctx.relock(db, row, step, look) is True
        db.rollback()


def test_relock_is_false_and_rolls_back_when_the_run_is_cancelled_in_the_outside_part(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        look = ctx.begin_look(step)
        db.commit()
        cancelled(client, run)

        assert ctx.relock(db, row, step, look) is False
        assert not db.in_transaction()


def test_relock_is_false_when_the_step_is_retried_in_the_outside_part(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        look = ctx.begin_look(step)
        db.commit()
        cancelled(client, run)
        retried(client, run, approved=_approval())  # running again, its Step begun anew

        assert ctx.relock(db, row, step, look) is False
        assert not db.in_transaction()
        assert db.get_one(Run, run["id"]).state in ("queued", "running")  # the Run goes on


def a_combine_record() -> dict:
    return {
        "branch": "task-1",
        "worktree": "/nowhere",
        "start": "a1",
        "left_at": "a1",
        "merges": [],
        "combined": [],
        "left_out": [],
        "waits": False,
        "open": False,
        "resolved": [],
        "seen": [],
    }


def test_a_combine_save_goes_on_for_a_look_nothing_has_disturbed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        look = ctx.begin_look(step)

        assert combine_branch.save(ctx, db, row, step, look, **a_combine_record()) is True

    with Session(client.app.state.engine) as db:
        assert rows(client, db, run)[1].combining is not None


def test_a_combine_save_is_dropped_when_the_step_is_retried_after_it_commits(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    commit = ctx.commit

    def commit_then_retry(db: Session) -> None:
        """The Cancel and Retry come in the moment the write lock is let go."""
        commit(db)
        cancelled(client, run)
        retried(client, run, approved=_approval())

    ctx.commit = commit_then_retry  # type: ignore[method-assign]
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        look = ctx.begin_look(step)

        assert combine_branch.save(ctx, db, row, step, look, **a_combine_record()) is False
        assert not db.in_transaction()


def _approval() -> str:
    return approved_text("issue 1")


def test_still_unfinished_passes_while_the_run_goes_on(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        _, step = rows(client, db, run)
        look = ctx.begin_look(step)

    ctx.still_unfinished(look)


def test_still_unfinished_raises_once_the_run_has_ended(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        _, step = rows(client, db, run)
        look = ctx.begin_look(step)
    cancelled(client, run)

    with pytest.raises(_RunEnded):
        ctx.still_unfinished(look)


def test_still_unfinished_raises_once_the_step_is_begun_again(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        _, step = rows(client, db, run)
        look = ctx.begin_look(step)
    cancelled(client, run)
    retried(client, run, approved=_approval())

    with pytest.raises(_RunEnded):
        ctx.still_unfinished(look)


def test_succeed_settles_the_step_sets_the_run_running_and_leaves_the_next_step_to_begin_next(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        step.waiting_for = "limit"
        ctx.lock(db)

        ctx.succeed(db, row, step, {"x": 1})
        ctx.commit(db)

    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)
        assert (step.state, step.output, step.waiting_for) == ("succeeded", {"x": 1}, None)
        assert step.finished_at is not None
        assert row.state == "running"


def test_an_issue_step_run_directly_posts_its_comment_and_succeeds(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ctx: StepContext
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)

        changed = ctx._carry_out_issue_step(db, row, step)

    assert changed is True
    assert ctx.outcomes == [("succeed", "ask", None)]
    assert [w[0] for w in github.writes] == ["post_comment"]


def test_an_issue_step_whose_run_was_cancelled_meanwhile_writes_and_records_nothing(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    ctx: StepContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = an_issue_step(client, github, tmp_path, workflows)
    real = github.comments

    def comments_then_cancel(repo: str, number: int):
        found = real(repo, number)
        cancelled(client, run)  # during the outside part
        return found

    monkeypatch.setattr(github, "comments", comments_then_cancel)
    with Session(client.app.state.engine) as db:
        row, step = rows(client, db, run)

        changed = ctx._carry_out_issue_step(db, row, step)

    assert changed is False
    assert ctx.outcomes == []
    assert github.writes == []


def test_a_delegate_step_whose_run_was_cancelled_meanwhile_rolls_back_and_begins_nothing(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    git: FakeGit,
    ctx: StepContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = True
    _, run = delegating(client, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    client.app.state.runs._look_at_once(run["id"])  # the Task step: the Delegate step is next
    real = files.read

    def read_then_cancel(*args, **kwargs):
        found = real(*args, **kwargs)
        cancelled(client, run)  # before the Delegate step takes the lock
        return found

    monkeypatch.setattr(files, "read", read_then_cancel)
    with Session(client.app.state.engine) as db:
        row, step = rows_of(db, run, "hand")

        changed = delegating_module.carry_out_delegate_step(ctx, db, row, step)

        assert changed is False
        assert not db.in_transaction()  # rolled back, as relock does, and the lock is let go
    with Session(client.app.state.engine) as db:
        assert db.exec(select(Run).where(Run.parent_run_id == run["id"])).first() is None
        assert db.get_one(Run, run["id"]).state == "cancelled"
        assert rows_of(db, run, "hand")[1].state != "succeeded"
    assert ctx.outcomes == []


def rows_of(db: Session, run: dict, key: str) -> tuple[Run, Step]:
    step = db.exec(select(Step).where(Step.run_id == run["id"], Step.key == key)).one()
    return db.get_one(Run, run["id"]), step
