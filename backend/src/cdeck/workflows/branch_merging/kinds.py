"""The Combine and Blockers Step kinds (ADR-0056, ADR-0055): what a Run does at each point of the
life of a merging step, which `Runs` asks of the registry instead of comparing `Step.type`. The
merging itself is the Policy's (`policy`, `steps`); this is what ties it to the hooks.

Like the front, it imports only `record` and the light `step_kinds` modules at the top: the parts
build on `run_context`, which imports this package, so each hook imports what it needs where it
is called.
"""

from typing import TYPE_CHECKING, Any

from cdeck.workflows.branch_merging.record import (
    BLOCKERS_TYPE,
    COMBINE_TYPE,
    combining_of,
)
from cdeck.workflows.step_kinds import CarryOutAtLook, LookedAtKind, Progress, Running

if TYPE_CHECKING:
    from sqlmodel import Session

    from cdeck.board.models import Task
    from cdeck.workflows.models import Attempt, Run, Step
    from cdeck.workflows.run_context import AgentSteps


class MergingKind(LookedAtKind):
    """What the two merging steps have in common: carried out at the look, which starts the Attempt
    where a Conflict needs one, waiting for a place under the cap, and an Attempt that gave what
    it resolved. Unlike the other kinds carried out at the look, one is Accepted where the branch
    can be made again from what the Attempt resolved (ADR-0038).
    """

    works_with_agent = True

    def look(self, ctx: "AgentSteps", db: "Session", run: "Run", step: "Step") -> bool:
        # Here: the parts build on `run_context`, which imports this package.
        from cdeck.workflows.branch_merging import policy

        return policy.carry_out(ctx, db, run, step)

    def waits_to_start(self, step: "Step") -> bool:
        """A Conflict whose Attempt waits for a place under the cap."""
        return (at := combining_of(step)) is not None and at.waits

    def attempt_ended(
        self,
        ctx: "AgentSteps",
        db: "Session",
        run: "Run",
        step: "Step",
        attempt: "Attempt",
        output: Any,
        found: Any,
    ) -> Progress:
        """Take what the Agent gave, which is no result of the step, or fail the step; a Combine
        step's Agent may ask instead (the Run is left Asking). The next merge follows when the Run
        is next looked at. `found` is what the checks after the step found, if they were made.

        `conflicts` writes all of it through the context, failing the step or leaving the Run
        Asking, so what it answers with is that the step goes on as it is.
        """
        from cdeck.workflows.branch_merging import conflicts, resolving

        if step.type == COMBINE_TYPE and output["outcome"] == resolving.ASKING:
            conflicts.take_questions(ctx, db, run, step, attempt, output["questions"], found)
        else:
            conflicts.take_resolution(
                ctx,
                run,
                step,
                attempt,
                output,
                found,
                "blockers_conflict" if step.type == BLOCKERS_TYPE else "combine_conflict",
            )
        return Running()

    def can_accept(self, step: "Step", last: "Attempt | None") -> bool:
        """Only where the Attempt kept what it resolved, to make the merges again (ADR-0038)."""
        from cdeck.workflows.branch_merging import resolutions

        return resolutions.has_kept(last)

    def check_accept(
        self, ctx: "AgentSteps", db: "Session", task: "Task", step: "Step", last: "Attempt | None"
    ) -> None:
        """Refuse an Accept if what the Attempt resolved can't be put back onto the branch."""
        from cdeck.workflows.branch_merging import resolutions

        resolutions.check_accept(ctx, db, task, last)

    def accept(
        self,
        ctx: "AgentSteps",
        db: "Session",
        run: "Run",
        task: "Task",
        step: "Step",
        last: "Attempt | None",
    ) -> Progress:
        """What the Agent resolved is put back onto the branch, when the Run is next looked at."""
        from cdeck.workflows.branch_merging import resolutions

        resolutions.begin_accept(step, task, last)
        return CarryOutAtLook()


class CombineKind(MergingKind):
    type = COMBINE_TYPE
    group = "Child Tasks"

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """The Agent of a Combine step that has one changes files (ADR-0038), asked only of a step
        with an Attempt: without `resolve` it takes no place.
        """
        return "resolve" in definition

    def resume(
        self,
        ctx: "AgentSteps",
        db: "Session",
        run: "Run",
        task: "Task",
        step: "Step",
        steps: "list[Step]",
        limits: dict[str, Any],
    ) -> Progress:
        """Carried out anew when the Run is next looked at, and the limits are those of each
        Attempt it then starts, if an Agent resolves its Conflicts.
        """
        from cdeck.workflows.branch_merging import policy

        if policy.COMBINE.resolves(run, step):
            return CarryOutAtLook(limits)
        return CarryOutAtLook()


class BlockersKind(MergingKind):
    type = BLOCKERS_TYPE
    group = "Child Tasks"  # not in the schema: cdeck adds it, so no editor shows it

    def changes_files(self, definition: dict[str, Any]) -> bool:
        """The Agent of a Child Run that resolves its blockers' Conflicts."""
        return True

    def retry(
        self,
        ctx: "AgentSteps",
        db: "Session",
        run: "Run",
        task: "Task",
        step: "Step",
        steps: "list[Step]",
        last: "Attempt | None",
        limits: dict[str, Any],
        *,
        verify_again: bool,
        recorded: bool,
    ) -> None:
        """The step stays as it ended, with its Attempts. The merges are made anew in a step of
        its own, which there is only if one conflicts (ADR-0049).
        """
        from cdeck.workflows.branch_merging import blockers

        run.state, run.finished_at, run.cancelled_by = "running", None, None
        ctx.flush_run(db)
        blockers.begin_again(db, run, steps, limits)


COMBINE_KIND = CombineKind()
BLOCKERS_KIND = BlockersKind()

__all__ = ["BLOCKERS_KIND", "COMBINE_KIND", "BlockersKind", "CombineKind"]
