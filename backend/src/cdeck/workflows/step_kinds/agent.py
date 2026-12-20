"""The Agent Step kind (ADR-0056): a step an Agent, with tools in the Task's Worktree, carries
out in one or more Attempts, with Verify rounds where `verify:` is given (ADR-0052, ADR-0053).
The Attempts are the core's; this is what the step comes to as each ends.
"""

from typing import Any

from cdeck.workflows.step_kinds.attempts import AttemptKind


class AgentKind(AttemptKind):
    type = "agent"
    group = "Work"
    works_with_agent = True
    has_tools = True
    warns_near_limit = True

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """An Agent step does unless it says not."""
        return bool(definition.get("changes_files", True))


AGENT = AgentKind()
