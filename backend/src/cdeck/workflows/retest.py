"""A Retry of a Failed Merge step whose branch has moved since the step named by `tested` ran goes
back to that step, so that the new commit is tested before it is merged (ADR-0073).

`of` says whether it does, and `set_aside` marks the records it goes back over as `replaced`: the
Steps from there on run again as new records, so that a Gate among them asks again. A commit the
Merge step made itself, by `resolve` or `fix_checks`, is such a move only where no Verify command or
check passed on it, so that it does not count as tested by the step's own rule.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.git import Git, GitError
from cdeck.workflows import merge_verdict
from cdeck.workflows.merge_step import deciding
from cdeck.workflows.models import Run, Step, live
from cdeck.workflows.run_lookup import step_definition


@dataclass(frozen=True)
class Retest:
    """`record` is that of the step named by `tested`. `blocked` is why it is not run again, in
    words, and the Retry then fails at the Merge step once more.
    """

    record: Step
    blocked: str | None

    @property
    def note(self) -> str:
        """What the Retry does, as the Run page says it."""
        if self.blocked is not None:
            return f"The branch has moved, and this Retry fails again. {self.blocked}"
        return (
            f"The branch has moved since `{self.record.key}` ran, so `{self.record.key}` runs "
            "again on it, and then what follows it."
        )


@dataclass(frozen=True)
class Again:
    """What the first Step that runs again takes over from the Retry: the head of the branch,
    which the Retry accepts, and the limits of its Attempt.
    """

    head: str | None
    limits: dict[str, Any]


def of(db: Session, git: Git, run: Run, merge: Step, steps: list[Step]) -> Retest | None:
    """What the Retry of the Merge step `merge`, where the Run Failed, does about `tested`; None
    where it carries on as any Retry of that step does.
    """
    definition = step_definition(run, merge)
    claims = merge_verdict.claims_of(db, run, definition, merge.id)
    if claims.test is None or claims.test_left is None:
        return None  # the step names no test, or that never ran
    task = get_task(db, run.task_id)
    if task.worktree_branch is None:
        return None
    try:
        directory = get_project(db, task.project_id).working_dir
        head = git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
    except GitError:
        return None
    if head is None or head == claims.test_left:
        return None
    if head in claims.verified:
        return None
    # A commit of the step's own counts as tested by its own rule, unless that rule just said no.
    own = deciding.facts_of(db, run, merge).own_commits
    if head in own and merge.failure_reason != "merge_not_tested":
        return None
    record = next(
        (s for s in reversed(live(steps)) if s.key == claims.test.step and s.state != "skipped"),
        None,
    )
    return None if record is None else Retest(record, claims.test_blocked)


def set_aside(db: Session, steps: list[Step], record: Step) -> None:
    """Mark `record` and every Step recorded after it as replaced."""
    for step in steps:
        if step.position >= record.position:
            step.replaced = True
            db.add(step)
