"""Whether a Run's own Retry is offered, and from where (ADR-0047): `retry_plan.decide` on Run,
Step, Attempt and Task rows, with no app, no GitHub and no Agent. One row per way of refusing, per
disagreement the Retry's copies once had, and per pair of reasons that fixes which is given.
"""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlmodel import Session, SQLModel, create_engine, delete, select

import cdeck.board.models  # noqa: F401  (the tables)
from cdeck.board.models import Project, Task
from cdeck.workflows import retry_plan
from cdeck.workflows.branch_merging.record import Combining, set_combining
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_lookup import TRACK_GATE_KEY

WORKFLOW = {
    "steps": [
        {"id": "work", "type": "agent", "prompt": "Do it."},
        {"id": "ok", "type": "gate", "prompt": "Fine?"},
        {"id": "merge", "type": "merge"},
        {"id": "join", "type": "join"},
        {"id": "combine", "type": "combine", "resolve": {}},
        {"id": "plain", "type": "combine"},
        {"id": "blockers", "type": "blockers"},
    ]
}
CODEX = {**WORKFLOW, "agent": "codex"}


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Project(name="p", working_dir="/tmp/p"))
        session.commit()
        yield session


class Builder:
    def __init__(self, db: Session) -> None:
        self.db = db

    def task(self, **fields: Any) -> Task:
        task = Task(project_id=1, title="A task", **fields)
        self.db.add(task)
        self.db.commit()
        return task

    def run(self, task: Task, state: str = "failed", **fields: Any) -> Run:
        fields.setdefault("workflow", WORKFLOW)
        run = Run(
            task_id=task.id,
            workflow_id="w",
            workflow_name="W",
            task_title="A",
            state=state,
            **fields,
        )
        self.db.add(run)
        self.db.commit()
        return run

    def step(self, run: Run, key: str, type: str, state: str, **fields: Any) -> Step:
        position = len(self.db.exec(select(Step).where(Step.run_id == run.id)).all())
        step = Step(run_id=run.id, key=key, type=type, state=state, position=position, **fields)
        self.db.add(step)
        self.db.commit()
        return step

    def attempt(self, step: Step, number: int, limits: dict, answer: str | None = None) -> None:
        self.db.add(
            Attempt(
                step_id=step.id, number=number, directory="/tmp/a", limits=limits, answer=answer
            )
        )
        self.db.commit()


@pytest.fixture
def build(db: Session) -> Builder:
    return Builder(db)


def refused(db: Session, run: Run) -> str:
    outcome = retry_plan.decide(db, run, None)
    assert isinstance(outcome, retry_plan.Refusal), outcome
    return outcome.code


def planned(db: Session, run: Run) -> retry_plan.Plan:
    outcome = retry_plan.decide(db, run, None)
    assert isinstance(outcome, retry_plan.Plan), outcome
    return outcome


# One row per way of refusing: how to set the Run up, and the fine and coarse codes.
def _failed_agent(b: Builder) -> Run:
    run = b.run(b.task(), "failed")
    b.step(run, "work", "agent", "failed")
    return run


Setup = Callable[[Builder], Run]


def _running(b: Builder) -> Run:
    return b.run(b.task(), "running")


def _issue_moved(b: Builder) -> Run:
    run = b.run(b.task(issue_number=2), "failed", issue_number=1)
    b.step(run, "work", "agent", "failed")
    return run


def _parent_ended(b: Builder) -> Run:
    parent = b.run(b.task(), "failed")
    child = b.run(b.task(), "failed", parent_run_id=parent.id)
    b.step(child, "work", "agent", "failed")
    return child


def _no_step(b: Builder) -> Run:
    return b.run(b.task(), "cancelled")


def _combine_not_put_back(b: Builder) -> Run:
    run = b.run(b.task(), "cancelled")
    step = b.step(run, "combine", "combine", "cancelled")
    set_combining(
        step,
        Combining("b", "/w", "s", None, [], [], [], False, False, [], []),
    )
    b.db.add(step)
    b.db.commit()
    return run


def _track_gate(b: Builder) -> Run:
    run = b.run(b.task(), "cancelled")
    b.step(run, TRACK_GATE_KEY, "gate", "cancelled")
    return run


def _child_run(b: Builder) -> Run:
    parent = b.run(b.task(), "at_join")
    run = b.run(b.task(), "cancelled", parent_run_id=parent.id)
    b.step(run, "work", "agent", "cancelled")
    return run


def _parent_with_children_before_its_join(b: Builder) -> Run:
    run = b.run(b.task(), "cancelled")
    b.step(run, "work", "agent", "cancelled")
    b.run(b.task(), "cancelled", parent_run_id=run.id)
    return run


