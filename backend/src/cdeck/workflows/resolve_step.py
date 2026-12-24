"""The Step kind of the one Step of the Run you ask to resolve a Conflict with the default branch
(ADR-0068), which `resolve_run` supplies in code; no file can have it. It carries the rounds a Merge
step with `resolve:` carries, and pushes and merges nothing: once there is no Conflict left it
succeeds, and the Resolutions stay on the branch, tested or not.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Task
from cdeck.board.task_lookup import get_task
from cdeck.git import GitError
from cdeck.workflows import branch_merging, round_hooks
from cdeck.workflows.models import RESOLVE_STEP_TYPE, Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import step_definition
from cdeck.workflows.step_kinds import CarryOutAtLook, Done, Failed, Progress


def _carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """With no round under way, look at the branch: begin a round where it conflicts with the
    default branch, and succeed where it does not. Whether anything changed.
    """
    look = ctx.begin_look(step)
    if branch_merging.round_under_way(step):
        return branch_merging.carry_round(ctx, db, run, step, look)
    task = get_task(db, run.task_id)
    worktree, branch = task.worktree_path, task.worktree_branch
    rounds = round_hooks.rounds_of(step_definition(run, step))
    assert rounds is not None
    db.commit()  # no transaction stays open while git is asked
    head, conflicting, problem = None, [], None
    if worktree is None or branch is None:
        problem = Failed("worktree_failed", "The Task has no Worktree to resolve in.")
    else:
        try:
            head = ctx.git.branch_head(worktree, branch)
            conflicting = ctx.git.default_branch_conflicts(worktree, branch)
        except GitError as error:
            problem = Failed("merge_unchecked", str(error))
    if not ctx.relock(db, run, step, look):
        return False
    resolved = (step.output or {}).get("resolved") or []
    if problem is None and conflicting:
        if protected := branch_merging.only_yours(conflicting):
            problem = Failed(
                "merge_conflict",
                f"It conflicts in files no Agent may write: {', '.join(protected)}. "
                "Only you can resolve them.",
            )
        elif len(resolved) >= rounds:
            problem = Failed(
                "merge_conflict",
                f"It was resolved in {len(resolved)} round{'s' if len(resolved) != 1 else ''}, as "
                "many as `resolve:` allows, and conflicts again.",
            )
    if problem is not None:
        ctx.settle(db, run, step, problem)
    elif conflicting:
        assert worktree is not None and branch is not None and head is not None
        step.output = {"resolved": resolved}
        branch_merging.begin_round(step, branch, worktree, head)
    else:
        branch_merging.leave_rounds(ctx, step)
        ctx.notify("notify", run, _words(resolved))
        ctx.settle(db, run, step, Done({"resolved": resolved}))
    ctx.commit(db)
    return True


def _words(resolved: list[dict[str, Any]]) -> str:
    """What the Notification of the Run says once the Step has succeeded."""
    if not resolved:
        return "The branch does not conflict with the default branch, so nothing was changed."
    words = "The Conflict with the default branch is resolved, and nothing is merged yet."
    return words if resolved[-1]["tested"] else f"{words} Nothing tested the Resolution."


class ResolveKind(round_hooks.RoundsKind):
    type = RESOLVE_STEP_TYPE
    group = "Ship"  # not in the schema: cdeck supplies it, so no editor shows it

    def changes_files(self, definition: dict[str, Any]) -> bool:
        return True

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

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        return _carry_out(ctx, db, run, step)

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
        return round_hooks.attempt_ended(ctx, db, run, step, attempt, output, found)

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
        """Carried out anew, with every round. The limits are those of each Attempt it starts."""
        return CarryOutAtLook(limits)

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return branch_merging.has_kept_resolution(last)

    def accept(
        self, ctx: AgentSteps, db: Session, run: Run, task: Task, step: Step, last: Attempt | None
    ) -> Progress:
        """What the Agent resolved is put back onto the branch at the next look, and verified
        again.
        """
        branch_merging.accept_resolution(step, task, last)
        return CarryOutAtLook()


RESOLVE = ResolveKind()
