"""The step cdeck adds to a Child Run whose blockers' branches clash (ADR-0049): `cdeck:blockers`,
labelled "Merging blockers", where an Agent resolves, without asking and with no Gate, the Conflicts
met merging them into the Worktree. It exists only for a Run that holds a `resolve` of its Delegate
step (`stacking.blocker_resolve`), and only once there was a Conflict.

It is recorded in the Run only, as the Gate of a Combine step is, and put just before the first
step that changes files. The merges, the Attempts that resolve them and the put-back of the branch
are the Combine step's own (`steps`, `conflicts`): this module says what is
merged, what the Agent is told, and what becomes of the Run after; `policy` gathers it as the
Blockers `Policy`.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task
from cdeck.workflows import checks, run_blockers, stacking, task_text
from cdeck.workflows.branch_merging import resolving, steps
from cdeck.workflows.branch_merging.record import (
    BLOCKERS_TYPE,
    ROUNDS_STEP_TYPES,
    combining_of,
    resolution_of,
    set_combining,
)
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import task_named

KEY = "cdeck:blockers"
LABEL = "Merging blockers"
TYPE = BLOCKERS_TYPE


def agent_definition(run: Run) -> dict[str, Any]:
    """The Agent step the Attempts of the step stand for: the `resolve` the Run holds, with the
    Grants it names from the Parent's file, which the Child Run's own file may not have.
    """
    held = stacking.blocker_resolve(run)
    assert held is not None
    return {
        **resolving.agent_definition({"id": KEY, "resolve": held["resolve"]}, asking=False),
        "grants_document": {"grants": held["grants"]},
    }


def next_key(steps: list[Step]) -> str:
    """The key of the step to add: `cdeck:blockers` for the first of the Run, and a number after
    it for each later one, which a Retry that meets a Conflict again adds so that every try keeps
    its own history.
    """
    count = sum(1 for step in steps if step.type == TYPE)
    return KEY if count == 0 else f"{KEY}:{count + 1}"


def is_retried(step: Step, steps: list[Step]) -> bool:
    """Whether the step is one of an earlier try, which stays as it ended: it is one of these and
    a step follows it. The step a Run has ended at is the last.
    """
    return step.type == TYPE and any(other.position > step.position for other in steps)


def take_over(
    ctx: AgentSteps, db: Session, run: Run, task: Task, step: Step, error: stacking.StackingFailed
) -> bool:
    """Where merging the blockers met a Conflict before the Run's first step that changes files:
    if an Agent may resolve it, put the step that does in the place of that step, which has not
    begun, and return True. Otherwise fail that step, with the files named if no Agent may write
    them, and return False. The Worktree is as it was.
    """
    assert run.id is not None and step.id is not None
    protected = [path for path in error.paths if checks.is_protected(path)]
    if (
        stacking.blocker_resolve(run) is None
        or error.reason != "blockers_conflict"
        or ctx.attempts_of(db, step.id)
    ):
        ctx.fail(run, step, error.reason, error.message)
        return False
    if protected:
        merge = resolving.Merge(task.worktree_branch or "", error.merged or "", False, False)
        ctx.fail(run, step, "blockers_conflict", resolving.protected_message(merge, protected))
        return False
    position = step.position
    db.delete(step)
    db.flush()
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    db.add(_new_step(run, next_key(steps), position))
    run.state = "running"
    return True


def _new_step(run: Run, key: str, position: int) -> Step:
    assert run.id is not None
    return Step(
        run_id=run.id,
        key=key,
        position=position,
        type=TYPE,
        definition={"id": key, "type": TYPE, "label": LABEL},
    )


def begin_again(db: Session, run: Run, steps: list[Step], limits: dict[str, Any]) -> None:
    """A Retry of the Child Run that ended at one of these steps, which stays as it ended, with its
    Attempts: the blockers are merged anew, in a step of its own, with `limits` for each Attempt.
    It is carried out at the next look, and if no merge conflicts any more, as after a merge you
    made by hand, it starts no Agent and is gone, the Run going on to the step that follows.
    """
    step = _new_step(run, next_key(steps), len(steps))
    step.waiting_limits = limits
    db.add(step)


def _blockers(db: Session, run: Run) -> list[tuple[int, Run, str | None]]:
    """The Child Runs the Run builds on that Completed with a commit, in order, with the branch of
    each one's Task. Raises StackingFailed for one that has none.
    """
    found = []
    for index, blocker_id in enumerate(run_blockers.blockers_of(db, run)):
        blocker = db.get(Run, blocker_id)
        if blocker is None or blocker.end_commit is None:
            raise stacking.StackingFailed(
                "base_unavailable", f"The Child Run {blocker_id} it builds on has no commit."
            )
        task = db.get(Task, blocker.task_id)
        found.append((index, blocker, task.worktree_branch if task else None))
    return found


def plan(ctx: AgentSteps, db: Session, run: Run, step: Step, project: Project) -> steps.Plan:
    """What the step merges, as a Combine step's `merges`, `combined` and `left_out`: every blocker
    that is not the Worktree's start, in order. The first holds its own commit already, which the
    merge skips; all are checked to be held.
    """
    directory = project.working_dir
    merges, combined = [], []
    for index, blocker, branch in _blockers(db, run):
        commit = blocker.end_commit
        assert commit is not None
        tip = stacking.BlockerTip(branch, commit, task_named(db, blocker))
        stacking.check_held(ctx.git, directory, tip)
        entry = steps.combined_entry(index, blocker, commit)
        combined.append(entry)
        merges.append({"commit": commit, "child_branch": branch or commit, "entry": entry})
    return merges, combined, []


def merge_of(merge: dict[str, Any], branch: str) -> resolving.Merge:
    """A blocker's branch merged onto the Child Run's: no Gate follows, and the Agent can't ask."""
    return resolving.Merge(branch, merge["child_branch"], gate=False, asking=False)


