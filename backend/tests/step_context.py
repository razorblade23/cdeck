"""A RunContext for testing the code of a step directly (ADR-0054): the real `Runs` rules over the
test app's SQLite database, git and GitHub, that records how a step settles and does not begin the
next step. No HTTP, no observer thread.
"""

from fastapi.testclient import TestClient
from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows import runs as runs_module
from cdeck.workflows.models import Run, Step
from cdeck.workflows.runs import Runs


class StepContext(Runs):
    """What a step did to its Run, in order, as `("succeed", step_key, output)`,
    `("fail", step_key, reason)` and `("wait_at_gate", step_key)`.
    """

    def __init__(self, client: TestClient) -> None:
        state = client.app.state
        engine = state.engine
        registered = runs_module._runs_on.get(engine)
        super().__init__(
            engine,
            state.step_adapter,
            state.git,
            lambda: None,
            github=state.github,
            read_paths=state.read_paths,
        )
        if registered is not None:  # the app's own Runs stays the one that announces Cancels
            runs_module._runs_on[engine] = registered
        self.outcomes: list[tuple] = []

    def succeed(self, db: Session, run: Run, step: Step, output: dict | None = None) -> None:
        self.outcomes.append(("succeed", step.key, output))
        super().succeed(db, run, step, output)

    def fail(self, run: Run, step: Step, reason: str, message: str | None) -> None:
        self.outcomes.append(("fail", step.key, reason))
        super().fail(run, step, reason, message)

    def wait_at_gate(self, db: Session, run: Run, step: Step) -> None:
        self.outcomes.append(("wait_at_gate", step.key))
        super().wait_at_gate(db, run, step)

    def begin_next(self, db: Session, run: Run, task: Task) -> None:
        """The next step is never begun: a test looks at where this one ended."""
