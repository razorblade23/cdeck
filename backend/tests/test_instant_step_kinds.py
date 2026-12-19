"""The Gate, Notify and Condition Step kinds (ADR-0056): the hooks of each against a test context
(ADR-0054), and what each settles through it.
"""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session
from step_context import StepContext

from cdeck.workflows.models import Run, Step
from cdeck.workflows.step_kinds import AtGate, Done, Failed, KindBase, kind_for
from cdeck.workflows.step_kinds.condition import CONDITION
from cdeck.workflows.step_kinds.gate import GATE
from cdeck.workflows.step_kinds.notify import NOTIFY

KINDS = {"gate": GATE, "notify": NOTIFY, "condition": CONDITION}


@pytest.fixture
def ctx(client: TestClient) -> StepContext:
    return StepContext(client)


@pytest.fixture
def db(client: TestClient):
    with Session(client.app.state.engine) as session:
        yield session


def a_run(*steps: dict, **fields) -> Run:
    return Run(id=1, task_id=1, workflow={"steps": list(steps)}, task_title="Fix it", **fields)


def a_step(step_type: str, key: str = "s", state: str = "running", **fields) -> Step:
    return Step(run_id=1, key=key, position=0, type=step_type, state=state, **fields)


@pytest.mark.parametrize("step_type", KINDS)
def test_the_kind_is_registered_under_its_type_and_has_the_generic_retry(step_type: str) -> None:
    assert kind_for(step_type) is KINDS[step_type]
    assert KINDS[step_type].type == step_type
    assert type(KINDS[step_type]).retry is KindBase.retry


@pytest.mark.parametrize("step_type", KINDS)
def test_none_of_the_three_runs_attempts_changes_files_or_is_accepted(step_type: str) -> None:
    kind = KINDS[step_type]

    assert (kind.runs_attempts, kind.carried_out_at_look, kind.merges_task) == (
        False,
        False,
        False,
    )
    assert kind.changes_files({"type": step_type}) is False
    assert kind.can_accept(a_step(step_type), None) is False
    assert kind.waits_to_start(a_step(step_type)) is False


def test_only_a_gate_holds_the_run_at_a_gate() -> None:
    assert [t for t, kind in KINDS.items() if kind.waits_at_gate] == ["gate"]


def test_a_gate_is_begun_and_resumed_to_wait_for_the_answer(ctx: StepContext) -> None:
    step = a_step("gate")

    assert GATE.begin(ctx, None, None, None, step, {}, []) == AtGate()
    assert GATE.resume(ctx, None, None, None, step, [], {}) == AtGate()


def test_settling_what_a_gate_answers_puts_the_run_at_the_gate(
    ctx: StepContext, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ctx, "_notify", lambda *args: None)
    definition = {"id": "ok", "type": "gate", "message": "Fine?", "answers": ["yes", "no"]}
    run, step = a_run(definition, state="running"), a_step("gate", "ok", definition=definition)
    ctx.settle(db, run, step, GATE.begin(ctx, db, run, None, step, definition, [step]))

    assert (run.state, step.state) == ("at_gate", "waiting")
    assert ctx.outcomes == [("wait_at_gate", "ok")]


def test_a_notify_step_calls_for_its_message_filled_in_and_is_done(
    ctx: StepContext, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple] = []
    monkeypatch.setattr(ctx, "notify", lambda event, run, text, *_: sent.append((event, text)))
    definition = {"id": "n", "type": "notify", "message": "Done with {{ task.title }}."}
    run, step = a_run(definition), a_step("notify", "n")

    progress = NOTIFY.begin(ctx, db, run, None, step, definition, [step])

    assert progress == Done()
    assert sent == [("notify", "Done with Fix it.")]


def test_a_notify_step_whose_message_names_nothing_fails_and_sends_nothing(
    ctx: StepContext, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple] = []
    monkeypatch.setattr(ctx, "notify", lambda *args: sent.append(args))
    definition = {"id": "n", "type": "notify", "message": "Hello {{ nothing.here }}."}
    run, step = a_run(definition), a_step("notify", "n")

    progress = NOTIFY.begin(ctx, db, run, None, step, definition, [step])

    assert isinstance(progress, Failed) and progress.reason == "prompt_not_rendered"
    assert sent == []


def test_a_resumed_notify_step_reads_its_definition_from_the_step(
    ctx: StepContext, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(ctx, "notify", lambda event, run, text, *_: sent.append(text))
    definition = {"id": "n", "type": "notify", "message": "Again."}
    run, step = a_run(definition), a_step("notify", "n", definition=definition)

    assert NOTIFY.resume(ctx, db, run, None, step, [step], {}) == Done()
    assert sent == ["Again."]


CONDITION_STEP = {
    "id": "pick",
    "type": "condition",
    "value": "triage.outcome",
    "cases": {
        "ready": [{"id": "a", "type": "gate", "message": "A"}],
        "blocked": [{"id": "b", "type": "notify", "message": "B"}],
    },
    "otherwise": [{"id": "c", "type": "notify", "message": "C"}],
}


def a_condition(outcome: str | None) -> tuple[Run, Step, list[Step]]:
    steps = [
        a_step(
            "agent", "triage", "succeeded", output=None if outcome is None else {"outcome": outcome}
        )
    ]
    run = a_run(CONDITION_STEP)
    step = a_step("condition", "pick", definition=CONDITION_STEP)
    steps.append(step)
    return run, step, steps


def test_a_condition_takes_the_branch_whose_case_matches_and_skips_the_others(
    ctx: StepContext, db: Session
) -> None:
    run, step, steps = a_condition("ready")

    progress = CONDITION.begin(ctx, db, run, None, step, CONDITION_STEP, steps)

    assert progress == Done()
    assert (step.branch, step.took_otherwise) == ("ready", False)
    assert [(s.key, s.state, s.type) for s in steps[2:]] == [
        ("b", "skipped", "notify"),
        ("c", "skipped", "notify"),
    ]


def test_a_condition_with_no_matching_case_takes_otherwise(ctx: StepContext, db: Session) -> None:
    run, step, steps = a_condition("anything else")

    assert CONDITION.begin(ctx, db, run, None, step, CONDITION_STEP, steps) == Done()

    assert (step.branch, step.took_otherwise) == (None, True)
    assert [s.key for s in steps[2:]] == ["a", "b"]


def test_a_condition_whose_value_is_not_given_fails(ctx: StepContext, db: Session) -> None:
    run, step, steps = a_condition(None)

    progress = CONDITION.begin(ctx, db, run, None, step, CONDITION_STEP, steps)

    assert progress == Failed("condition_without_value", "triage.outcome has no value.")
    assert len(steps) == 2


def test_a_resumed_condition_takes_its_branch_again(ctx: StepContext, db: Session) -> None:
    run, step, steps = a_condition("blocked")

    assert CONDITION.resume(ctx, db, run, None, step, steps, {}) == Done()

    assert step.branch == "blocked"


def test_a_condition_names_the_steps_of_every_branch() -> None:
    assert [s["id"] for s in CONDITION.nested(CONDITION_STEP)] == ["a", "b", "c"]
    assert GATE.nested({"id": "g", "type": "gate"}) == []
