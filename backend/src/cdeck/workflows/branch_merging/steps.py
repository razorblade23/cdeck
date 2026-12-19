"""Combine steps (ADR-0029): carrying out the step that merges the branches of the Completed Child
Runs onto the Parent Task's branch.

Here are the entry point `carry_out`, which serves the Combine step and the step that merges a
Child Run's blockers alike, told apart by their `Policy`; the plain merge, choosing the children,
and, for a step with a `resolve` (ADR-0038), merging them one by one. How the branch is noted and
put back is `branch`; Resolutions are `resolutions`; the Gate is `gate`; an Agent's
Attempt at a Conflict is `conflicts`. This module may import any of them, and none imports
it, but `policy`, which builds on it. Free functions that take the `RunContext` (ADR-0054).
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken
from cdeck.board.worktrees import needs_new_worktree
from cdeck.git import BranchNotRestored, GitError, MergeConflict, OpenConflict
from cdeck.workflows import admission, checks, delegating, occupancy, task_text
from cdeck.workflows.branch_merging import branch as combine_branch
from cdeck.workflows.branch_merging import conflicts as combine_conflicts
from cdeck.workflows.branch_merging import resolutions as combine_resolutions
from cdeck.workflows.branch_merging import resolving
from cdeck.workflows.branch_merging.record import Combining, combining_of, set_combining
from cdeck.workflows.models import Run, Step, WaitingFor
from cdeck.workflows.run_context import AgentSteps, _Look
from cdeck.workflows.run_lookup import definition_of, task_named

if TYPE_CHECKING:
    from cdeck.workflows.branch_merging.policy import Policy


def is_resolving_combine(step: Step) -> bool:
    """Whether the step is a Combine step, which marks the places that only one whose Conflicts an
    Agent resolves can reach: it has an Attempt or a `combining` record there.
    """
    return step.type == "combine"


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step, policy: "Policy") -> bool:
    """Carry the step on from wherever it has got to, as its `policy` says: merge the branches of
    the Completed Child Runs onto the Parent Task's branch, in its Worktree, made now if it has
    none, or the Child Run's blockers onto its own, and carry the Run on, or fail the step. Whether
    anything changed.

    The step waits like an Agent step that changes files: for a cancelled step of the Task to
    stop, for the Task's Session to end and for the Project's turn to make the Worktree. A
    Combine step with no `resolve` runs no Agent and merges all at once (`_combine`); any other
    takes a place under the cap if it meets a Conflict (see `_carry_out_resolving`). The merge is
    made while the write lock is held, so that a Cancel waits for it and never meets half of it.
    """

    found = look_at(ctx, db, run, step)
    if found is None:
        return False
    project, waiting, failure = found
    output: dict[str, Any] | None = None
    if failure is None and waiting is None:
        if policy.resolves(run, step):
            return _carry_out_resolving(ctx, db, run, step, project, policy)
        try:  # as the database is now, which a request may have changed meanwhile
            output = _combine(
                ctx, db, run, definition_of(run, step.key), get_task(db, run.task_id), project
            )
        except combine_branch.BadCombine as error:
            failure = (error.reason, str(error))
    if waiting is not None:
        if (run.state, step.waiting_for) == ("queued", waiting):
            db.rollback()
            return False
        run.state, step.waiting_for, step.waiting_reset = "queued", waiting, None
    elif failure is not None:
        step.clear_waiting()
        ctx.fail(run, step, *failure)
    else:
        ctx.succeed(db, run, step, output)
    ctx.commit(db)
    return True


def look_at(
    ctx: AgentSteps, db: Session, run: Run, step: Step
) -> tuple[Project, WaitingFor | None, tuple[str, str | None] | None] | None:
    """What a Combine step, or the step that merges a Child Run's blockers, waits for before it is
    carried out, as the Worktree is made now if it has none: the Project, what it waits for and why
    it fails. The write lock is taken and the Run and Step read afresh. None, with nothing held, if
    the Run has ended or the Step been begun again meanwhile.
    """
    look = ctx.begin_look(step)  # a Retry since makes this look stale
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    waiting: WaitingFor | None = None
    failure: tuple[str, str | None] | None = None
    if not project.parallel_sessions:
        failure = ("parallel_sessions_off", None)
    elif occupancy.has_stopping_step(db, task.id):
        waiting = "stopping"
    elif ctx.session_holds(task):
        waiting = "session"
    elif needs_new_worktree(project, task):
        try:
            ctx.make_worktree(db, task, run)
        except TurnTaken:
            db.rollback()
            waiting = "worktree"
        except RuleViolation as error:
            failure = ("worktree_failed", error.message)
    if not ctx.relock(db, run, step, look):
        return None
    return project, waiting, failure


def _combine(
    ctx: AgentSteps, db: Session, run: Run, definition: dict[str, Any], task: Task, project: Project
) -> dict[str, Any]:
    """Merge, in list order, the tips of the Completed Child Runs of the Delegate step the
    Join names that no other Completed child's tip holds, onto the Task's branch, and what
    the step gives: `combined`, `left_out`, `branch`, `tip` and an empty `resolved`. Raises
    `BadCombine`, having changed nothing, naming why it can't.
    """
    children = _children_to_combine(ctx, db, run, definition, project.working_dir)
    assert task.worktree_path is not None and task.worktree_branch is not None
    _check_worktree_is_clean(ctx, task)
    try:
        ctx.git.merge_commits(task.worktree_path, [c.tip for c in children.to_merge])
        tip = ctx.git.refs(project.working_dir).get(f"refs/heads/{task.worktree_branch}")
    except MergeConflict as error:
        child_branch = next(
            (c.branch for c in children.found if c.tip == error.commit), error.commit
        )
        raise combine_branch.BadCombine(
            "combine_conflict",
            f"Merging {child_branch} onto {task.worktree_branch} conflicts in: "
            f"{', '.join(error.paths)}.",
        ) from error
    except BranchNotRestored as error:
        raise combine_branch.BadCombine("branch_not_restored", str(error)) from error
    except GitError as error:
        raise combine_branch.BadCombine("worktree_failed", str(error)) from error
    return {
        "combined": children.combined(),
        "left_out": children.left_out,
        "branch": task.worktree_branch,
        "tip": tip,
        "resolved": [],
    }


def _check_worktree_is_clean(ctx: AgentSteps, task: Task) -> None:
    """Raises `BadCombine` if the Task's Worktree holds unfinished work."""
    assert task.worktree_path is not None
    unfinished = ctx.git.unfinished_work(task.worktree_path)
    if unfinished is not None:
        raise combine_branch.BadCombine(
            "worktree_dirty", f"The Worktree of {task.worktree_branch}: {unfinished}"
        )


