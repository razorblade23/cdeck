"""The `StepKind` Protocol (ADR-0056): what a Step kind implements, so that `Runs` asks the kind
instead of branching on `Step.type`. Like `run_context`, this imports nothing from `runs`.

The synchronous hooks (`begin`, `resume`, `accept`, `attempt_ended`) answer with a `Progress`,
which the core applies with `ctx.settle`. `look` writes to git or GitHub between two transactions,
so it keeps the transaction of `run_context` and ends with `ctx.settle` itself.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Protocol

from cdeck.workflows.step_kinds.progress import CarryOutAtLook, Done

if TYPE_CHECKING:  # only for the signatures: `occupancy`, which the board imports, imports this
    from sqlmodel import Session

    from cdeck.board.models import Task
    from cdeck.workflows.models import Attempt, Run, Step
    from cdeck.workflows.run_context import AgentSteps
    from cdeck.workflows.step_kinds.progress import Progress


GROUPS = ("Work", "Decide", "Record", "Child Tasks", "Ship")
"""The groups of Step kinds, in the order the editor shows them."""


class StepKind(Protocol):
    type: str
    """The `Step.type` of the kind, as the Workflow file's `type:` spells it."""

    group: str
    """The group the editor lists the kind under, one of `GROUPS`. Every kind says it: `KindBase`
    has no default.
    """

    runs_attempts: bool
    """Whether the Step is carried out by Attempts the core launches (an Agent or Model step)."""

    carried_out_at_look: bool
    """Whether cdeck carries the Step out itself when the Run is looked at, no transaction open."""

    merges_task: bool
    """Whether the Step merges the Task's branch, which a Sync must then leave alone."""

    works_with_agent: bool
    """Whether an Agent with tools works on the Attempts of the Step, which can then be Steered
    and have an Activity line.
    """

    has_tools: bool
    """Whether the Agent of an Attempt of the Step has tools and the Task's files (a Model step's
    has neither).
    """

    warns_near_limit: bool
    """Whether the Run's Notification tells that an Attempt of the Step came near its time limit."""

    waits_at_gate: bool
    """Whether the Step, while it waits, holds the Run At a Gate for the user's Answer."""

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """Whether a Step of this definition may change files (what `occupancy` counts)."""
        ...

    def nested(self, definition: dict[str, Any]) -> list[dict[str, Any]]:
        """The Steps the definition holds within it, those of every branch of a Condition."""
        ...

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
        """The Step was just added to the Run: how far it comes at once."""
        ...

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        """Carry the Step out, as the Run is looked at, and settle it. Whether anything changed."""
        ...

    def waits_to_start(self, step: Step) -> bool:
        """Whether a Queued Run's Step waits to start an Attempt."""
        ...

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
        """An Attempt of the Step succeeded, with an output that fits its schema."""
        ...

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
        """Carry the Step on after a Retry has reset it and its Run."""
        ...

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
        """Retry the failed or cancelled Step. `KindBase` has the generic reset, then `resume`."""
        ...

    def verified(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt
    ) -> Progress:
        """The Verify commands of the Attempt passed, and the checks after them: how far the Step
        comes.
        """
        ...

    def verify_failure(self, ctx: AgentSteps, step: Step, message: str) -> tuple[str, str]:
        """The reason and message with which the Step fails where its Verify commands, and the
        rounds to fix them, did not make them pass. `message` says what failed.
        """
        ...

    def verify_round_launched(self, ctx: AgentSteps, step: Step) -> None:
        """A Verify round was launched: its Attempt runs, or the Step waits for a place for it."""
        ...

    def keep_for_accept(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt, note: str
    ) -> None:
        """The Verify commands passed and the Step is to fail because refs changed: keep what an
        Accept needs, before the Step fails.
        """
        ...

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        """Whether the Step, which failed because refs changed, may be Accepted."""
        ...

    def check_accept(
        self, ctx: AgentSteps, db: Session, task: Task, step: Step, last: Attempt | None
    ) -> None:
        """Refuse an Accept of the Step, by raising, if it can't be carried out. Nothing has been
        changed yet.
        """
        ...

    def accept(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        last: Attempt | None,
    ) -> Progress:
        """The user Accepted the Step: the kind changes the Step and its last Attempt for it (see
        `reopen_for_accept`) and answers how far it comes.
        """
        ...


def joined(message: str | None, note: str) -> str | None:
    """The reason a Step failed for, followed by what the checks found, if anything."""
    return " ".join(part for part in (message, note) if part) or None


def reopen_for_accept(step: Step, last: Attempt | None) -> None:
    """What an Accept does to a Step that is then carried out again at the look: its last Attempt
    counts as succeeded and the Step is running again, Accepted.
    """
    from cdeck.board.models import utcnow  # here: the board imports `occupancy`, which imports this

    if last is not None:
        last.state, last.reason = "succeeded", None
    step.state, step.accepted, step.finished_at = "running", True, None
    step.started_at = utcnow()  # a look begun before is stale now


class KindBase:
    """What a kind need not say again: the generic Retry, and no Attempts or file changes."""

    runs_attempts = False
    carried_out_at_look = False
    merges_task = False
    works_with_agent = False
    has_tools = False
    warns_near_limit = False
    waits_at_gate = False

    def changes_files(self, definition: dict[str, Any]) -> bool:
        return False

    def nested(self, definition: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    def waits_to_start(self, step: Step) -> bool:
        return False

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        raise NotImplementedError  # only a kind whose Step is carried out at the look is asked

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
        raise NotImplementedError  # only a kind that runs Attempts is asked

    def verified(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt
    ) -> Progress:
        ctx.note_head(db, run, step)
        return Done()

    def verify_failure(self, ctx: AgentSteps, step: Step, message: str) -> tuple[str, str]:
        return "verify_failed", message

    def verify_round_launched(self, ctx: AgentSteps, step: Step) -> None:
        pass

    def keep_for_accept(
        self, ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt, note: str
    ) -> None:
        pass

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return True

    def check_accept(
        self, ctx: AgentSteps, db: Session, task: Task, step: Step, last: Attempt | None
    ) -> None:
        pass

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
        raise NotImplementedError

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
        """The generic reset of the Step and its Run, then `resume`."""
        ctx.reset_for_retry(db, run, task, step, last, verify_again=verify_again, recorded=recorded)
        ctx.settle(db, run, step, self.resume(ctx, db, run, task, step, steps, limits))

    def accept(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        last: Attempt | None,
    ) -> Progress:
        raise NotImplementedError


class LookedAtKind(KindBase, ABC):
    """A kind whose Step is carried out by cdeck itself at the look: it begins, and begins again
    after a Retry, as `CarryOutAtLook`. Such a Step fails for no reason an Accept answers.
    """

    carried_out_at_look = True

    @abstractmethod
    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool: ...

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
        return CarryOutAtLook()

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
        return CarryOutAtLook()

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False
