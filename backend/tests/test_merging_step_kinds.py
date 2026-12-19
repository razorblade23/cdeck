"""The Combine and Blockers Step kinds (ADR-0056, ADR-0055): the facts and hooks of each, against a
test context (ADR-0054). What the merging does at a look, an Attempt's end and an Accept is
tested over a Run in `test_branch_merging_front.py` and the Combine and Blockers files.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from step_context import StepContext

from cdeck.workflows.branch_merging import BLOCKERS_KIND, COMBINE_KIND
from cdeck.workflows.models import Run, Step
from cdeck.workflows.step_kinds import CarryOutAtLook, kind_for

KINDS = {"combine": COMBINE_KIND, "blockers": BLOCKERS_KIND}


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


def a_step(step_type: str) -> Step:
    return Step(run_id=1, key="s", position=0, type=step_type, state="failed")


def a_run(*steps: dict) -> SimpleNamespace:
    """What a kind reads of a Run to tell how its Step is defined."""
    return SimpleNamespace(workflow={"steps": list(steps)})


@pytest.mark.parametrize("step_type", KINDS)
def test_the_kind_is_registered_and_carried_out_at_the_look(step_type: str) -> None:
    kind = KINDS[step_type]

    assert kind_for(step_type) is kind and kind.type == step_type
    assert (kind.carried_out_at_look, kind.runs_attempts, kind.merges_task) == (
        True,
        False,
        False,
    )


@pytest.mark.parametrize("step_type", KINDS)
def test_a_merging_step_is_begun_to_be_carried_out_at_the_look(
    step_type: str, ctx: StepContext
) -> None:
    assert KINDS[step_type].begin(ctx, None, None, None, a_step(step_type), {}, []) == (
        CarryOutAtLook()
    )


def test_only_a_combine_step_with_a_resolve_has_an_agent_that_changes_files() -> None:
    assert COMBINE_KIND.changes_files({"type": "combine"}) is False
    assert COMBINE_KIND.changes_files({"type": "combine", "resolve": {}}) is True
    assert BLOCKERS_KIND.changes_files({"type": "blockers"}) is True


def test_a_combine_step_that_resolves_is_resumed_with_the_limits_of_its_attempts(
    ctx: StepContext,
) -> None:
    step = a_step("combine")
    run = a_run({"id": "s", "type": "combine", "resolve": {}})

    progress = COMBINE_KIND.resume(ctx, None, run, None, step, [step], {"max_turns": 3})

    assert progress == CarryOutAtLook({"max_turns": 3})


def test_a_combine_step_that_merges_all_at_once_is_resumed_with_no_limits(
    ctx: StepContext,
) -> None:
    step = a_step("combine")
    run = a_run({"id": "s", "type": "combine"})

    assert COMBINE_KIND.resume(ctx, None, run, None, step, [step], {"max_turns": 3}) == (
        CarryOutAtLook()
    )


@pytest.mark.parametrize("step_type", KINDS)
def test_a_merging_step_is_accepted_only_where_the_attempt_kept_what_it_resolved(
    step_type: str,
) -> None:
    assert KINDS[step_type].can_accept(a_step(step_type), None) is False


def test_a_merging_step_waits_to_start_only_while_it_has_a_conflict_waiting_for_a_place() -> None:
    assert COMBINE_KIND.waits_to_start(a_step("combine")) is False
    assert BLOCKERS_KIND.waits_to_start(a_step("blockers")) is False


def test_a_retry_of_a_blockers_step_leaves_it_as_it_ended_and_adds_a_step_of_its_own(
    ctx: StepContext, client: TestClient
) -> None:
    with Session(client.app.state.engine) as db:
        run = SimpleNamespace(
            id=1, state="failed", finished_at="then", cancelled_by="user", workflow={"steps": []}
        )
        step = a_step("blockers")
        step.key = "cdeck:blockers"
        added: list[Step] = []
        flushed: list[str] = []
        context = SimpleNamespace(flush_run=lambda _db: flushed.append(run.state))
        fake_db = SimpleNamespace(add=added.append)

        BLOCKERS_KIND.retry(
            context,  # type: ignore[arg-type]
            fake_db,  # type: ignore[arg-type]
            run,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            step,
            [step],
            None,
            {"max_turns": 3},
            verify_again=False,
            recorded=False,
        )

        assert (run.state, run.finished_at, run.cancelled_by) == ("running", None, None)
        assert flushed == ["running"]  # the Run is written before the new step is
        assert step.state == "failed"  # the step stays as it ended
        [new] = added
        assert (new.type, new.key, new.position, new.waiting_limits) == (
            "blockers",
            "cdeck:blockers:2",
            1,
            {"max_turns": 3},
        )
        assert db.exec(select(Run)).all() == []  # nothing else was written