def _join_without_children_cancelled_with_it(b: Builder) -> Run:
    run = b.run(b.task(), "cancelled")
    b.step(run, "join", "join", "cancelled")
    return run


def _merge_made(b: Builder) -> Run:
    run = b.run(b.task(), "cancelled")
    b.step(run, "merge", "merge", "cancelled", finish_owed=True)
    return run


def _task_done(b: Builder) -> Run:
    run = b.run(b.task(column="done"), "failed")
    b.step(run, "work", "agent", "failed")
    return run


def _task_occupied(b: Builder) -> Run:
    run = _failed_agent(b)
    b.run(b.db.get(Task, run.task_id), "running")
    return run


def _later_run(b: Builder) -> Run:
    run = _failed_agent(b)
    b.run(b.db.get(Task, run.task_id), "completed")
    return run


REFUSALS = [
    (_running, "run_state", "run_not_retryable"),
    (_issue_moved, "issue_moved", "task_changed"),
    (_parent_ended, "parent_ended", "run_not_retryable"),
    (_no_step, "no_ended_step", "run_not_retryable"),
    (_combine_not_put_back, "combine_not_put_back", "run_not_retryable"),
    (_track_gate, "track_change_gate", "run_not_retryable"),
    (_child_run, "child_run", "run_not_retryable"),
    (
        _parent_with_children_before_its_join,
        "children_not_brought_back",
        "run_not_retryable",
    ),
    (_join_without_children_cancelled_with_it, "children_not_brought_back", "run_not_retryable"),
    (_merge_made, "merge_made", "run_not_retryable"),
    (_task_done, "task_done", "task_done"),
    (_task_occupied, "task_occupied", "run_unfinished"),
    (_later_run, "later_run", "run_not_retryable"),
]


@pytest.mark.parametrize(("setup", "code", "wire"), REFUSALS, ids=[r[0].__name__ for r in REFUSALS])
def test_each_way_of_refusing_has_its_own_code_and_answers_with_its_coarse_one(
    db: Session, build: Builder, setup: Setup, code: str, wire: str
) -> None:
    outcome = retry_plan.decide(db, setup(build), None)

    assert isinstance(outcome, retry_plan.Refusal)
    assert (outcome.code, outcome.reason.wire_code) == (code, wire)


def test_the_entries_that_a_child_staying_cancelled_meets_have_both_phrasings() -> None:
    for code in (
        "issue_moved",
        "task_done",
        "task_occupied",
        "later_run",
        "track_change_gate",
        "merge_made",
        "combine_not_put_back",
        "task_deleted",
    ):
        reason = retry_plan.REASONS[code]
        assert reason.own and reason.as_child


def test_every_code_a_child_staying_cancelled_can_get_has_its_phrasing() -> None:
    assert set(retry_plan.CHILD_CODES) <= set(retry_plan.AS_CHILD)


# Two reasons at once: the first checked is the one given.
def _done_and_later(b: Builder) -> Run:
    run = b.run(b.task(column="done"), "cancelled")
    b.step(run, "work", "agent", "cancelled")
    b.run(b.db.get(Task, run.task_id), "completed")
    return run


def _cancelled_merge_made_in_done_task(b: Builder) -> Run:
    run = b.run(b.task(column="done"), "cancelled")
    b.step(run, "merge", "merge", "cancelled", output={"merge_commit": None})
    return run


def _occupied_and_later(b: Builder) -> Run:
    run = _failed_agent(b)
    task = b.db.get(Task, run.task_id)
    b.run(task, "completed")
    b.run(task, "running")
    return run


def _moved_and_not_failed(b: Builder) -> Run:
    return b.run(b.task(issue_number=2), "running", issue_number=1)


def _moved_and_parent_ended(b: Builder) -> Run:
    parent = b.run(b.task(), "failed")
    child = b.run(b.task(issue_number=2), "failed", parent_run_id=parent.id, issue_number=1)
    b.step(child, "work", "agent", "failed")
    return child


def _track_gate_of_a_child(b: Builder) -> Run:
    run = _child_run(b)
    b.db.exec(delete(Step).where(Step.run_id == run.id))
    b.db.commit()
    b.step(run, TRACK_GATE_KEY, "gate", "cancelled")
    return run


def _combine_put_back_of_a_merge_made_run(b: Builder) -> Run:
    run = _combine_not_put_back(b)
    b.db.exec(delete(Step).where(Step.run_id == run.id))
    b.db.commit()
    b.step(run, "merge", "merge", "cancelled", finish_owed=True)
    return run


