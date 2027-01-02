"""What step code reaches `Runs` through: the `RunContext` Protocol, and the types of its races
(ADR-0054). This module imports nothing from `runs`, so step modules can import it at the top.

A step that asks git or GitHub with no write lock held does it as a transaction in three parts:

    look = ctx.begin_look(step)
    db.commit()            # no transaction stays open while git or GitHub is asked
    ...                    # the outside part: slow, and `ctx.still_unfinished(look)` may be asked
    if not ctx.relock(db, run, step, look):
        return False       # ended, or begun again by a Retry: nothing is written
    ctx.settle(db, run, step, Done())    # or Failed(...)
    ctx.commit(db)

A transaction with no outside part starts with `ctx.lock(db)` instead of `relock`.
"""

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.git import Git
from cdeck.github import GitHub
from cdeck.session_host import SessionHost
from cdeck.workflows import rendering
from cdeck.workflows.activity import ActivityLines
from cdeck.workflows.branch_merging import CombineMerge
from cdeck.workflows.checks import Findings
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.notifications import RunEvent, RunNotification
from cdeck.workflows.step_kinds.progress import Progress
from cdeck.workflows.validation_context import ValidationContext


class RunContext(Protocol):
    """What the code of a step may ask of the Runs it runs in."""

    @property
    def git(self) -> Git: ...

    @property
    def github(self) -> GitHub | None: ...

    def now(self) -> datetime:
        """The time, as the Runs read it."""
        ...

    def settle(
        self, db: Session, run: Run, step: Step, progress: Progress, *, continuing: bool = False
    ) -> None:
        """Apply what a Step kind answered with (ADR-0056): `Done` succeeds the Step (as
        `succeed`) and goes on, `Failed` fails it and the Run (as `fail`), `AtGate`, `Asking` and
        `AtJoin` put the Run where it waits, `CarryOutAtLook` and `Running` leave the Step running
        (the first with the limits of the Attempts it may start), and `LaunchAttempt` begins an
        Attempt. `continuing` says that the Run goes straight on from a Step that just succeeded,
        so that the next Step it reaches may take the free place ahead of older Queued Runs of its
        Priority or lower.
        """
        ...

    def fail(self, run: Run, step: Step, reason: str, message: str | None) -> None:
        """Fail the Step and the Run, and call for a Notification: `settle` with `Failed`."""
        ...

    def begin_next(self, db: Session, run: Run, task: Task, *, continuing: bool = False) -> None:
        """Reach the Run's next Step, or complete the Run if there is none."""
        ...

    def succeed(
        self, db: Session, run: Run, step: Step, output: dict[str, Any] | None = None
    ) -> None:
        """Settle the Step as succeeded (with `output`, if given): it waits for nothing, finished
        now, the Run running, and the Run goes on with `begin_next`: `settle` with `Done`.
        """
        ...

    def wait_at_gate(self, db: Session, run: Run, step: Step) -> None:
        """Put the Run At a Gate, waiting for the user's Answer."""
        ...

    def notify(
        self,
        event: RunEvent,
        run: Run,
        text: str,
        step_id: int | None = None,
        answers: list[str] | None = None,
    ) -> None:
        """Call for a Notification, to be sent when the transaction in hand commits."""
        ...

    def check_merges_after_commit(self, task_id: int) -> None:
        """Ask git, once the transaction in hand commits, whether the Task's blockers in Done
        have merged, which may free it before the observer's look.
        """
        ...

    def begin_look(self, step: Step) -> "Look":
        """Begin a look at the Step, to be carried out with no write lock held."""
        ...

    def relock(self, db: Session, run: Run, step: Step, look: "Look") -> bool:
        """Take the write lock after an outside part, forget what is due, and refresh the Run and
        Step. If the Run has ended, the Step isn't running or the look is stale, roll back and
        return False.
        """
        ...

    def lock(self, db: Session) -> None:
        """Take the write lock and forget what is due, for a transaction with no outside part."""
        ...

    def still_unfinished(self, look: "Look") -> None:
        """Mid-flight check: raise `RunEnded` if the Run has ended or the look is stale."""
        ...

    def commit(self, db: Session) -> None:
        """Commit, then do what the transaction made due. The only way a transaction that called
        for Notifications commits.
        """
        ...