def _children_to_combine(
    ctx: AgentSteps, db: Session, run: Run, definition: dict[str, Any], directory: str
) -> "_Combining":
    """The Child Runs of the Delegate step the Join names, as a Combine step takes them. Raises
    `BadCombine` where a child's branch no longer holds the commit its Run Completed with.
    """

    join = definition_of(run, definition["join"])
    listed = delegating.listed_children(ctx, db, run, join["delegate"])
    children = [
        (index, child)
        for index, child in listed
        if child is not None and child.state == "completed"
    ]
    # Cancelled children, and those whose Run is gone, are left out.
    left_out = [
        combined_entry(index, child)
        for index, child in listed
        if child is None or child.state == "cancelled"
    ]
    found: list[_ChildTip] = []
    for index, child in children:
        branch = (get_task(db, child.task_id).worktree_branch) if child.task_id else None
        tip = child.end_commit
        try:
            held = bool(branch and tip and ctx.git.branch_contains(directory, branch, tip))
        except GitError as error:
            raise combine_branch.BadCombine(
                "base_unavailable", f"The branch {branch} could not be read: {error}"
            ) from error
        if not held or branch is None or tip is None:
            raise combine_branch.BadCombine(
                "base_unavailable",
                f"The branch {branch or '(none)'} of {task_named(child)} no longer holds the "
                "commit its Run Completed with.",
            )
        found.append(_ChildTip(index, child, branch, tip))
    try:
        leaves = [
            mine
            for mine in found
            if not any(
                ctx.git.commit_contains(directory, other.tip, mine.tip)
                and (other.tip != mine.tip or other.index < mine.index)
                for other in found
                if other.index != mine.index
            )
        ]
    except GitError as error:
        raise combine_branch.BadCombine("worktree_failed", str(error)) from error
    return _Combining(found, leaves, left_out)


class _Combining(NamedTuple):
    """What a Combine step takes of the Child Runs it waited for: those it combines, in list order,
    those of them it has to merge, and what it lists of those it leaves out.
    """

    found: "list[_ChildTip]"
    to_merge: "list[_ChildTip]"
    left_out: list[dict[str, Any]]

    def combined(self) -> list[dict[str, Any]]:
        return [combined_entry(c.index, c.run, c.tip) for c in self.found]


class _ChildTip(NamedTuple):
    """A Completed Child Run a Combine step merges: its place in the list, the Run, its Task's
    branch and the commit the Run Completed with.
    """

    index: int
    run: Run
    branch: str
    tip: str


