"""A RunContext for testing the code of a step directly (ADR-0054): the real `Runs` rules over the
test app's SQLite database, git and GitHub, that records how a step settles and does not begin the
next step. No HTTP, no observer thread.
"""

from collections.abc import Callable
from datetime import datetime

from fastapi.testclient import TestClient
from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.workflows import runs as runs_module
from cdeck.workflows.models import Run, Step
from cdeck.workflows.runs import Runs
from cdeck.workflows.step_kinds import AtGate, Done, Failed, Progress


class StepContext(Runs):
    """What a step did to its Run, in order, as `("succeed", step_key, output)`,
    `("fail", step_key, reason)` and `("wait_at_gate", step_key)`. `settled` is each Progress the
    step was settled with, as `(step_key, progress)`: a `Done`, `Failed` or `AtGate` is in
    `outcomes` too, as a step that calls `succeed`, `fail` or `wait_at_gate` records it.
    """

    def __init__(self, client: TestClient, now: Callable[[], datetime] | None = None) -> None:
        state = client.app.state
        engine = state.engine
        registered = runs_module._runs_on.get(engine)
        super().__init__(
            engine,
            state.step_adapter,
            state.git,
            lambda: None,
            github=state.github,
            session_host=state.session_host,
            read_paths=state.read_paths,
            **({} if now is None else {"now": now}),
        )
        if registered is not None:  # the app's own Runs stays the one that announces Cancels
            runs_module._runs_on[engine] = registered
        self.outcomes: list[tuple] = []
        self.settled: list[tuple[str, Progress]] = []

    def settle(
        self, db: Session, run: Run, step: Step, progress: Progress, *, continuing: bool = False
    ) -> None:
        self.settled.append((step.key, progress))
        match progress:
            case Done(output):
                self.outcomes.append(("succeed", step.key, output))
            case Failed(reason):
                self.outcomes.append(("fail", step.key, reason))
            case AtGate():
                self.outcomes.append(("wait_at_gate", step.key))
        super().settle(db, run, step, progress, continuing=continuing)

    def fail(self, run: Run, step: Step, reason: str, message: str | None) -> None:
        self.outcomes.append(("fail", step.key, reason))
        super().fail(run, step, reason, message)

    def wait_at_gate(self, db: Session, run: Run, step: Step) -> None:
        self.outcomes.append(("wait_at_gate", step.key))
        super().wait_at_gate(db, run, step)

    def begin_next(self, db: Session, run: Run, task: Task, *, continuing: bool = False) -> None:
        """The next step is never begun: a test looks at where this one ended."""
