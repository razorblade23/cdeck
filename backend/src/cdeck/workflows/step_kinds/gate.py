"""The Gate step kind (ADR-0051, ADR-0056): the Run waits At a Gate for the user's Answer. The
Answer, and Cancel, are verbs of the `branch_merging` front, which `Runs` calls as the Gate's
Step asks.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.step_kinds.kind import KindBase
from cdeck.workflows.step_kinds.progress import AtGate, Progress


class GateKind(KindBase):
    type = "gate"
    group = "Decide"
    waits_at_gate = True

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
        return AtGate()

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
        return AtGate()

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        raise NotImplementedError("a Gate waits for an Answer, not for a look")

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False


GATE = GateKind()