def combined_entry(index: int, child: Run | None, commit: str | None = None) -> dict[str, Any]:
    """How a Combine step lists a Child Run it combined or left out; one whose Run is gone has
    only its place. A combined one holds the `commit` its Run ended with.
    """
    if child is None:
        return {
            "index": index,
            "task_id": None,
            "run_id": None,
            "issue_number": None,
            "title": None,
        }
    return {
        "index": index,
        "task_id": child.task_id,
        "run_id": child.id,
        "issue_number": child.issue_number,
        "title": child.issue_title or child.task_title,
        **({} if commit is None else {"commit": commit}),
    }


def merge_of(merge: dict[str, Any], branch: str) -> resolving.Merge:
    """What the Combine step merges when it merges one Child Run's branch onto its own: an Agent
    may ask, and a Gate follows what it resolved.
    """
    return resolving.Merge(branch, merge["child_branch"], gate=True, asking=True)


Plan = tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]


# --- a Combine step whose Conflicts an Agent may resolve (ADR-0038) ---------------------------


def _carry_out_resolving(
    ctx: AgentSteps, db: Session, run: Run, step: Step, project: Project, policy: "Policy"
) -> bool:
    """Carry the Combine step on from wherever it has got to: merge the children one by one, and
    where one conflicts, start an Attempt that resolves it once it is the step's turn. Once all
    are merged the Run goes on, or waits At a Gate where an Agent resolved something. Whether
    anything changed.

    Called with the write lock held, which is let go for a moment after each merge, as where it
    left the branch is saved then. A Cancel in between puts the branch back.
    """

    task = get_task(db, run.task_id)
    agent = policy.agent(run, step)
    look = ctx.begin_look(step)  # as the write lock is held: a Retry since makes it stale
    try:
        if (existing := combining_of(step)) is not None and existing.waits:
            # Asked before git is, which has nothing to do while the step waits.
            waiting = admission.waits_for(ctx, db, run, task, agent)
            if waiting is not None:
                return combine_branch.queue(db, run, step, waiting)
        if not _begin(ctx, db, run, step, look, task, project, policy):
            return True
        if not _merge_children(ctx, db, run, step, look, task, agent, project, policy):
            return True
        policy.finish(ctx, db, run, step, task)
    except combine_branch.BadCombine as error:
        step.clear_waiting()
        ctx.fail(run, step, error.reason, str(error))
    except policy.failures as error:
        step.clear_waiting()
        ctx.fail(run, step, error.reason, error.message)
    ctx.commit(db)
    return True


def _begin(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    look: _Look,
    task: Task,
    project: Project,
    policy: "Policy",
) -> bool:
    """Note where the branch is before anything is merged, or, for a step that goes on, see to
    it that the branch is as cdeck left it: whoever changed it while the step waited is not to
    lose that. A step that had merged nothing yet begins anew then. Whether the step still runs.
    The `policy` says what is to be merged, as `merges`, `combined` and `left_out` of the step.
    """
    assert task.worktree_path is not None and task.worktree_branch is not None
    began_at = None  # of a step that begins anew after its Agent asked: where the branch began
    if (at := combining_of(step)) is not None:
        # The Worktree may have been made anew since.
        at = replace(at, worktree=task.worktree_path)
        set_combining(step, at)
        if at.rebuild is not None:  # an Accept, which puts back what the Agent resolved
            return combine_resolutions.rebuild(ctx, db, run, step, look)
        if at.doing is not None:
            at = combine_branch.settle_doing(ctx.git, step, at)
        # Where cdeck stopped as it put the branch back, which may be done: what put it back,
        # a failure, is found again from what the step left, so the step begins anew.
        target = at.put_back_target
        if at.left_at == target or not combine_branch.is_back(ctx.git, at):
            if (changed := combine_branch.changed_by_others(ctx.git, at)) is None:
                return True
            # An Agent that asked left the branch as just before its merge, whatever the user did
            # to it since is theirs, and the step goes on from there.
            asked = at.asked and combine_branch.not_checked_out(ctx.git, at) is None
            added = not asked and at.left_at != target and combine_branch.only_added_to(ctx.git, at)
            if at.left_at != target and not asked and not added:
                _check_worktree_is_clean(ctx, task)
                raise combine_branch.BadCombine("branch_moved", changed)
            # A commit of the user's on top of the merges: the step goes on above it, and nothing
            # is put back past it for the rest of the step (`floor`, set below).
            if asked or added or at.floor:
                began_at = at.start
        if began_at is None:
            set_combining(step, None)
    merges, combined, left_out = policy.plan(ctx, db, run, step, project)
    _check_worktree_is_clean(ctx, task)
    tip = combine_branch.tip_of(ctx.git, task.worktree_path, task.worktree_branch)
    if tip is None:
        raise combine_branch.BadCombine(
            "worktree_failed", f"There is no branch {task.worktree_branch}."
        )
    if began_at is not None and at is not None and tip == at.left_at:
        return True  # what was found is gone again, and the branch never moved
    floor = combine_branch.floor_at(ctx.git, step, tip) if began_at is not None else None
    start = began_at or tip
    kept, seen = combine_resolutions.resolutions_held(ctx, db, run, step, task.worktree_path, tip)
    return combine_branch.save(
        ctx,
        db,
        run,
        step,
        look,
        branch=task.worktree_branch,
        worktree=task.worktree_path,
        start=start,
        floor=floor,
        asked=False,
        unmerging=False,
        left_at=tip,
        merges=merges,
        combined=combined,
        left_out=left_out,
        waits=False,
        open=False,
        doing=None,
        resolved=kept,
        seen=seen,
    )


