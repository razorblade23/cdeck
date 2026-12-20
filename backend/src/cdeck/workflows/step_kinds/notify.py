"""The Notify step kind (ADR-0056): a Notification with the step's message, filled in, and the
Run goes straight on; if the message can't be filled in the step fails.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows import rendering
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import step_definition
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import Done, Failed, Progress


def send(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    steps: list[Step],
    definition: dict[str, Any],
) -> Progress:
    """Render the message and call for the Notification: the step is Done, or Failed where the
    message names what has no value.
    """
    values = ctx.values(db, run, steps)
    try:
        text = rendering.render(definition["message"], values)
    except rendering.RenderError as error:
        return Failed("prompt_not_rendered", str(error))
    ctx.notify("notify", run, text)
    return Done()


class NotifyKind(KindBase):
    type = "notify"
    group = "Record"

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
        return send(ctx, db, run, step, steps, definition)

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
        return send(ctx, db, run, step, steps, step_definition(run, step))

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        raise NotImplementedError("a Notify step is settled as it begins, not at a look")

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False


NOTIFY = NotifyKind()
