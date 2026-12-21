"""The Repeat step kind (ADR-0063): a step holding Steps of its own, run again as Passes until
`until` matches or `max` is spent. The step stays running while its Passes go on; the rest, such
as ending it after the Step `until` names, is `repeating`, called from where the Run reaches its
next Step.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows import repeating
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import Opened, Progress


class RepeatKind(KindBase):
    type = "repeat"
    group = "Decide"

    def nested(self, definition: dict[str, Any]) -> list[dict[str, Any]]:
        """The Steps of its body, which `occupancy` counts."""
        return definition["steps"]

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
        return Opened(repeating.output_of(1, met=False))

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        raise NotImplementedError("a Repeat step is carried on as the Run reaches its next Step")

    def retry(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        steps: list[Step],
        last: Attempt | None,
        limits: dict[str, Any],
        *,
        verify_again: bool,
        recorded: bool,
    ) -> None:
        """A Cancel that ended the Repeat step between two of its Steps: it runs again from the
        Pass it was in, keeping its output, and the Run reaches the Step that follows.
        """
        output = step.output
        ctx.reset_for_retry(db, run, task, step, last, verify_again=verify_again, recorded=recorded)
        step.output = output
        ctx.begin_next(db, run, task)

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False


REPEAT = RepeatKind()
