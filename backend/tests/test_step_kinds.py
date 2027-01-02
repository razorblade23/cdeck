"""The Step-kind seam (ADR-0056): the registry, `settle` at the Run context, the generic Retry and
the Merge kind's hooks, each run directly against a test context (ADR-0054).
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_merge_steps
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from step_context import StepContext
from test_merge_steps import Scene

from cdeck.board.models import Task, utcnow
from cdeck.workflows import merge_step, occupancy, step_kinds
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.step_facts import merged_record
from cdeck.workflows.step_kinds import (
    Asking,
    AtGate,
    AtJoin,
    CarryOutAtLook,
    Done,
    Failed,
    KindBase,
    LaunchAttempt,
    Running,
    Skipped,
)

# The fixtures of the Merge step tests: a Run held At a Gate just before its Merge step.
allowed = test_merge_steps.allowed
scene = test_merge_steps.scene


@pytest.fixture
def merge_scene(scene: Scene) -> Scene:
    return scene


SCHEMA = Path(step_kinds.__file__).parent.parent / "schema.json"

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
]


def types_in_the_schema() -> set[str]:
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            condition = node.get("if")
            if isinstance(condition, dict):
                named = condition.get("properties", {}).get("type", {}).get("const")
                if named is not None:
                    found.add(named)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(SCHEMA.read_text(encoding="utf-8")))
    return found


# --- The registry -----------------------------------------------------------------------------


def test_every_kind_of_the_schema_and_those_cdeck_supplies_is_registered() -> None:
    every = types_in_the_schema() | {"blockers", "resolve"}

    registered = set(step_kinds.kinds())

    assert registered == every


def test_a_registered_kind_is_found_by_its_type_and_an_unknown_one_is_not() -> None:
    assert step_kinds.kind_for("merge") is merge_step.MERGE
    assert step_kinds.kind_for("agent") is not None
    with pytest.raises(KeyError):
        step_kinds.kind_for("nonsense")


def test_the_facts_of_the_registered_kinds_are_asked_of_them() -> None:
    assert step_kinds.attempt_types() == ("agent", "model")
    assert step_kinds.holds_at_gate_types() == ("gate",)
    assert step_kinds.carried_out_types() == (
        "issue",
        "task",
        "delegate",
        "merge",
        "combine",
        "blockers",
        "resolve",
    )
    assert step_kinds.task_merge_types() == ("merge",)
    assert occupancy.changes_files({"type": "merge"}) is False
    assert occupancy.changes_files({"type": "merge", "fix_checks": {}}) is True
    assert occupancy.changes_files({"type": "combine"}) is False
    assert occupancy.changes_files({"type": "combine", "resolve": {}}) is True
    assert occupancy.changes_files({"type": "blockers"}) is True
    assert occupancy.changes_files({"type": "resolve"}) is True


# --- Settle -----------------------------------------------------------------------------------


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


def past_the_gate(ctx: StepContext, db: Session, merge_scene: Scene) -> tuple[Run, Task, Step]:
    """The merge_scene's Run with its Gate answered, and its Merge step begun by the kind."""
    run = db.get_one(Run, merge_scene.run["id"])
    task = db.get_one(Task, run.task_id)
    for step in db.exec(select(Step).where(Step.run_id == run.id)):
        step.state = "succeeded"
    run.state = "running"
    ctx._begin_next(db, run, task)
    [merge] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "merge"))
    return run, task, merge


def a_step(db: Session, merge_scene: Scene) -> tuple[Run, Step]:
    run = db.get_one(Run, merge_scene.run["id"])
    [step] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "ask"))
    return run, step


