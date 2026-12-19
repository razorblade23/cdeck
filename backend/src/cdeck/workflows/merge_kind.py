"""The Merge Step kind (ADR-0042, ADR-0048, ADR-0056): what the Run does at a Merge step, which
merges the Task's branch through its Pull request and holds back rather than guesses. The logic is
in `merge_steps` (what a look comes to) and `merge_fixes` (a round of fixing failed checks); this
is the kind that `Runs` finds in the registry, and the look that ties them to a transaction.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import Project, Task, as_utc
from cdeck.workflows import merge_fixes, merge_steps
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, Look
from cdeck.workflows.run_lookup import step_definition
from cdeck.workflows.step_facts import merged_record
from cdeck.workflows.step_kinds import (
    CarryOutAtLook,
    Done,
    Failed,
    KindBase,
    Progress,
    Skipped,
)
from cdeck.workflows.step_kinds.kind import reopen_for_accept


def stands(
    ctx: AgentSteps, run_id: int, look: Look | None = None
) -> merge_steps.Skipped | merge_steps.Stopped | None:
    """Read afresh, just before a Merge step writes to GitHub: whether it may still go on, or
    what it comes to now. The Project is read in a session of its own, with no lock held.
    """
    with Session(ctx.engine) as fresh:
        run = fresh.get(Run, run_id)
        if run is None or run.state not in ("queued", "running"):
            return merge_steps.Stopped()
        if look is not None and look.is_stale(fresh.get(Step, look.step_id)):
            return merge_steps.Stopped()
        task = fresh.get(Task, run.task_id)
        project = fresh.get(Project, task.project_id) if task else None
        if project is None:
            return merge_steps.Stopped()
        if project.github_repo is None:
            return merge_steps.Skipped("no_repo")
        if not project.merge_without_you:
            return merge_steps.Skipped("switch_off")
    return None


def _looked_lately(ctx: AgentSteps, step: Step) -> bool:
    looked = step.checks_looked_at
    return looked is not None and ctx.now() - as_utc(looked) < merge_steps.LOOK_EVERY


def _kept_wait(step: Step) -> merge_steps.Wait | None:
    """What a Merge step that waits for checks kept, None for one that does not wait yet."""
    stored = merge_steps.stored_output(step.output)
    if step.checks_wait_started_at is None or stored is None:
        return None
    return merge_steps.Wait(
        stored.url,
        stored.head,
        stored.method,
        step.checks_wait_started_at,
        step.checks_seen,
        stored.fixes,
    )


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Merge the Task's branch through its Pull request, if the Project lets Runs merge without
    you and nothing doubtful was found, and carry the Run on; or Skip the step, or fail it,
    leaving the branch as it is. Whether anything changed.

    GitHub and git's network are asked with no transaction open and the write lock free. The
    Run is read again just before anything is written to GitHub, and so is the Project's
    switch: a Cancel or a switch turned off since then is obeyed. A Cancel that comes between
    that and GitHub's merge can't be: the merge is then recorded on the Step, the Run stays
    Cancelled, and the Task is finished all the same, as its code is on the default branch.
    The step only records the merge: the Task is finished once the Run has ended
    (`ctx.finish_merged_tasks`), as moving a Task to Done would Cancel the Run.
    """
    assert run.id is not None
    run_id = run.id
    look = ctx.begin_look(step)
    if merge_fixes.awaits_attempt(step):  # a round of fixing failed checks is under way
        return merge_fixes.carry_on(ctx, db, run, step)
    waiting = step.checks_wait_started_at is not None
    if waiting and _looked_lately(ctx, step) and stands(ctx, run_id) is None:
        return False  # GitHub is asked about the checks no oftener than that
    facts = merge_steps.facts_of(db, run, step, merge_fixes.rounds_of(step_definition(run, step)))
    kept = _kept_wait(step)
    db.commit()  # no transaction stays open while GitHub or git is asked
    outcome: merge_steps.Outcome
    if (skipped := merge_steps.skip_of(facts)) is not None:
        outcome = skipped
    elif ctx.github is None:
        outcome = merge_steps.Failed("merge_github_unavailable", "cdeck has no GitHub to ask.")
    else:
        outcome = merge_steps.carry_out(
            db,
            ctx.git,
            ctx.github,
            facts,
            run_id,
            lambda: stands(ctx, run_id, look),
            ctx.now,
            kept,
        )
    if isinstance(outcome, merge_steps.Merged):
        # The merge is recorded on the Step even if the Run has ended since: the code is on the
        # default branch all the same, so this is the one outcome `relock` must not roll back.
        ctx.lock(db)
        db.refresh(run)
        db.refresh(step)
        step.output = outcome.output
        step.finish_owed = True  # in the commit that records the merge
        if not look.has_ended(run, step):
            ctx.settle(db, run, step, Done())
    else:
        if not ctx.relock(db, run, step, look) or isinstance(outcome, merge_steps.Stopped):
            db.rollback()
            return False
        if isinstance(outcome, merge_steps.Waiting):
            changed = step.checks_wait_started_at is None or step.checks_seen != outcome.wait.seen
            step.output = outcome.output
            step.checks_wait_started_at = outcome.wait.started_at
            step.checks_seen = outcome.wait.seen
            step.checks_looked_at = ctx.now()
            ctx.commit(db)
            return changed
        if isinstance(outcome, merge_steps.Fix):
            # No longer waiting for checks: the round's Attempt follows, at the next look.
            step.output = outcome.output
            step.checks_wait_started_at = step.checks_looked_at = None
            step.checks_seen = False
            ctx.commit(db)
            return True
        if isinstance(outcome, merge_steps.Skipped):
            ctx.settle(db, run, step, Skipped(merge_steps.SKIP_TEXT[outcome.reason]))
        else:
            ctx.settle(db, run, step, Failed(outcome.code, outcome.message))
    ctx.commit(db)
    ctx.finish_merged_tasks()
    return True


