"""The Merge Step kind (ADR-0042, ADR-0048, ADR-0056): what the Run does at a Merge step, which
merges the Task's branch through its Pull request and holds back rather than guesses. The logic is
in `deciding` (what a look comes to) and `fixing` (a round of fixing failed checks); this
is the kind that `Runs` finds in the registry, and the look that ties them to a transaction.
"""

from dataclasses import replace
from typing import Any

from sqlmodel import Session

from cdeck.board.models import Project, Task, as_utc
from cdeck.workflows import branch_merging, merge_permission, merge_verdict, round_hooks
from cdeck.workflows.merge_step import deciding, fixing
from cdeck.workflows.merge_step.finishing import finish_owed
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, Look
from cdeck.workflows.run_lookup import last_attempt, step_definition
from cdeck.workflows.step_facts import merged_record
from cdeck.workflows.step_kinds import (
    CarryOutAtLook,
    Done,
    Failed,
    Progress,
    Skipped,
    reopen_for_accept,
)


def stands(
    ctx: AgentSteps, run_id: int, look: Look | None = None
) -> deciding.Skipped | deciding.Stopped | None:
    """Read afresh, just before a Merge step writes to GitHub: whether it may still go on, or
    what it comes to now. The Project is read in a session of its own, with no lock held.
    """
    with Session(ctx.engine) as fresh:
        run = fresh.get(Run, run_id)
        if run is None or run.state not in ("queued", "running"):
            return deciding.Stopped()
        if look is not None and look.is_stale(fresh.get(Step, look.step_id)):
            return deciding.Stopped()
        task = fresh.get(Task, run.task_id)
        project = fresh.get(Project, task.project_id) if task else None
        if project is None:
            return deciding.Stopped()
        if (held := merge_permission.refusal(fresh, project, task)) is not None:
            return deciding.held_back(held)
    return None


def _looked_lately(ctx: AgentSteps, step: Step) -> bool:
    looked = step.checks_looked_at
    return looked is not None and ctx.now() - as_utc(looked) < deciding.LOOK_EVERY