class AgentSteps(RunContext, Protocol):
    """What the code of a step that starts Agents may also ask of the Runs: Sessions, Worktrees,
    step adapters, validation and limits (ADR-0054). A module that needs none of it takes
    `RunContext`. (The kinds of ADR-0056 take it as their context.)
    """

    instance: str
    """Tells the Verify commands which cdeck started them."""

    @property
    def engine(self) -> Engine: ...

    def values(self, db: Session, run: Run, steps: list[Step]) -> rendering.Values:
        """What the Run's Steps may name, with the local context filled in from the Project."""
        ...

    def comment_on_issue(
        self,
        repo: str,
        number: int,
        run_id: int | None,
        key: str,
        comment: str,
        marker: str,
        look: "Look",
    ) -> None:
        """Post the Comment, unless the Issue has one with this marker already. Raises
        `RunEnded` if the Run was ended, or the Step begun again, since the look began.
        """
        ...

    def sync_project(self, project_id: int) -> None:
        """Sync the Project with GitHub after a write to it, if cdeck has a Sync to run."""
        ...

    def reset_for_retry(
        self,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        last: Attempt | None,
        *,
        verify_again: bool,
        recorded: bool,
    ) -> None:
        """The generic part of a Retry: the Step and its Run are as if running again."""
        ...

    def flush_run(self, db: Session) -> None:
        """Write the Run's change, raising the refusal for a Task that another request has begun
        an unfinished Run for meanwhile, with the transaction rolled back.
        """
        ...

    @property
    def session_host(self) -> SessionHost | None: ...

    def changed(self) -> None:
        """Tell open pages that something changed apart from a request of theirs."""
        ...

    def has_adapter(self, agent: str) -> bool:
        """Whether there is a step adapter for the Agent."""
        ...

    def adapter_module_path(self, agent: str) -> str: ...

    def session_holds(self, task: Task) -> bool:
        """Whether the Task has a Session, or may have: it can't be told that there is none."""
        ...

    def make_worktree(self, db: Session, task: Task, run: Run) -> None:
        """Make the Task a Worktree, as a Session would be given. Raises `TurnTaken` if the
        Project's turn is taken, and RuleViolation if one can't be made.
        """
        ...

    def attempts_of(self, db: Session, step_id: int) -> list[Attempt]:
        """The Attempts of the Step."""
        ...

    def running_attempt(self, db: Session, run_id: int) -> Attempt | None:
        """The Run's Attempt that is running, if there is one."""
        ...

    @property
    def activity(self) -> ActivityLines: ...

    @property
    def agent_step_limit(self) -> int: ...

    @property
    def read_only_step_limit(self) -> int: ...

    @property
    def agent_step_ceiling(self) -> int | None: ...

    @property
    def plan_hold_percent(self) -> int | None: ...

    def is_making_worktree(self, project_id: int) -> bool:
        """Whether a Worktree is being made for a Task of the Project now."""
        ...

    def waiting_step(self, db: Session, run: Run) -> Step | None: ...

    def launch(self, to_start: "AttemptToStart", *, continuing: bool = False) -> None:
        """Begin the Attempt of an Agent step or Model step, or have it wait its turn."""
        ...

    def start_attempt(
        self,
        to_start: "AttemptToStart",
        *,
        merging: CombineMerge | dict[str, Any] | None = None,
        prompt: str | None = None,
    ) -> None:
        """Start the Attempt now, as nothing holds it up, or fail the step."""
        ...

    def wait_while_asking(self, run: Run, step: Step, attempt: Attempt, questions: str) -> None:
        """Leave the Run Asking, where it waits for the user's Answer."""
        ...

    def begin_approved(self, db: Session, run: Run, task: Task) -> int: ...

    def validation_context(self, db: Session) -> ValidationContext:
        """What a Workflow file is checked against, read now."""
        ...

    def read_workflow(self, db: Session, task: Task, workflow_id: str) -> WorkflowFile: ...

    def note_head(self, db: Session, run: Run, step: Step) -> None: ...

    def branch_head(self, db: Session, run: Run) -> str | None: ...

    def findings(self, db: Session, run: Run, step: Step, attempt: Attempt) -> Findings | None: ...

    def snapshot(self, directory: str) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]: ...

    def busy_tasks(self, db: Session, task: Task) -> list[int]: ...


@dataclass(frozen=True)
class AttemptToStart:
    """Attempt `number` of `step` that is to be begun, with what beginning it needs: the Task, the
    Run's Steps and the step as it is carried out (`definition`), under `limits` raised or set
    over those the Workflow gives.
    """

    db: Session
    run: Run
    task: Task
    step: Step
    definition: dict[str, Any]
    steps: list[Step]
    number: int
    limits: dict[str, Any]


@dataclass(frozen=True)
class Look:
    """The token of a look at a Step carried out outside the write lock (an Issue or Merge step):
    the Step's `started_at` when the look began, which a Retry sets anew. A look whose Step has
    since been begun again is stale, and is dropped like one whose Run was Cancelled, so that it
    never carries on beside the look the Retry makes.
    """

    step_id: int | None
    token: datetime | None
    run_id: int | None = None

    def is_stale(self, step: Step | None) -> bool:
        return step is None or step.started_at != self.token

    def has_ended(self, run: Run, step: Step) -> bool:
        """Whether a look at the Step settles nothing now: the Run has ended, the Step isn't
        running or the Step has been begun again since the look began. Both are read as they stand.
        """
        return (
            run.state not in ("queued", "running") or step.state != "running" or self.is_stale(step)
        )


class RunEnded(Exception):
    """The Run was ended (by a Cancel) while its step was about to write."""


@dataclass
class _Due:
    """What a transaction has made due once it has committed, kept per thread: the Notifications
    to send, and what git is asked about, as that is slow and is never done under the write lock:
    the Tasks whose blockers are in Done, and the Runs whose Failed Merge step no look had judged.
    """

    notifications: list[RunNotification] = dataclass_field(default_factory=list)
    git_checks: list[int] = dataclass_field(default_factory=list)
    unjudged: list[int] = dataclass_field(default_factory=list)