ORDER = [
    (_moved_and_not_failed, "run_state"),
    (_moved_and_parent_ended, "issue_moved"),
    (_track_gate_of_a_child, "track_change_gate"),
    (_cancelled_merge_made_in_done_task, "merge_made"),
    (_done_and_later, "task_done"),
    (_occupied_and_later, "task_occupied"),
    (_combine_put_back_of_a_merge_made_run, "merge_made"),
]


@pytest.mark.parametrize(("setup", "code"), ORDER, ids=[o[0].__name__ for o in ORDER])
def test_where_two_reasons_apply_the_one_checked_first_is_given(
    db: Session, build: Builder, setup: Setup, code: str
) -> None:
    assert refused(db, setup(build)) == code


def test_a_blockers_step_a_later_one_replaced_is_not_the_step_the_run_ended_at(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(), "failed")
    build.step(run, "blockers", "blockers", "failed")  # an earlier try, which stays as it ended
    later = build.step(run, "work", "agent", "failed")

    assert planned(db, run).step.id == later.id


def test_a_cancelled_run_whose_only_failed_step_is_a_retried_blockers_one_has_no_ended_step(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(), "failed")
    build.step(run, "blockers", "blockers", "failed")
    build.step(run, "work", "agent", "running")

    assert refused(db, run) == "no_ended_step"


def test_a_combine_step_put_back_may_be_retried(db: Session, build: Builder) -> None:
    run = build.run(build.task(), "cancelled")
    step = build.step(run, "combine", "combine", "cancelled")

    assert planned(db, run).step.id == step.id


def test_a_failed_merge_step_whose_task_was_merged_since_is_retried_from_that_record(
    db: Session, build: Builder
) -> None:
    from datetime import UTC, datetime

    task = build.task(
        column="done",
        merged_pull_request_at=datetime.now(UTC),
        merged_pull_request_url="https://example.test/pull/1",
        merge_commit="abc",
    )
    run = build.run(task, "failed")
    build.step(run, "merge", "merge", "failed")

    assert planned(db, run).recorded is True


def test_a_failed_run_in_a_task_in_done_is_refused_where_no_merge_is_recorded(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(column="done"), "failed")
    build.step(run, "merge", "merge", "failed")

    assert refused(db, run) == "task_done"


def test_the_plan_starts_from_the_last_attempts_limits_and_names_the_agents(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(), "failed")
    step = build.step(run, "work", "agent", "failed")
    build.attempt(step, 1, {"minutes": 10, "usd": 1.0})
    build.attempt(step, 2, {"minutes": 20, "usd": 2.0})

    plan = planned(db, run)

    assert plan.base_limits == {"minutes": 20, "usd": 2.0}
    assert plan.limit_names == ("minutes", "usd", "turns")


def test_a_codex_step_names_tokens_and_no_spend_or_turns(db: Session, build: Builder) -> None:
    run = build.run(build.task(), "failed", workflow=CODEX)
    build.step(run, "work", "agent", "failed")

    assert planned(db, run).limit_names == ("minutes", "tokens")


def test_the_limits_of_an_attempt_that_was_answered_are_not_the_base(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(), "failed")
    step = build.step(run, "work", "agent", "failed")
    build.attempt(step, 1, {"minutes": 10, "usd": 1.0}, answer="yes")

    assert planned(db, run).base_limits == {}


def test_a_combine_step_an_agent_resolves_names_limits_though_no_attempt_was_made(
    db: Session, build: Builder
) -> None:
    run = build.run(build.task(), "failed")
    build.step(run, "combine", "combine", "failed")

    plan = planned(db, run)

    assert (plan.base_limits, plan.limit_names) == ({}, ("minutes", "usd", "turns"))


@pytest.mark.parametrize(("key", "type"), [("ok", "gate"), ("merge", "merge")])
def test_a_step_with_no_agent_to_limit_names_no_limits(
    db: Session, build: Builder, key: str, type: str
) -> None:
    run = build.run(build.task(), "failed")
    build.step(run, key, type, "failed")

    assert planned(db, run).limit_names == ()


# The Child Runs a Parent Retry brings back, and those that stay Cancelled: each Child is judged by
# its own Retry's rules, minus "is a Child Run" and "Parent unfinished".


def _parent_at_its_join(b: Builder) -> Run:
    parent = b.run(b.task(), "cancelled")
    b.step(parent, "join", "join", "cancelled")
    return parent


def _child(b: Builder, parent: Run, task: Task | None = None, **fields: Any) -> Run:
    return b.run(
        task or b.task(),
        "cancelled",
        parent_run_id=parent.id,
        cancelled_by="parent_cancelled",
        **fields,
    )