def tasks(db: Session, run: Run) -> tuple[str, str]:
    """The heading and text of the Tasks the Agent is told of: the Parent Task's text, then the
    Child Task's under its own heading, as their Runs hold them. Where the Parent Run is gone, only
    the Child Task's.
    """
    parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
    child = task_text.held(db, run)
    if parent is None:
        return "The Child Task", child
    return "The Parent Task", f"{task_text.held(db, parent)}\n\n# The Child Task\n\n{child}"


def no_refusal(db: Session, step: Step) -> None:
    """No Gate follows, so no Resolution of the step was ever turned down."""
    return None


def any_blocker(blocker: Run, run: Run) -> bool:
    """Every blocker the step merged is told of: none is a child of the Run."""
    return True


def finish(ctx: AgentSteps, db: Session, run: Run, step: Step, task: Task) -> None:
    """The last merge is made: the Run's work begins after it, so that neither the merges nor what
    the Agent resolved count as the Run's. No Gate: the steps after this one, and the checks of the
    Merge step, are what verify it.
    """
    at = combining_of(step)
    assert at is not None
    step.clear_waiting()
    run.base = at.left_at
    if not ctx.attempts_of(db, step.id):  # nothing conflicted: no step to show
        db.delete(step)
        db.flush()
        run.state = "running"
        ctx.begin_next(db, run, task)
        return
    step.output = {
        "branch": at.branch,
        "tip": at.left_at,
        "resolved": [resolving.result_entry(resolution) for resolution in at.resolved],
    }
    set_combining(step, None)
    ctx.succeed(db, run, step)


def resolutions_of(db: Session, step: Step) -> dict[str, Any] | None:
    """What the Run page shows of the Conflicts the step's Agent resolved, in the shape the Gate of
    a Combine step shows them: None for any other Step, or one with no Resolution.
    """
    if step.type not in (TYPE, *ROUNDS_STEP_TYPES):
        return None
    attempts = db.exec(
        select(Attempt).where(Attempt.step_id == step.id).order_by(col(Attempt.number))
    )
    found = [
        resolution for attempt in attempts if (resolution := resolution_of(attempt)) is not None
    ]
    shown = list(
        {  # an Accept may have a Resolution on two Attempts
            resolution["merge_commit"]: {
                "merge_commit": resolution["merge_commit"],
                **resolution["shown"],
            }
            for resolution in found
            if "shown" in resolution
        }.values()
    )
    if not shown:
        return None
    return {"resolutions": shown, "left_at": shown[-1]["merge_commit"], "tip": None, "moved": None}
