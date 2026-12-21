"""The Condition step kind (ADR-0056): the Run takes the branch whose case matches the value of
the step exactly, or its `otherwise`; the Steps of the branches not taken are recorded as Skipped.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task, utcnow
from cdeck.workflows import files, rendering
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import step_definition, values_of
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import Done, Failed, Progress


def take_branch(
    db: Session, run: Run, step: Step, definition: dict[str, Any], steps: list[Step]
) -> Progress:
    """Match the value against the cases: the step is Done, with the branch it took noted on it
    and the Steps of the others added as Skipped, or Failed where the value has none.
    """
    value = values_of(run, steps).get(definition["value"])
    if value is None:
        return Failed("condition_without_value", f"{definition['value']} has no value.")
    text = rendering.as_text(value)
    taken: list[dict[str, Any]] | None = None
    not_taken: list[dict[str, Any]] = []
    for case, branch in definition["cases"].items():
        if taken is None and rendering.as_text(case) == text:
            step.branch, taken = rendering.as_text(case), branch
        else:
            not_taken += branch
    if taken is None:
        step.took_otherwise, taken = True, definition["otherwise"]
    else:
        not_taken += definition["otherwise"]
    for skipped in files.walk(not_taken):
        steps.append(
            Step(
                run_id=step.run_id,
                key=skipped["id"],
                position=len(steps),
                type=skipped["type"],
                state="skipped",
                pass_number=step.pass_number,
                finished_at=utcnow(),
            )
        )
        db.add(steps[-1])
    return Done()


class ConditionKind(KindBase):
    type = "condition"
    group = "Decide"

    def nested(self, definition: dict[str, Any]) -> list[dict[str, Any]]:
        """The Steps of every branch, those of the cases and of the `otherwise`."""
        return [
            step
            for branch in (*definition["cases"].values(), definition["otherwise"])
            for step in branch
        ]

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
        return take_branch(db, run, step, definition, steps)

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
        return take_branch(db, run, step, step_definition(run, step), steps)

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        raise NotImplementedError("a Condition step is settled as it begins, not at a look")

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False


CONDITION = ConditionKind()