def _child_with_nothing_wrong(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    b.step(child, "work", "agent", "cancelled")
    return child


def _child_task_done(b: Builder, parent: Run) -> Run:
    return _child(b, parent, b.task(column="done"))


def _child_task_deleted(b: Builder, parent: Run) -> Run:
    task = b.task()
    child = _child(b, parent, task)
    b.db.delete(task)
    b.db.commit()
    return child


def _child_task_occupied(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    b.run(b.db.get(Task, child.task_id), "running")
    return child


def _child_later_run(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    b.run(b.db.get(Task, child.task_id), "completed")
    return child


def _child_issue_moved(b: Builder, parent: Run) -> Run:
    return _child(b, parent, issue_number=7)


def _child_at_track_gate(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    b.step(child, TRACK_GATE_KEY, "gate", "cancelled")
    return child


def _child_merge_made(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    b.step(child, "merge", "merge", "cancelled", output={"merge_commit": "abc"})
    return child


def _child_combine_not_put_back(b: Builder, parent: Run) -> Run:
    child = _child(b, parent)
    step = b.step(child, "combine", "combine", "cancelled")
    set_combining(step, Combining("b", "/w", "s", None, [], [], [], False, False, [], []))
    b.db.add(step)
    b.db.commit()
    return child


def _child_task_done_and_merge_made(b: Builder, parent: Run) -> Run:
    child = _child(b, parent, b.task(column="done"))
    b.step(child, "merge", "merge", "cancelled", output={"merge_commit": "abc"})
    return child


CHILD_REFUSALS = [
    (_child_task_done, "task_done"),
    (_child_task_deleted, "task_deleted"),
    (_child_task_occupied, "task_occupied"),
    (_child_later_run, "later_run"),
    (_child_issue_moved, "issue_moved"),
    (_child_at_track_gate, "track_change_gate"),
    (_child_merge_made, "merge_made"),
    (_child_combine_not_put_back, "combine_not_put_back"),
    # Two reasons at once: the one a Run's own Retry checks first.
    (_child_task_done_and_merge_made, "merge_made"),
]


@pytest.mark.parametrize(
    ("setup", "code"), CHILD_REFUSALS, ids=[r[0].__name__ for r in CHILD_REFUSALS]
)
def test_a_child_whose_own_retry_would_be_refused_stays_cancelled_with_that_reason(
    db: Session, build: Builder, setup: Callable[[Builder, Run], Run], code: str
) -> None:
    parent = _parent_at_its_join(build)
    child = setup(build, parent)

    plan = retry_plan.parent_plan(db, parent)

    assert [(e.run.id, e.reason.code) for e in plan.excluded] == [(child.id, code)]
    assert plan.excluded[0].reason.message == retry_plan.REASONS[code].as_child
    assert plan.returning == ()


def test_a_child_with_nothing_wrong_comes_back(db: Session, build: Builder) -> None:
    parent = _parent_at_its_join(build)
    child = _child_with_nothing_wrong(build, parent)

    plan = retry_plan.parent_plan(db, parent)

    assert plan.offered
    assert [r.id for r in plan.returning] == [child.id]
    assert plan.excluded == ()


def test_a_child_cancelled_before_any_step_comes_back(db: Session, build: Builder) -> None:
    parent = _parent_at_its_join(build)
    child = _child(build, parent)

    assert [r.id for r in retry_plan.parent_plan(db, parent).returning] == [child.id]


def test_a_child_that_ended_at_a_step_a_later_blockers_step_replaced_is_judged_on_the_real_one(
    db: Session, build: Builder
) -> None:
    parent = _parent_at_its_join(build)
    child = _child(build, parent)
    build.step(child, "blockers", "blockers", "cancelled")  # an earlier try, retried since
    real = build.step(child, "merge", "merge", "cancelled", output={"merge_commit": "abc"})
    assert real.id

    plan = retry_plan.parent_plan(db, parent)

    assert [(e.run.id, e.reason.code) for e in plan.excluded] == [(child.id, "merge_made")]


def test_a_child_whose_only_cancelled_step_is_a_retried_blockers_one_is_not_judged_on_it(
    db: Session, build: Builder
) -> None:
    parent = _parent_at_its_join(build)
    child = _child(build, parent)
    step = build.step(child, "blockers", "blockers", "cancelled")
    set_combining(step, Combining("b", "/w", "s", None, [], [], [], False, False, [], []))
    build.db.add(step)
    build.db.commit()
    build.step(child, "work", "agent", "running")  # the blockers step was retried

    assert [r.id for r in retry_plan.parent_plan(db, parent).returning] == [child.id]


def test_the_decision_for_a_parent_at_its_join_carries_the_children_plan(
    db: Session, build: Builder
) -> None:
    parent = _parent_at_its_join(build)
    child = _child_with_nothing_wrong(build, parent)

    plan = planned(db, parent)

    assert plan.children is not None
    assert [r.id for r in plan.children.returning] == [child.id]