def _kept_wait(step: Step) -> deciding.Wait | None:
    """What a Merge step that waits for checks kept, None for one that does not wait yet."""
    stored = deciding.stored_output(step.output)
    if step.checks_wait_started_at is None or stored is None:
        return None
    return deciding.Wait(
        stored.url,
        stored.head,
        stored.method,
        step.checks_wait_started_at,
        step.checks_seen,
        stored.fixes,
        stored.resolved,
    )


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Merge the Task's branch through its Pull request, if the Project and the Tracks let it
    merge without you and nothing doubtful was found, and carry the Run on; or Skip the step, or
    fail it, leaving the branch as it is. Whether anything changed.

    GitHub and git's network are asked with no transaction open and the write lock free. The
    Run is read again just before anything is written to GitHub, and so are the Project's
    switch and rules: a Cancel, a switch turned off or a Track that no longer allows it since
    then is obeyed. A Cancel that comes between
    that and GitHub's merge can't be: the merge is then recorded on the Step, the Run stays
    Cancelled, and the Task is finished all the same, as its code is on the default branch.
    The step only records the merge: the Task is finished once the Run has ended
    (`finish_owed`), as moving a Task to Done would Cancel the Run.
    """
    assert run.id is not None
    run_id = run.id
    look = ctx.begin_look(step)
    # A round of resolving is under way, unless something Skips the step meanwhile (ADR-0068).
    if branch_merging.round_under_way(step) and stands(ctx, run_id) is None:
        return branch_merging.carry_round(ctx, db, run, step, look)
    if fixing.awaits_attempt(step):  # a round of fixing failed checks is under way
        return fixing.carry_on(ctx, db, run, step)
    waiting = step.checks_wait_started_at is not None
    if waiting and _looked_lately(ctx, step) and stands(ctx, run_id) is None:
        return False  # GitHub is asked about the checks no oftener than that
    definition = step_definition(run, step)
    facts = deciding.facts_of(
        db, run, step, fixing.rounds_of(definition), round_hooks.rounds_of(definition)
    )
    facts = replace(facts, claims=merge_verdict.claims_of(db, run, definition, step.id))
    kept = _kept_wait(step)
    db.commit()  # no transaction stays open while GitHub or git is asked
    outcome: deciding.Outcome
    if (skipped := deciding.skip_of(facts)) is not None:
        outcome = skipped
    elif ctx.github is None:
        outcome = deciding.Failed("merge_github_unavailable", "cdeck has no GitHub to ask.")
    else:
        outcome = deciding.carry_out(
            db,
            ctx.git,
            ctx.github,
            facts,
            run_id,
            lambda: stands(ctx, run_id, look),
            ctx.now,
            kept,
            lambda: _before_push(ctx, db, run, step, look),
        )
    verdict = _verdict_of(ctx, facts, outcome)  # git is asked before the lock is taken
    if isinstance(outcome, deciding.Merged):
        # The merge is recorded on the Step even if the Run has ended since: the code is on the
        # default branch all the same, so this is the one outcome `relock` must not roll back.
        ctx.lock(db)
        db.refresh(run)
        db.refresh(step)
        step.output = outcome.output
        step.finish_owed = True  # in the commit that records the merge
        if verdict is not None:
            merge_verdict.store(db, run, verdict)
        if not look.has_ended(run, step):
            ctx.settle(db, run, step, Done())
    else:
        if not ctx.relock(db, run, step, look) or isinstance(outcome, deciding.Stopped):
            db.rollback()
            return False
        if isinstance(outcome, deciding.Waiting):
            changed = step.checks_wait_started_at is None or step.checks_seen != outcome.wait.seen
            step.output = outcome.output
            step.checks_wait_started_at = outcome.wait.started_at
            step.checks_seen = outcome.wait.seen
            step.checks_looked_at = ctx.now()
            ctx.commit(db)
            return changed
        if isinstance(outcome, deciding.Fix):
            # No longer waiting for checks: the round's Attempt follows, at the next look.
            step.output = outcome.output
            step.checks_wait_started_at = step.checks_looked_at = None
            step.checks_seen = False
            ctx.commit(db)
            return True
        if isinstance(outcome, deciding.Resolve):
            # No longer waiting for checks: the round's Attempt follows, at the next look.
            held = step.output or {}
            step.output = {
                "fixes": held.get("fixes") or [],
                "resolved": held.get("resolved") or [],
            }
            step.checks_wait_started_at = step.checks_looked_at = None
            step.checks_seen = False
            branch_merging.begin_round(step, outcome.branch, outcome.worktree, outcome.head)
            ctx.commit(db)
            return True
        if verdict is not None:  # a Skipped or a Failed step
            merge_verdict.store(db, run, verdict)
        if isinstance(outcome, deciding.Skipped):
            if outcome.output is not None:
                step.output = outcome.output
            branch_merging.leave_rounds(ctx, step)
            ctx.settle(db, run, step, Skipped(outcome.text))
        else:
            ctx.settle(db, run, step, Failed(outcome.code, outcome.message))
    ctx.commit(db)
    finish_owed(ctx)
    return True


def _verdict_of(
    ctx: AgentSteps, facts: deciding.Facts, outcome: deciding.Outcome
) -> merge_verdict.MergeVerdict | None:
    """Whether the Run is ready to merge, where the step comes to an end; None where it waits or
    goes on, and for a Child Run, which is not judged.
    """
    ended = (deciding.Merged, deciding.Skipped, deciding.Failed)
    if facts.is_child_run or not isinstance(outcome, ended):
        return None
    claims = facts.claims
    merged = isinstance(outcome, deciding.Merged)
    looked = merge_verdict.look(
        ctx.git, facts.worktree, facts.branch, claims.review_commit, checks=not merged
    )
    if isinstance(outcome, deciding.Merged):
        looked = replace(looked, head=outcome.merged.head)
        return merge_verdict.judge(
            claims,
            looked,
            accepted_head=outcome.merged.head,  # what stood in the way has failed the step
            own=facts.own_commits,
            checks_passed=True,
        )
    blocked = None
    if isinstance(outcome, deciding.Skipped) and outcome.reason in ("left_out", "untested"):
        blocked = (outcome.reason, deciding.SKIP_TEXT[outcome.reason])
    elif isinstance(outcome, deciding.Failed):
        blocked = (outcome.code, outcome.message or "")
    return merge_verdict.judge(
        claims, looked, accepted_head=facts.accepted_head, own=facts.own_commits, blocked=blocked
    )


def _before_push(
    ctx: AgentSteps, db: Session, run: Run, step: Step, look: Look
) -> deciding.Skipped | deciding.Stopped | None:
    """Asked just before the branch is pushed: may the step still go on, and if it may, drop the
    record of its rounds of resolving in a commit of its own, so that nothing that happens from
    here on puts back what GitHub may have (ADR-0068).
    """
    if not branch_merging.holds_branch(step):
        return stands(ctx, run.id, look)
    ctx.lock(db)
    db.refresh(run)
    db.refresh(step)
    if (stop := stands(ctx, run.id, look)) is not None:
        db.rollback()
        return stop
    branch_merging.leave_rounds(ctx, step)
    ctx.commit(db)
    return None


class MergeKind(round_hooks.RoundsKind):
    type = "merge"
    group = "Ship"
    merges_task = True

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """Only a Merge step with `fix_checks` (ADR-0048) or `resolve` (ADR-0068) has an Agent
        that changes files.
        """
        return "fix_checks" in definition or "resolve" in definition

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
        """A round of fixing failed checks, or of resolving, whose Attempt waits for a place."""
        return fixing.starts_attempt(step) or branch_merging.round_waits_to_start(step)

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
        look (ADR-0048, ADR-0068).
        """
        if branch_merging.holds_branch(step):
            return round_hooks.attempt_ended(ctx, db, run, step, attempt, output, found)
        return fixing.take_fix(ctx, db, run, step, attempt, output, found)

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
        if "resolve" not in step_definition(run, step):
            return CarryOutAtLook()
        # Those of each resolving Attempt the step starts from now on; what the last Attempt
        # had, where it fixed checks, is not for them.
        last = last_attempt(db, step.id)
        if last is not None and branch_merging.is_fix_attempt(last):
            return CarryOutAtLook({})
        return CarryOutAtLook(limits)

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
            step.made_before = deciding.made_by(step)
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
        """Only a round's commit that was not pushed (ADR-0048), or a Resolution that was kept."""
        return fixing.has_kept(step) or branch_merging.has_kept_resolution(last)

    def accept(
        self, ctx: AgentSteps, db: Session, run: Run, task: Task, step: Step, last: Attempt | None
    ) -> Progress:
        """The round counts and its commit is pushed, its checks awaited, at the next look. A
        Resolution is put back onto the branch then, and verified again (ADR-0068).
        """
        if branch_merging.has_kept_resolution(last):
            branch_merging.accept_resolution(step, task, last)
            return CarryOutAtLook()
        reopen_for_accept(step, last)
        return CarryOutAtLook()


MERGE = MergeKind()