def test_settle_done_succeeds_the_step_with_its_output_and_lets_the_run_go_on(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        step.waiting_for, step.waiting_reset = "cap", "later"

        ctx.settle(db, run, step, Done({"x": 1}))

        assert (step.state, step.output, step.waiting_for, step.waiting_reset) == (
            "succeeded",
            {"x": 1},
            None,
            None,
        )
        assert step.finished_at is not None
        assert run.state == "running"
        assert ctx.outcomes == [("succeed", "ask", {"x": 1})]
        assert ctx.settled == [("ask", Done({"x": 1}))]


def test_settle_done_without_an_output_keeps_the_output_the_step_has(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        step.output = {"kept": True}

        ctx.settle(db, run, step, Done())

        assert step.output == {"kept": True}


def test_settle_failed_fails_the_step_and_the_run(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)

        ctx.settle(db, run, step, Failed("merge_refused", "No."))

        assert (step.state, step.failure_reason) == ("failed", "merge_refused")
        assert "No." in (step.failure_message or "")
        assert (run.state, run.finished_at is not None) == ("failed", True)
        assert ctx.outcomes == [("fail", "ask", "merge_refused")]


def test_settle_at_gate_puts_the_run_at_the_gate(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        run.state, step.state = "running", "running"

        ctx.settle(db, run, step, AtGate())

        assert (run.state, step.state) == ("at_gate", "waiting")
        assert ctx.outcomes == [("wait_at_gate", "ask")]


def test_settle_at_join_puts_the_run_at_the_join(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        run.state = "running"

        ctx.settle(db, run, step, AtJoin())

        assert run.state == "at_join"


def test_settle_asking_puts_the_run_asking_with_the_questions_of_the_last_attempt(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        attempt = Attempt(step_id=step.id, number=1, directory="/d", limits={})
        db.add(attempt)
        db.flush()
        run.state = "running"

        ctx.settle(db, run, step, Asking("Which one?"))

        assert (run.state, step.state, attempt.questions) == ("asking", "waiting", "Which one?")


def test_settle_carry_out_at_look_leaves_the_step_running_with_the_limits_if_given(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        step.state, run.state = "running", "running"
        step.waiting_limits = {"minutes": 3}

        ctx.settle(db, run, step, CarryOutAtLook())
        assert (step.state, run.state, step.waiting_limits) == (
            "running",
            "running",
            {"minutes": 3},
        )

        ctx.settle(db, run, step, CarryOutAtLook({"minutes": 9}))
        assert step.waiting_limits == {"minutes": 9}


def test_settle_launch_attempt_begins_that_attempt_under_those_limits(
    merge_scene: Scene, ctx: StepContext, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    launched: list[tuple] = []

    def launch(to_start, **_) -> None:
        launched.append(
            (
                to_start.step.key,
                to_start.definition["type"],
                [s.key for s in to_start.steps],
                to_start.number,
                to_start.limits,
            )
        )

    monkeypatch.setattr(ctx, "launch", launch)
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)

        ctx.settle(db, run, step, LaunchAttempt(2, {"usd": 1.0}))

    assert launched == [("ask", "gate", ["build", "ask"], 2, {"usd": 1.0})]


def test_settle_done_with_continuing_has_the_run_go_straight_on(
    merge_scene: Scene, ctx: StepContext, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    begun: list[bool] = []
    monkeypatch.setattr(
        ctx, "begin_next", lambda db, run, task, *, continuing=False: begun.append(continuing)
    )
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)

        ctx.settle(db, run, step, Done())
        ctx.settle(db, run, step, Done(), continuing=True)

    assert begun == [False, True]


def test_settle_launch_attempt_passes_continuing_on_to_the_launch(
    merge_scene: Scene, ctx: StepContext, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    launched: list[bool] = []
    monkeypatch.setattr(
        ctx, "launch", lambda to_start, *, continuing=False: launched.append(continuing)
    )
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)

        ctx.settle(db, run, step, LaunchAttempt(1, {}), continuing=True)

    assert launched == [True]


def test_settle_running_writes_nothing(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        before = (run.state, step.state, step.output)

        ctx.settle(db, run, step, Running())

        assert (run.state, step.state, step.output) == before


def test_settle_skipped_skips_the_step_with_its_reason_and_lets_the_run_go_on(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, step = a_step(db, merge_scene)
        step.state, run.state = "running", "running"

        ctx.settle(db, run, step, Skipped("Nothing to do."))

        assert (step.state, step.skip_reason) == ("skipped", "Nothing to do.")
        assert step.finished_at is not None
        assert run.state == "running"


# --- The Merge kind's hooks --------------------------------------------------------------------


def test_the_merge_kind_begins_a_step_that_is_carried_out_at_the_look(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, _, step = past_the_gate(ctx, db, merge_scene)

        assert (step.type, step.state, run.state) == ("merge", "running", "running")
        assert ctx.settled == [("merge", CarryOutAtLook())]


@pytest.mark.usefixtures("tracks_may_merge")
def test_the_merge_kind_look_merges_and_settles_the_step_as_done(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, _, step = past_the_gate(ctx, db, merge_scene)
        db.commit()
        ctx.settled.clear()

        changed = merge_step.MERGE.look(ctx, db, run, step)

    assert changed is True
    assert ctx.settled == [("merge", Done())]
    with Session(client.app.state.engine) as db:
        [step] = db.exec(select(Step).where(Step.key == "merge"))
        assert (step.state, step.finish_owed) == ("succeeded", True)
        assert "merge_commit" in step.output


@pytest.mark.usefixtures("tracks_may_merge")
def test_the_merge_kind_look_settles_a_missing_github_as_failed(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, task, step = past_the_gate(ctx, db, merge_scene)
        db.commit()
        ctx.settled.clear()
        ctx._github = None

        changed = merge_step.MERGE.look(ctx, db, run, step)

    assert changed is True
    assert ctx.settled == [
        ("merge", Failed("merge_github_unavailable", "cdeck has no GitHub to ask."))
    ]


def test_the_merge_kind_waits_to_start_only_a_round_that_waits_for_a_place() -> None:
    kind = merge_step.MERGE
    assert kind.waits_to_start(Step(run_id=1, key="m", position=0, type="merge")) is False
    waiting = Step(run_id=1, key="m", position=0, type="merge", output={"fixing": {"waits": True}})
    assert kind.waits_to_start(waiting) is True
    under_way = Step(
        run_id=1, key="m", position=0, type="merge", output={"fixing": {"waits": False}}
    )
    assert kind.waits_to_start(under_way) is False


def test_the_merge_kind_fails_a_round_whose_checks_found_other_branches_moved() -> None:
    step = Step(
        run_id=1,
        key="m",
        position=0,
        type="merge",
        output={"fixing": {"checks": [], "from": "a1", "attempt": 1}},
    )
    attempt = Attempt(step_id=1, number=1, directory="/d", limits={})
    found = SimpleNamespace(reason=lambda: "worktree_dirty", note=lambda: "dirty")

    progress = merge_step.MERGE.attempt_ended(None, None, None, step, attempt, {}, found)  # type: ignore[arg-type]

    assert progress == Failed("worktree_dirty", "dirty")
    assert (attempt.state, attempt.reason) == ("failed", "worktree_dirty")


def test_the_merge_kind_resumes_on_the_branch_as_it_stands(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, task, step = past_the_gate(ctx, db, merge_scene)
        step.end_commit = None

        progress = merge_step.MERGE.resume(ctx, db, run, task, step, [step], {})

        assert progress == CarryOutAtLook()
        assert step.end_commit == merge_scene.head


def test_the_merge_kind_is_accepted_only_for_a_round_commit_that_was_not_pushed() -> None:
    kind = merge_step.MERGE
    bare = Step(run_id=1, key="m", position=0, type="merge")
    kept = Step(run_id=1, key="m", position=0, type="merge", output={"fixing": {"commit": "c1"}})
    assert (kind.can_accept(bare, None), kind.can_accept(kept, None)) == (False, True)


def test_the_merge_kind_accepts_by_carrying_the_step_out_at_the_look(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, task, step = past_the_gate(ctx, db, merge_scene)

        assert merge_step.MERGE.accept(ctx, db, run, task, step, None) == CarryOutAtLook()


# --- The generic Retry -------------------------------------------------------------------------


def failed_merge(ctx: StepContext, db: Session, merge_scene: Scene) -> tuple[Run, Task, Step]:
    run, task, step = past_the_gate(ctx, db, merge_scene)
    step.state, step.failure_reason, step.failure_message = "failed", "merge_refused", "No."
    step.output, step.end_commit, step.accepted = {"old": 1}, "stale", True
    step.checks_wait_started_at = step.started_at
    run.state, run.finished_at = "failed", step.started_at
    ctx.settled.clear()
    return run, task, step


def test_the_default_retry_resets_the_step_and_the_run_then_resumes_the_kind(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, task, step = failed_merge(ctx, db, merge_scene)
        before = step.started_at

        merge_step.MERGE.retry(
            ctx, db, run, task, step, [step], None, {}, verify_again=False, recorded=False
        )

        assert (step.state, step.failure_reason, step.output, step.accepted) == (
            "running",
            None,
            None,
            False,
        )
        assert step.checks_wait_started_at is None
        assert step.started_at != before  # a look begun before is stale now
        assert step.end_commit == merge_scene.head  # the kind's resume
        assert (run.state, run.finished_at) == ("running", None)
        assert ctx.settled == [("merge", CarryOutAtLook())]


def test_the_merge_retry_of_a_step_whose_merge_is_recorded_settles_done_and_resumes_nothing(
    merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run, task, step = failed_merge(ctx, db, merge_scene)
        task.column = "done"
        task.merged_pull_request_at = utcnow()
        task.merged_pull_request_url = "https://example.test/pull/7"
        task.merge_commit = "a" * 40

        merge_step.MERGE.retry(
            ctx, db, run, task, step, [step], None, {}, verify_again=False, recorded=True
        )

        # The Run completing from it is covered end to end in `test_merge_steps.py`.
        assert ctx.settled == [("merge", Done(merged_record(task)))]
        assert (step.state, step.output) == ("succeeded", merged_record(task))
        assert (run.state, run.finished_at) == ("running", None)


def test_a_kind_that_only_says_how_it_resumes_has_the_default_retry() -> None:
    class Again(KindBase):
        type = "again"

        def resume(self, ctx, db, run, task, step, steps, limits):  # type: ignore[no-untyped-def]
            return Running()

    retries: list[Any] = []
    context = SimpleNamespace(
        reset_for_retry=lambda *a, **k: retries.append(("reset", k)) or False,
        settle=lambda db, run, step, progress: retries.append(("settle", progress)),
    )

    Again().retry(
        context,
        None,
        None,
        None,
        None,
        [],
        None,
        {},
        verify_again=True,
        recorded=False,  # type: ignore[arg-type]
    )

    assert retries == [
        ("reset", {"verify_again": True, "recorded": False}),
        ("settle", Running()),
    ]
