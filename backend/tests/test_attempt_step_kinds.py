"""The Agent and Model Step kinds (ADR-0056): the hooks of each against a test context (ADR-0054).
The Attempts themselves, and the Verify commands, are the core's: what is tested here is what each
kind answers with, and the step it leaves, as an Attempt ends or the user Accepts.
"""

from types import SimpleNamespace
from typing import Any

import pytest
import test_merge_steps
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from step_context import StepContext
from test_merge_steps import Scene

from cdeck.workflows import step_kinds
from cdeck.workflows.models import AGENT_STEP_TYPES, ATTEMPT_STEP_TYPES, Attempt, Run, Step
from cdeck.workflows.step_kinds import (
    Asking,
    Done,
    Failed,
    KindBase,
    LaunchAttempt,
    kind_for,
)
from cdeck.workflows.step_kinds.agent import AGENT
from cdeck.workflows.step_kinds.model import MODEL

allowed = test_merge_steps.allowed
scene = test_merge_steps.scene

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
]

KINDS = {"agent": AGENT, "model": MODEL}


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


@pytest.fixture
def merge_scene(scene: Scene) -> Scene:
    return scene


def a_definition(step_type: str = "agent", **fields: Any) -> dict[str, Any]:
    return {"id": "work", "type": step_type, "prompt": "Work.", "changes_files": False, **fields}


def a_run(definition: dict[str, Any]) -> Run:
    return Run(id=1, task_id=1, workflow={"steps": [definition]}, task_title="Fix it")


def a_step(definition: dict[str, Any], state: str = "running") -> Step:
    return Step(
        id=1,
        run_id=1,
        key="work",
        position=0,
        type=definition["type"],
        state=state,
        definition=definition,
    )


def an_attempt(number: int = 1, **fields: Any) -> Attempt:
    return Attempt(step_id=1, number=number, directory="/d", limits={"usd": 1.0}, **fields)


def found(reason: str | None, note: str = "") -> Any:
    return SimpleNamespace(reason=lambda: reason, note=lambda: note, refs={})


# --- the registry facts ------------------------------------------------------------------------


@pytest.mark.parametrize("step_type", KINDS)
def test_the_kind_is_registered_under_its_type_and_runs_attempts(step_type: str) -> None:
    assert kind_for(step_type) is KINDS[step_type]
    assert KINDS[step_type].type == step_type
    assert KINDS[step_type].runs_attempts is True
    assert KINDS[step_type].carried_out_at_look is False
    assert KINDS[step_type].can_accept(a_step(a_definition(step_type)), None) is True
    assert type(KINDS[step_type]).retry is KindBase.retry


def test_an_agent_step_has_tools_and_changes_files_unless_it_says_not() -> None:
    assert (AGENT.has_tools, AGENT.warns_near_limit) == (True, True)
    assert AGENT.changes_files({"type": "agent"}) is True
    assert AGENT.changes_files({"type": "agent", "changes_files": False}) is False


def test_a_model_step_has_no_tools_and_never_changes_files() -> None:
    assert (MODEL.has_tools, MODEL.warns_near_limit) == (False, False)
    assert MODEL.changes_files({"type": "model"}) is False


def test_the_tuples_models_keeps_are_the_facts_of_the_registry() -> None:
    assert step_kinds.attempt_types() == ATTEMPT_STEP_TYPES
    assert set(AGENT_STEP_TYPES) == set(step_kinds.agent_types())
    assert len(AGENT_STEP_TYPES) == len(step_kinds.agent_types())


# --- begin and resume --------------------------------------------------------------------------


@pytest.mark.parametrize("step_type", KINDS)
def test_the_step_is_begun_by_asking_for_its_first_attempt(
    step_type: str, ctx: StepContext
) -> None:
    definition = a_definition(step_type)

    progress = KINDS[step_type].begin(
        ctx, None, a_run(definition), None, a_step(definition), definition, []
    )

    assert progress == LaunchAttempt(1, {})


@pytest.mark.parametrize("step_type", KINDS)
def test_a_retry_asks_for_the_attempt_after_the_last_under_the_limits_it_gives(
    step_type: str, merge_scene: Scene, ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run = db.get_one(Run, merge_scene.run["id"])
        [step] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "ask"))
        kind = KINDS[step_type]

        assert kind.resume(ctx, db, run, None, step, [step], {"usd": 2.0}) == LaunchAttempt(
            1, {"usd": 2.0}
        )

        db.add(Attempt(step_id=step.id, number=1, directory="/d", limits={}))
        db.add(Attempt(step_id=step.id, number=2, directory="/d", limits={}))
        db.flush()

        assert kind.resume(ctx, db, run, None, step, [step], {}) == LaunchAttempt(3, {})


# --- an Attempt ends ---------------------------------------------------------------------------


@pytest.mark.parametrize("step_type", KINDS)
def test_an_attempt_that_passed_everything_succeeds_the_step_with_its_output(
    step_type: str, ctx: StepContext
) -> None:
    definition = a_definition(step_type)
    run, step, attempt = a_run(definition), a_step(definition), an_attempt()

    progress = KINDS[step_type].attempt_ended(ctx, None, run, step, attempt, {"a": 1}, None)

    assert progress == Done()
    assert (step.output, attempt.state) == ({"a": 1}, "succeeded")


