"""What the Agent and Model Step kinds share (ADR-0056): both are carried out by Attempts, which
the core launches, supervises and reads the outcome of (`LaunchAttempt` asks for one, and
`attempt_ended` hears of its end), and both take what an Attempt gave the same way.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task, utcnow
from cdeck.workflows import rendering, verify_rounds, verifying
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import attempt_definition, last_attempt, matching_field
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import (
    Asking,
    Done,
    Failed,
    LaunchAttempt,
    Progress,
    Running,
)


def fails_on_problem(fails_on: dict[str, list[str]] | None, output: Any) -> str | None:
    """Which field of the output has a value the step's `fails_on` names, in words, or None."""
    if (field := matching_field(fails_on, output)) is None:
        return None
    return f"{field} is {rendering.as_text(output[field])}."


def questions_of(ask: dict[str, Any] | None, output: Any) -> str | None:
    """The questions the output asks by the step's `ask`, or None if it asks nothing."""
    if not ask or matching_field(ask["when"], output) is None:
        return None
    return rendering.as_text(output[ask["questions"]])


def joined(message: str | None, note: str) -> str | None:
    """The reason a Step failed for, followed by what the checks found, if anything."""
    return " ".join(part for part in (message, note) if part) or None


class AttemptKind(KindBase):
    """A Step carried out by Attempts. Its Attempts start at once, or wait their turn in the
    Queue, which the core sees to.
    """

    runs_attempts = True

    def begin(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        definition: dict[str, Any],
        steps: list[Step],
    ) -> Progress:
        return LaunchAttempt(1, {})

    def resume(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        steps: list[Step],
        limits: dict[str, Any],
    ) -> Progress:
        """The next Attempt, under the limits the Retry gives."""
        assert step.id is not None
        last = last_attempt(db, step.id)
        return LaunchAttempt((last.number if last else 0) + 1, limits)

    def attempt_ended(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        step: Step,
        attempt: Attempt,
        output: Any,
        found: Any,
    ) -> Progress:
        """An Attempt succeeded, with an output that fits the step's schema. The step fails where
        `fails_on` names the output or the checks after it found something, asks where its `ask`
        has questions, runs its Verify commands if it has any, and otherwise succeeds. `found` is
        what the checks after the step found, if they were made.
        """
        definition = attempt_definition(run, step)
        note = found.note() if found else ""
        if attempt.verify_round is not None:  # the step's output stays that of its work
            return verify_rounds.take(ctx, db, run, step, attempt, output, found, definition)
        step.output = output
        if (failing := fails_on_problem(definition.get("fails_on"), output)) is not None:
            attempt.state, attempt.reason = "failed", "fails_on"
            return Failed("fails_on", joined(failing, note))
        if found is not None and (code := found.reason()) is not None:
            # The output is kept, so that Accept can carry the Run on with it.
            attempt.state, attempt.reason = "failed", code
            return Failed(code, note)
        ctx.note_head(db, run, step)
        # Only a Step that passed everything above can ask: a failure wins (ADR-0021).
        if (questions := questions_of(definition.get("ask"), output)) is not None:
            attempt.state = "succeeded"
            return Asking(questions)
        if "verify" in definition:
            verifying.start(ctx, run, step, attempt, definition)  # still Running
            return Running()
        attempt.state = "succeeded"
        return Done()

    def accept(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        last: Attempt | None,
    ) -> Progress:
        """The Step counts as succeeded, with the output its last Attempt gave: it asks where its
        `ask` has questions, and the Run goes on. After a Verify round, whose commit is taken as
        it is, the commands run again instead (ADR-0053).
        """
        if last is not None and last.verify_round is not None:
            last.state, last.reason = "succeeded", None
            verify_rounds.ask_again(last, retried=False)
            step.state, step.accepted, step.finished_at = "running", True, None
            return LaunchAttempt(last.number + 1, dict(last.limits))
        if last is not None:
            last.state, last.reason = "succeeded", None
        step.state, step.accepted, step.finished_at = "succeeded", True, utcnow()
        ctx.note_head(db, run, step)  # the branch as it stands at Accept
        ask = attempt_definition(run, step).get("ask")
        if last is not None and (questions := questions_of(ask, step.output)) is not None:
            step.finished_at = None
            return Asking(questions)
        return Done()