class MergeKind(KindBase):
    type = "merge"
    carried_out_at_look = True
    merges_branch = True
    works_with_agent = True  # of a round of fixing failed checks

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """Only a Merge step with `fix_checks` has an Agent that changes files (ADR-0048)."""
        return "fix_checks" in definition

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
        return carry_out(ctx, db, run, step)

    def waits_to_start(self, step: Step) -> bool:
        """A round of fixing failed checks, whose Attempt waits for a place."""
        return merge_fixes.starts_attempt(step)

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
        """What a round's Attempt gave is no result of the step: its commit is pushed at the next
        look (ADR-0048).
        """
        return merge_fixes.take_fix(ctx, db, run, step, attempt, output, found)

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
        """The Retry is your word, after you dealt with what stopped the step: the branch as it
        stands now is the one accepted.
        """
        step.end_commit = ctx.branch_head(db, run)
        return CarryOutAtLook()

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
        """A merge that is recorded is not made again: the step succeeds at once and the Run goes
        on. Otherwise the generic Retry.
        """
        if not recorded:
            super().retry(
                ctx,
                db,
                run,
                task,
                step,
                steps,
                last,
                limits,
                verify_again=verify_again,
                recorded=recorded,
            )
            return
        ctx.reset_for_retry(db, run, task, step, last, verify_again=verify_again, recorded=True)
        ctx.settle(db, run, step, Done(merged_record(task)))

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        """Only a round's commit that was not pushed (ADR-0048)."""
        return merge_fixes.has_kept(step)

    def accept(
        self, ctx: AgentSteps, db: Session, run: Run, task: Task, step: Step, last: Attempt | None
    ) -> Progress:
        """The round counts and its commit is pushed, its checks awaited, at the next look."""
        reopen_for_accept(step, last)
        return CarryOutAtLook()


MERGE = MergeKind()