def test_an_output_that_fails_on_fails_the_step_and_the_attempt_with_what_the_checks_found(
    ctx: StepContext,
) -> None:
    definition = a_definition(fails_on={"outcome": ["blocked"]})
    run, step, attempt = a_run(definition), a_step(definition), an_attempt()

    progress = AGENT.attempt_ended(
        ctx, None, run, step, attempt, {"outcome": "blocked"}, found(None, "Branches moved.")
    )

    assert progress == Failed("fails_on", "outcome is blocked. Branches moved.")
    assert (attempt.state, attempt.reason) == ("failed", "fails_on")
    assert step.output == {"outcome": "blocked"}


def test_what_the_checks_found_fails_the_step_but_keeps_the_output_for_an_accept(
    ctx: StepContext,
) -> None:
    definition = a_definition()
    run, step, attempt = a_run(definition), a_step(definition), an_attempt()

    progress = AGENT.attempt_ended(
        ctx, None, run, step, attempt, {"a": 1}, found("refs_changed", "Branch x moved.")
    )

    assert progress == Failed("refs_changed", "Branch x moved.")
    assert (attempt.state, attempt.reason, step.output) == ("failed", "refs_changed", {"a": 1})


def test_an_output_with_questions_leaves_the_run_asking_after_a_succeeded_attempt(
    ctx: StepContext,
) -> None:
    definition = a_definition(ask={"when": {"outcome": ["needs_info"]}, "questions": "comment"})
    run, step, attempt = a_run(definition), a_step(definition), an_attempt()
    output = {"outcome": "needs_info", "comment": "Which version?"}

    progress = AGENT.attempt_ended(ctx, None, run, step, attempt, output, None)

    assert progress == Asking("Which version?")
    assert attempt.state == "succeeded"


def test_a_failure_wins_over_questions(ctx: StepContext) -> None:
    definition = a_definition(
        ask={"when": {"outcome": ["needs_info"]}, "questions": "comment"},
        fails_on={"outcome": ["needs_info"]},
    )
    run, step, attempt = a_run(definition), a_step(definition), an_attempt()
    output = {"outcome": "needs_info", "comment": "Which version?"}

    progress = AGENT.attempt_ended(ctx, None, run, step, attempt, output, None)

    assert isinstance(progress, Failed) and progress.reason == "fails_on"


def test_the_attempt_of_a_verify_round_does_not_change_the_output_of_the_step(
    ctx: StepContext,
) -> None:
    definition = a_definition(verify={"commands": []})
    run, step, attempt = a_run(definition), a_step(definition), an_attempt(2)
    step.output = {"work": "done"}
    attempt.verify_round = {"number": 1, "rounds": 2}
    output = {"outcome": "fixed", "summary": " Fixed it. ", "questions": ""}

    progress = AGENT.attempt_ended(
        ctx, None, run, step, attempt, output, found("worktree_failed", "No worktree.")
    )

    assert progress == Failed("worktree_failed", "No worktree.")
    assert step.output == {"work": "done"}
    assert attempt.verify_round["summary"] == "Fixed it."


# --- Accept ------------------------------------------------------------------------------------


@pytest.mark.parametrize("step_type", KINDS)
def test_accepting_counts_the_step_as_succeeded_and_goes_on(
    step_type: str, ctx: StepContext
) -> None:
    definition = a_definition(step_type)
    run, step = a_run(definition), a_step(definition, "failed")
    last = an_attempt(state="failed", reason="refs_changed")
    step.output = {"a": 1}

    progress = KINDS[step_type].accept(ctx, None, run, None, step, last)

    assert progress == Done()
    assert (step.state, step.accepted, last.state, last.reason) == (
        "succeeded",
        True,
        "succeeded",
        None,
    )


def test_accepting_an_output_with_questions_asks_them_and_the_step_is_not_finished(
    ctx: StepContext,
) -> None:
    definition = a_definition(ask={"when": {"outcome": ["needs_info"]}, "questions": "comment"})
    run, step = a_run(definition), a_step(definition, "failed")
    step.output = {"outcome": "needs_info", "comment": "Which one?"}

    progress = AGENT.accept(ctx, None, run, None, step, an_attempt(state="failed"))

    assert progress == Asking("Which one?")
    assert (step.state, step.finished_at, step.accepted) == ("succeeded", None, True)


def test_accepting_after_a_verify_round_takes_its_commit_and_verifies_again(
    ctx: StepContext,
) -> None:
    definition = a_definition(verify={"commands": []})
    run, step = a_run(definition), a_step(definition, "failed")
    last = an_attempt(3, state="failed", reason="refs_changed", verification={"passed": False})
    last.verify_round = {"number": 2, "rounds": 3}

    progress = AGENT.accept(ctx, None, run, None, step, last)

    assert progress == LaunchAttempt(4, {"usd": 1.0})
    assert (step.state, step.accepted, last.state) == ("running", True, "succeeded")
    assert last.verification["again"] is True
