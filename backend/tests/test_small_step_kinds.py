"""The Issue, Task, Delegate and Join Step kinds (ADR-0056): the hooks of each, and the looks of
the three that write, run directly against a test context (ADR-0054).
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fastapi.testclient import TestClient
from sqlmodel import Session, select, update
from step_context import StepContext
from test_delegate_steps import delegating
from test_gate_steps import answer
from test_join_steps import JOIN

from cdeck.workflows.delegating import DELEGATE
from cdeck.workflows.delegating import JOIN as JOIN_KIND
from cdeck.workflows.models import Run, Step
from cdeck.workflows.step_kinds import AtJoin, CarryOutAtLook, Done, KindBase, kind_for
from cdeck.workflows.step_kinds.issue import ISSUE
from cdeck.workflows.step_kinds.task import TASK

KINDS = {"issue": ISSUE, "task": TASK, "delegate": DELEGATE, "join": JOIN_KIND}


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


def a_step(step_type: str) -> Step:
    return Step(run_id=1, key="s", position=0, type=step_type, state="failed")


@pytest.mark.parametrize("step_type", KINDS)
def test_the_kind_is_registered_under_its_type(step_type: str) -> None:
    assert kind_for(step_type) is KINDS[step_type]
    assert KINDS[step_type].type == step_type


@pytest.mark.parametrize("step_type", ["issue", "task", "delegate"])
def test_a_step_cdeck_writes_is_begun_and_resumed_to_be_carried_out_at_the_look(
    step_type: str, ctx: StepContext
) -> None:
    kind = KINDS[step_type]
    step = a_step(step_type)

    assert kind.carried_out_at_look is True
    assert kind.begin(ctx, None, None, None, step, {}, []) == CarryOutAtLook()
    assert kind.resume(ctx, None, None, None, step, [], {}) == CarryOutAtLook()
    assert kind.changes_files({"type": step_type}) is False
    assert kind.runs_attempts is False
    assert kind.merges_task is False


def test_a_join_step_is_begun_and_resumed_to_wait_for_the_child_runs(ctx: StepContext) -> None:
    step = a_step("join")

    assert JOIN_KIND.carried_out_at_look is False  # the look is of a Run At a Join
    assert JOIN_KIND.begin(ctx, None, None, None, step, {}, []) == AtJoin()
    assert JOIN_KIND.resume(ctx, None, None, None, step, [], {}) == AtJoin()


@pytest.mark.parametrize("step_type", KINDS)
def test_none_of_the_four_is_accepted(step_type: str) -> None:
    assert KINDS[step_type].can_accept(a_step(step_type), None) is False
    assert KINDS[step_type].waits_to_start(a_step(step_type)) is False


@pytest.mark.parametrize("step_type", KINDS)
def test_the_four_have_the_generic_retry(step_type: str) -> None:
    assert type(KINDS[step_type]).retry is KindBase.retry


@pytest.fixture(autouse=True)
def children_commit(git: FakeGit, tmp_path: Path) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = True


def rows_of(db: Session, run: dict, key: str) -> tuple[Run, Step]:
    step = db.exec(select(Step).where(Step.run_id == run["id"], Step.key == key)).one()
    return db.get_one(Run, run["id"]), step


def test_the_task_kind_look_makes_the_tasks_and_settles_the_step_as_done(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ctx: StepContext
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    with Session(client.app.state.engine) as db:
        row, step = rows_of(db, run, "make")
        assert (step.state, row.state) == ("running", "running")

        changed = TASK.look(ctx, db, row, step)

    assert changed is True
    assert ctx.settled == [("make", Done())]
    with Session(client.app.state.engine) as db:
        assert len(rows_of(db, run, "make")[1].output["items"]) == 3


def test_the_delegate_kind_look_begins_the_child_runs_and_settles_the_step_as_done(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ctx: StepContext
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    client.app.state.runs._look_at_once(run["id"])  # the Task step: the Delegate step is next
    with Session(client.app.state.engine) as db:
        row, step = rows_of(db, run, "hand")
        assert (step.state, row.state) == ("running", "running")

        changed = DELEGATE.look(ctx, db, row, step)

    assert changed is True
    [(key, progress)] = ctx.settled
    assert key == "hand"
    assert isinstance(progress, Done) and len(progress.output["runs"]) == 3
    with Session(client.app.state.engine) as db:
        assert len(db.exec(select(Run).where(Run.parent_run_id == run["id"])).all()) == 3


def test_the_join_kind_look_waits_for_the_child_runs_then_settles_the_step_as_done(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ctx: StepContext
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, after=JOIN)
    answer(client, run["id"], "go")
    for _ in range(2):  # the Task step, then the Delegate step
        client.app.state.runs._look_at_once(run["id"])
    with Session(client.app.state.engine) as db:
        row, step = rows_of(db, run, "wait")
        assert (row.state, step.state) == ("at_join", "running")

        assert JOIN_KIND.look(ctx, db, row, step) is False  # the Child Runs have not ended
        assert ctx.settled == []

        db.exec(update(Run).where(Run.parent_run_id == run["id"]).values(state="completed"))
        db.commit()
        row, step = rows_of(db, run, "wait")

        assert JOIN_KIND.look(ctx, db, row, step) is True

    assert ctx.settled == [("wait", Done({"outcome": "completed", "summaries": []}))]