def _merge_children(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    look: _Look,
    task: Task,
    agent: dict[str, Any],
    project: Project,
    policy: "Policy",
) -> bool:
    """Merge the children that the branch does not hold yet. Whether all are merged: if not, the
    step waits, or an Attempt is at work on a Conflict, or the Run has ended meanwhile, and all of
    that is saved.
    """
    at = combining_of(step)
    assert at is not None
    worktree, branch = at.worktree, at.branch
    for merge in at.merges:
        conflict: OpenConflict | None = None
        # Known before git is asked, so that cdeck, if it stops meanwhile, can tell its own merge
        # from a commit of the user's. This also sees to a Cancel that came in between.
        if not combine_branch.save(ctx, db, run, step, look, doing=merge["commit"]):
            return False
        try:
            try:
                ctx.git.merge_commits(worktree, [merge["commit"]])  # skips one it holds
            except MergeConflict as clash:  # which changed nothing
                if protected := [path for path in clash.paths if checks.is_protected(path)]:
                    raise combine_branch.BadCombine(
                        policy.conflict_reason,
                        resolving.protected_message(policy.merge_of(merge, branch), protected),
                    ) from clash
                waiting = admission.waits_for(ctx, db, run, task, agent)
                if waiting is not None:
                    set_combining(step, replace(_held(step), waits=True))
                    combine_branch.queue(db, run, step, waiting)
                    return False
                conflict = ctx.git.leave_conflict_open(worktree, merge["commit"])
        except BranchNotRestored as error:
            raise combine_branch.BadCombine("branch_not_restored", str(error)) from error
        except GitError as error:
            raise combine_branch.BadCombine("worktree_failed", str(error)) from error
        if conflict is not None:
            combine_conflicts.start_resolving(
                ctx, db, run, step, task, agent, project, merge, conflict, policy
            )
            ctx.commit(db)
            return False
        try:
            tip = combine_branch.tip_of(ctx.git, worktree, branch)
        except combine_branch.BadCombine:
            # It may hold the merge by now, so nothing may take it to be where it was.
            set_combining(step, replace(_held(step), left_at=None))
            raise
        left_at = _held(step).left_at
        if tip != left_at:
            combine_branch.note_move(step, branch, left_at, tip)
            set_combining(step, replace(_held(step), asked=False))
        if not combine_branch.save(ctx, db, run, step, look, left_at=tip, doing=None):
            return False
    return True


def _held(step: Step) -> Combining:
    """The record of a Combine step that has begun."""
    at = combining_of(step)
    assert at is not None
    return at


def plan_children(ctx: AgentSteps, db: Session, run: Run, step: Step, project: Project) -> Plan:
    """What a Combine step merges, as `merges`, `combined` and `left_out` of the step: the
    Completed Child Runs of the Join's Delegate step.
    """
    children = _children_to_combine(ctx, db, run, definition_of(run, step.key), project.working_dir)
    merges = [
        {
            "commit": child.tip,
            "child_branch": child.branch,
            "entry": combined_entry(child.index, child.run),
        }
        for child in children.to_merge
    ]
    return merges, children.combined(), children.left_out


def parent_task(db: Session, run: Run) -> tuple[str, str]:
    """The Task a Combine step's Agent is told of: the Parent Task, as its Run holds it."""
    return "The Parent Task", task_text.held(run)


def is_child_of(child: Run, run: Run) -> bool:
    return child.parent_run_id == run.id
