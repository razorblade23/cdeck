"""The Agent Step kind (ADR-0056): a step an Agent, with tools in the Task's Worktree, carries
out in one or more Attempts, with Verify rounds where `verify:` is given (ADR-0052, ADR-0053).
The Attempts are the core's; this is what the step comes to as each ends.
"""

from typing import Any

from sqlmodel import Session

from cdeck.workflows import describing
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.step_kinds.attempts import AttemptKind
from cdeck.workflows.step_kinds.progress import Done, Failed, Progress


class AgentKind(AttemptKind):
    type = "agent"
    group = "Work"
    works_with_agent = True
    has_tools = True
    warns_near_limit = True

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """An Agent step does unless it says not."""
        return bool(definition.get("changes_files", True))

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
        """A step that writes the Pull request's description fails if it wrote none."""
        progress = super().attempt_ended(ctx, db, run, step, attempt, output, found)
        field = describing.body_field(step)
        if field is None or not isinstance(progress, Done):
            return progress
        value = output.get(field) if isinstance(output, dict) else None
        if isinstance(value, str) and value.strip():
            return progress
        attempt.state, attempt.reason = "failed", "description_empty"
        return Failed("description_empty")


AGENT = AgentKind()
