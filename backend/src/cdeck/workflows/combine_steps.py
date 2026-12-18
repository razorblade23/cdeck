"""Combine steps (ADR-0029): merging the branches of the Completed Child Runs onto the Parent
Task's branch.

Free functions that take the `Runs` instance, as in `run_children`.
"""

import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task, as_utc, utcnow
from cdeck.board.projects import get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken
from cdeck.board.worktrees import needs_new_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import (
    BranchNotRestored,
    Git,
    GitError,
    MergeConflict,
    OpenConflict,
    deleted_by_hand,
)
from cdeck.workflows import admission, checks, delegating, occupancy, resolving, task_text
from cdeck.workflows.combining import entry_text
from cdeck.workflows.models import Attempt, Run, Step, WaitingFor

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs

logger = logging.getLogger(__name__)


def carry_out_combine_step(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Merge the branches of the Completed Child Runs onto the Parent Task's branch, in its
    Worktree, made now if it has none, and carry the Run on, or fail the step. Whether
    anything changed.

    The step waits like an Agent step that changes files: for a cancelled step of the Task to
    stop, for the Task's Session to end and for the Project's turn to make the Worktree. It
    runs no Agent, so it takes no place under the cap, unless it has a `resolve` and meets a
    Conflict (see `_carry_out_resolving`). The merge is made while the write lock is held, so
    that a Cancel waits for it and never meets half of it.
    """
    from cdeck.workflows.runs import _definition  # here: `runs` imports this module

    definition = _definition(run, step.key)
    found = look_at(runs, db, run, step)
    if found is None:
        return False
    project, waiting, failure = found
    output: dict[str, Any] | None = None
    if failure is None and waiting is None:
        if "resolve" in definition:
            return _carry_out_resolving(runs, db, run, step, project)
        try:  # as the database is now, which a request may have changed meanwhile
            output = _combine(runs, db, run, definition, get_task(db, run.task_id), project)
        except _BadCombine as error:
            failure = (error.reason, str(error))
    if waiting is not None:
        if (run.state, step.waiting_for) == ("queued", waiting):
            db.rollback()
            return False
        run.state, step.waiting_for, step.waiting_reset = "queued", waiting, None
    elif failure is not None:
        step.clear_waiting()
        runs._fail_step(run, step, *failure)
    else:
        step.clear_waiting()
        step.output = output
        step.state, step.finished_at = "succeeded", utcnow()
        run.state = "running"
        runs._begin_next(db, run, get_task(db, run.task_id))
    db.commit()
    runs._do_what_is_due()
    return True


def look_at(
    runs: "Runs", db: Session, run: Run, step: Step
) -> tuple[Project, WaitingFor | None, tuple[str, str | None] | None] | None:
    """What a Combine step, or the step that merges a Child Run's blockers, waits for before it is
    carried out, as the Worktree is made now if it has none: the Project, what it waits for and why
    it fails. The write lock is taken and the Run and Step read afresh. None, with nothing held, if
    the Run has ended or the Step been begun again meanwhile.
    """
    from cdeck.workflows.runs import _Look  # here: `runs` imports this module

    look = _Look(step.id, step.started_at)  # a Retry since makes this look stale
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    waiting: WaitingFor | None = None
    failure: tuple[str, str | None] | None = None
    if not project.parallel_sessions:
        failure = ("parallel_sessions_off", None)
    elif occupancy.has_stopping_step(db, task.id):
        waiting = "stopping"
    elif runs._session_holds(task):
        waiting = "session"
    elif needs_new_worktree(project, task):
        try:
            runs._make_worktree(db, task, run)
        except TurnTaken:
            db.rollback()
            waiting = "worktree"
        except RuleViolation as error:
            failure = ("worktree_failed", error.message)
    lock_out_other_changes(db)
    runs._forget_what_is_due()
    db.refresh(run)
    db.refresh(step)
    if run.state not in ("queued", "running") or step.state != "running" or look.is_stale(step):
        db.rollback()
        return None
    return project, waiting, failure


def _combine(
    runs: "Runs", db: Session, run: Run, definition: dict[str, Any], task: Task, project: Project
) -> dict[str, Any]:
    """Merge, in list order, the tips of the Completed Child Runs of the Delegate step the
    Join names that no other Completed child's tip holds, onto the Task's branch, and what
    the step gives: `combined`, `left_out`, `branch`, `tip` and an empty `resolved`. Raises
    `_BadCombine`, having changed nothing, naming why it can't.
    """
    children = _children_to_combine(runs, db, run, definition, project.working_dir)
    assert task.worktree_path is not None and task.worktree_branch is not None
    _check_worktree_is_clean(runs, task)
    try:
        runs._git.merge_commits(task.worktree_path, [c.tip for c in children.to_merge])
        tip = runs._git.refs(project.working_dir).get(f"refs/heads/{task.worktree_branch}")
    except MergeConflict as error:
        child_branch = next(
            (c.branch for c in children.found if c.tip == error.commit), error.commit
        )
        raise _BadCombine(
            "combine_conflict",
            f"Merging {child_branch} onto {task.worktree_branch} conflicts in: "
            f"{', '.join(error.paths)}.",
        ) from error
    except BranchNotRestored as error:
        raise _BadCombine("branch_not_restored", str(error)) from error
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return {
        "combined": children.combined(),
        "left_out": children.left_out,
        "branch": task.worktree_branch,
        "tip": tip,
        "resolved": [],
    }


def _check_worktree_is_clean(runs: "Runs", task: Task) -> None:
    """Raises `_BadCombine` if the Task's Worktree holds unfinished work."""
    assert task.worktree_path is not None
    unfinished = runs._git.unfinished_work(task.worktree_path)
    if unfinished is not None:
        raise _BadCombine("worktree_dirty", f"The Worktree of {task.worktree_branch}: {unfinished}")


def _children_to_combine(
    runs: "Runs", db: Session, run: Run, definition: dict[str, Any], directory: str
) -> "_Combining":
    """The Child Runs of the Delegate step the Join names, as a Combine step takes them. Raises
    `_BadCombine` where a child's branch no longer holds the commit its Run Completed with.
    """
    from cdeck.workflows.runs import _definition, _named  # here: `runs` imports this module

    join = _definition(run, definition["join"])
    listed = delegating.listed_children(runs, db, run, join["delegate"])
    children = [
        (index, child)
        for index, child in listed
        if child is not None and child.state == "completed"
    ]
    # Cancelled children, and those whose Run is gone, are left out.
    left_out = [
        _combined_entry(index, child)
        for index, child in listed
        if child is None or child.state == "cancelled"
    ]
    found: list[_ChildTip] = []
    for index, child in children:
        branch = (get_task(db, child.task_id).worktree_branch) if child.task_id else None
        tip = child.end_commit
        try:
            held = bool(branch and tip and runs._git.branch_contains(directory, branch, tip))
        except GitError as error:
            raise _BadCombine(
                "base_unavailable", f"The branch {branch} could not be read: {error}"
            ) from error
        if not held or branch is None or tip is None:
            raise _BadCombine(
                "base_unavailable",
                f"The branch {branch or '(none)'} of {_named(child)} no longer holds the "
                "commit its Run Completed with.",
            )
        found.append(_ChildTip(index, child, branch, tip))
    try:
        leaves = [
            mine
            for mine in found
            if not any(
                runs._git.commit_contains(directory, other.tip, mine.tip)
                and (other.tip != mine.tip or other.index < mine.index)
                for other in found
                if other.index != mine.index
            )
        ]
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return _Combining(found, leaves, left_out)


class _Combining(NamedTuple):
    """What a Combine step takes of the Child Runs it waited for: those it combines, in list order,
    those of them it has to merge, and what it lists of those it leaves out.
    """

    found: "list[_ChildTip]"
    to_merge: "list[_ChildTip]"
    left_out: list[dict[str, Any]]

    def combined(self) -> list[dict[str, Any]]:
        return [_combined_entry(c.index, c.run, c.tip) for c in self.found]


class _ChildTip(NamedTuple):
    """A Completed Child Run a Combine step merges: its place in the list, the Run, its Task's
    branch and the commit the Run Completed with.
    """

    index: int
    run: Run
    branch: str
    tip: str


def _combined_entry(index: int, child: Run | None, commit: str | None = None) -> dict[str, Any]:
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


# Child Tasks of a Combine step: the entry of each, as the step lists it, and what an Agent is told.
_Children = list[tuple[dict[str, Any], resolving.Child]]


def _merge_of(merge: dict[str, Any], branch: str) -> resolving.Merge:
    """What the Combine step merges when it merges one Child Run's branch onto its own: an Agent
    may ask, and a Gate follows what it resolved.
    """
    return resolving.Merge(branch, merge["child_branch"], gate=True, asking=True)


def _merge_recorded(merging: dict[str, Any]) -> resolving.Merge:
    """The same, as an Attempt's `merging` records it."""
    return resolving.Merge.of(merging, gate=True, asking=True)


Plan = tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]

# The type of the step that merges a Child Run's blockers (`blockers_steps.TYPE`), named here as
# that module imports this one.
BLOCKERS_TYPE = "blockers"

# The step types whose merges an Agent may resolve: a Combine step, and that step.
MERGING_STEP_TYPES = ("combine", BLOCKERS_TYPE)


class _How(NamedTuple):
    """What differs between the merges of a Combine step and those of a Child Run's blockers: the
    reason a Conflict that no Agent may resolve fails the step with, the merge as Attempts record
    it, the heading and text of the Tasks the Agent is told of, the note of a refusal it is told
    of, and which of the Runs the step lists the Agent is told of.
    """

    conflict_reason: str
    merge_of: Callable[[dict[str, Any], str], resolving.Merge]
    tasks: Callable[[Session, Run], tuple[str, str]]
    refusal: Callable[[Session, Step], str | None]
    belongs: Callable[[Run, Run], bool]


class _BadCombine(Exception):
    """A Combine step can't merge: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


# --- a Combine step whose Conflicts an Agent may resolve (ADR-0038) ---------------------------


def _carry_out_resolving(runs: "Runs", db: Session, run: Run, step: Step, project: Project) -> bool:
    """Carry the Combine step on from wherever it has got to: merge the children one by one, and
    where one conflicts, start an Attempt that resolves it once it is the step's turn. Once all
    are merged the Run goes on, or waits At a Gate where an Agent resolved something. Whether
    anything changed.

    Called with the write lock held, which is let go for a moment after each merge, as where it
    left the branch is saved then. A Cancel in between puts the branch back.
    """
    from cdeck.workflows.runs import _definition  # here: `runs` imports this module

    definition = _definition(run, step.key)
    task = get_task(db, run.task_id)
    agent = resolving.agent_definition(definition, asking=True)
    try:
        if step.combining is not None and step.combining["waits"]:
            # Asked before git is, which has nothing to do while the step waits.
            waiting = admission.waits_for(runs, db, run, task, agent)
            if waiting is not None:
                return queue(db, run, step, waiting)
        if not _begin(runs, db, run, step, task, definition, project):
            return True
        if not _merge_children(runs, db, run, step, task, agent, project):
            return True
        _finish(runs, db, run, step, task)
    except _BadCombine as error:
        step.clear_waiting()
        runs._fail_step(run, step, error.reason, str(error))
    db.commit()
    runs._do_what_is_due()
    return True


def queue(db: Session, run: Run, step: Step, waiting: tuple[WaitingFor, str | None]) -> bool:
    """Have the step wait for this. Whether that is new."""
    if (run.state, step.waiting_for, step.waiting_reset) == ("queued", *waiting):
        db.rollback()
        return False
    run.state = "queued"
    step.waiting_for, step.waiting_reset = waiting
    db.commit()
    return True


def _save(db: Session, run: Run, step: Step, **changes: Any) -> bool:
    """Save where the step has got to, at once, so that it is known whatever happens next, and
    lock other changes out again. Whether the step still runs: False if a Cancel ended it.
    """
    step.combining = {**(step.combining or {}), **changes}
    db.commit()
    lock_out_other_changes(db)
    db.refresh(run)
    db.refresh(step)
    if run.state in ("queued", "running") and step.state == "running":
        return True
    db.rollback()
    return False


def _begin(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    definition: dict[str, Any],
    project: Project,
    plan: "Callable[[], Plan] | None" = None,
) -> bool:
    """Note where the branch is before anything is merged, or, for a step that goes on, see to
    it that the branch is as cdeck left it: whoever changed it while the step waited is not to
    lose that. A step that had merged nothing yet begins anew then. Whether the step still runs.
    `plan` says what is to be merged, as `merges`, `combined` and `left_out` of the step: where
    there is none it is the Completed Child Runs of the Join's Delegate step.
    """
    assert task.worktree_path is not None and task.worktree_branch is not None
    began_at = None  # of a step that begins anew after its Agent asked: where the branch began
    if step.combining is not None:
        # The Worktree may have been made anew since.
        at = step.combining = {**step.combining, "worktree": task.worktree_path}
        if at.get("rebuild") is not None:  # an Accept, which puts back what the Agent resolved
            return _rebuild(runs, db, run, step)
        if at.get("doing") is not None:
            at = _settle_doing(runs, step, at)
        # Where cdeck stopped as it put the branch back, which may be done: what put it back,
        # a failure, is found again from what the step left, so the step begins anew.
        target = _put_back_target(at)
        if at["left_at"] == target or not _is_back(runs, at):
            if (changed := _changed_by_others(runs, at)) is None:
                return True
            # An Agent that asked left the branch as just before its merge, whatever the user did
            # to it since is theirs, and the step goes on from there.
            asked = at.get("asked") and _not_checked_out(runs, at) is None
            added = not asked and at["left_at"] != target and _only_added_to(runs, at)
            if at["left_at"] != target and not asked and not added:
                _check_worktree_is_clean(runs, task)
                raise _BadCombine("branch_moved", changed)
            # A commit of the user's on top of the merges: the step goes on above it, and nothing
            # is put back past it for the rest of the step (`floor`, set below).
            if asked or added or at.get("floor"):
                began_at = at["start"]
        if began_at is None:
            step.combining = None
    if plan is None:
        children = _children_to_combine(runs, db, run, definition, project.working_dir)
        merges = [
            {
                "commit": child.tip,
                "child_branch": child.branch,
                "entry": _combined_entry(child.index, child.run),
            }
            for child in children.to_merge
        ]
        combined, left_out = children.combined(), children.left_out
    else:
        merges, combined, left_out = plan()
    _check_worktree_is_clean(runs, task)
    tip = _tip_of(runs, task.worktree_path, task.worktree_branch)
    if tip is None:
        raise _BadCombine("worktree_failed", f"There is no branch {task.worktree_branch}.")
    if began_at is not None and tip == (step.combining or {})["left_at"]:
        return True  # what was found is gone again, and the branch never moved
    floor = _floor_at(runs, step, tip) if began_at is not None else None
    start = began_at or tip
    kept, seen = _resolutions_held(runs, db, run, step, task.worktree_path, tip)
    return _save(
        db,
        run,
        step,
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


def _only_added_to(runs: "Runs", at: dict[str, Any]) -> bool:
    """Whether the branch of a step with no Attempt at work holds all that cdeck left on it, with
    commits of the user's on top, and is checked out in its Worktree: a branch moved any other way
    is not the user committing, and fails the step.
    """
    try:
        tip = _tip_of_branch(runs, at)
        return (
            tip is not None
            and at["left_at"] is not None
            and _not_checked_out(runs, at) is None
            and runs._git.commit_contains(at["worktree"], tip, at["left_at"])
        )
    except GitError:
        return False


def _tip_of(runs: "Runs", directory: str, branch: str) -> str | None:
    """Where the branch is. Raises `_BadCombine` if that can't be read."""
    try:
        return runs._git.refs(directory).get(f"refs/heads/{branch}")
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error


def _note_move(
    step: Step, branch: str, old: str | None, new: str | None, floor: str | None = None
) -> None:
    """Record that cdeck moved the branch, for the checks after other Tasks' steps (ADR-0038). The
    `floor` is the last commit of the user's that the commit holds, which a step that finds the
    branch there again needs to tell it from a commit of the user's: the step's own where not told.
    """
    floor = floor or (step.combining or {}).get("floor")
    move = {"branch": branch, "old": old, "new": new, "at": utcnow().isoformat(), "floor": floor}
    step.branch_moves = [*(step.branch_moves or []), move]


def _settle_doing(runs: "Runs", step: Step, at: dict[str, Any]) -> dict[str, Any]:
    """Where cdeck stopped between asking git for a merge and recording what it made: end the
    merge if it was left open, and if the branch holds what that merge made, take that as where
    cdeck left it. A commit of the user's on top of it then still counts as the user's, and a
    branch that holds no such merge is the user's own change.
    """
    worktree, branch = at["worktree"], at["branch"]
    made = None
    try:
        runs._git.abort_merge(worktree, at["doing"])
        tip = runs._git.refs(worktree).get(f"refs/heads/{branch}")
        if tip is not None and at["left_at"] is not None and tip != at["left_at"]:
            made = runs._git.merge_made(worktree, tip, at["left_at"], at["doing"])
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    changes: dict[str, Any] = {"doing": None}
    if made is not None:
        _note_move(step, branch, at["left_at"], made)
        changes["left_at"] = made
    step.combining = {**at, **changes}
    return step.combining


def _resolutions_held(
    runs: "Runs", db: Session, run: Run, step: Step, worktree: str, tip: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """The Resolutions of earlier tries of the step that the branch holds, which a put-back was not
    allowed to drop, and the merge commits of all that a Gate of this Run has shown.
    """
    kept: list[dict[str, Any]] = []
    try:
        for attempt in sorted(runs._attempts_of(db, step.id), key=lambda a: a.number):
            resolution = (attempt.merging or {}).get("resolution")
            if resolution is not None and runs._git.commit_contains(
                worktree, tip, resolution["merge_commit"]
            ):
                kept.append(resolution)
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    seen = [
        commit
        for gate in db.exec(select(Step).where(Step.run_id == run.id, Step.type == "gate"))
        if (gate.definition or {}).get("combine") == step.key
        for commit in (gate.definition or {}).get("shown", [])
    ]
    return kept, seen


def _merge_children(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    agent: dict[str, Any],
    project: Project,
    how: "_How | None" = None,
) -> bool:
    """Merge the children that the branch does not hold yet. Whether all are merged: if not, the
    step waits, or an Attempt is at work on a Conflict, or the Run has ended meanwhile, and all of
    that is saved. `how` says what differs where the merges are a Child Run's blockers.
    """
    how = how or _COMBINE
    assert step.combining is not None
    worktree, branch = step.combining["worktree"], step.combining["branch"]
    for merge in step.combining["merges"]:
        conflict: OpenConflict | None = None
        # Known before git is asked, so that cdeck, if it stops meanwhile, can tell its own merge
        # from a commit of the user's. This also sees to a Cancel that came in between.
        if not _save(db, run, step, doing=merge["commit"]):
            return False
        try:
            try:
                runs._git.merge_commits(worktree, [merge["commit"]])  # skips one it holds
            except MergeConflict as clash:  # which changed nothing
                if protected := [path for path in clash.paths if checks.is_protected(path)]:
                    raise _BadCombine(
                        how.conflict_reason,
                        resolving.protected_message(how.merge_of(merge, branch), protected),
                    ) from clash
                waiting = admission.waits_for(runs, db, run, task, agent)
                if waiting is not None:
                    step.combining = {**step.combining, "waits": True}
                    queue(db, run, step, waiting)
                    return False
                conflict = runs._git.leave_conflict_open(worktree, merge["commit"])
        except BranchNotRestored as error:
            raise _BadCombine("branch_not_restored", str(error)) from error
        except GitError as error:
            raise _BadCombine("worktree_failed", str(error)) from error
        if conflict is not None:
            _start_resolving(runs, db, run, step, task, agent, project, merge, conflict, how)
            db.commit()
            runs._do_what_is_due()
            return False
        try:
            tip = _tip_of(runs, worktree, branch)
        except _BadCombine:
            # It may hold the merge by now, so nothing may take it to be where it was.
            step.combining = {**step.combining, "left_at": None}
            raise
        if tip != step.combining["left_at"]:
            _note_move(step, branch, step.combining["left_at"], tip)
            step.combining = {**step.combining, "asked": False}
        if not _save(db, run, step, left_at=tip, doing=None):
            return False
    return True


def _start_resolving(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    agent: dict[str, Any],
    project: Project,
    merge: dict[str, Any],
    conflict: OpenConflict,
    how: "_How",
) -> None:
    """Start the Attempt that resolves the Conflict just left open, or fail the step."""
    from cdeck.workflows.runs import _agent_of_step, last_attempt  # here: `runs` imports this

    assert step.id is not None and step.combining is not None
    at = step.combining = {**step.combining, "waits": False, "open": True, "asked": False}
    if (key := _agent_of_step(run, agent)) not in runs._adapters:
        raise _BadCombine("agent_not_available", f"There is no step adapter for {key}.")
    onto, merged = _involved(runs, db, run, at, project.working_dir, conflict, how.belongs)
    heading, text = how.tasks(db, run)
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    last = last_attempt(db, step.id)
    runs._start_attempt(
        db,
        run,
        task,
        step,
        agent,
        steps,
        (last.number if last else 0) + 1,
        step.waiting_limits or {},  # those a Retry raised, for each Attempt of it
        merging={
            "branch": at["branch"],
            "child_branch": merge["child_branch"],
            "entry": merge["entry"],
            "conflict": asdict(conflict),
            "onto": [entry for entry, _ in onto],
            "merged": [entry for entry, _ in merged],
        },
        prompt=resolving.prompt(
            how.merge_of(merge, at["branch"]),
            at["worktree"],
            conflict.paths,
            resolving.Context(
                heading, text, [told for _, told in onto], [told for _, told in merged]
            ),
            how.refusal(db, step),
        ),
    )


def _parent_task(db: Session, run: Run) -> tuple[str, str]:
    """The Task a Combine step's Agent is told of: the Parent Task, as its Run holds it."""
    return "The Parent Task", task_text.held(run)


def _is_child_of(child: Run, run: Run) -> bool:
    return child.parent_run_id == run.id


def _gates_of(db: Session, step: Step) -> list[Step]:
    """The Gates cdeck added for the Combine step, oldest first."""
    gates = db.exec(
        select(Step)
        .where(Step.run_id == step.run_id, Step.type == "gate")
        .order_by(col(Step.position))
    )
    return [gate for gate in gates if (gate.definition or {}).get("combine") == step.key]


def _note_of_refusal(db: Session, step: Step) -> str | None:
    """The note the user gave with the last Answer at a Gate of the Combine step, where that was
    `no`; None if there was none.
    """
    answered = [gate.output for gate in _gates_of(db, step) if gate.output]
    last = answered[-1] if answered else {}
    return (last.get("note") or None) if last.get("answer") == resolving.NO else None


def _involved(
    runs: "Runs",
    db: Session,
    run: Run,
    at: dict[str, Any],
    directory: str,
    conflict: OpenConflict,
    belongs: Callable[[Run, Run], bool],
) -> tuple["_Children", "_Children"]:
    """The Child Tasks the step merged whose work the branch holds already, and those that the
    merge brings, each with the entry the step lists it by and as its Run holds it. One whose Run
    is gone, or that `belongs` says is not the step's, is left out.
    """
    onto: _Children = []
    merged: _Children = []
    try:
        for entry in at["combined"]:
            child = db.get(Run, entry["run_id"]) if entry["run_id"] is not None else None
            if child is None or not belongs(child, run):
                continue
            told = resolving.Child(task_text.held(child), delegating._summary_of(db, child))
            if runs._git.commit_contains(directory, conflict.into, entry["commit"]):
                onto.append((entry, told))
            elif runs._git.commit_contains(directory, conflict.commit, entry["commit"]):
                merged.append((entry, told))
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return onto, merged


_COMBINE = _How("combine_conflict", _merge_of, _parent_task, _note_of_refusal, _is_child_of)


def take_resolution(
    runs: "Runs",
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
) -> None:
    """Commit the merge whose Conflict the Attempt says it resolved, after the checks that what it
    left can be taken, or fail the step. The next merge follows when the Run is next looked at.
    `found` is what the checks after the step found, if they were made.
    """
    assert attempt.merging is not None and step.combining is not None
    at, merging = step.combining, attempt.merging
    conflict = OpenConflict(**merging["conflict"])
    merge = _merge_recorded(merging)
    branch = merge.onto
    failure: tuple[str, str | None] | None = None
    made, others, shown = "", [], {}
    given = resolving.reasons_given(output)
    if (moved := _moved_by_attempt(runs, at, conflict)) is not None:
        failure = ("branch_moved", moved)
    elif (problem := resolving.problem(output, conflict, at["worktree"])) is not None:
        failure = ("blockers_conflict" if step.type == "blockers" else "combine_conflict", problem)
    elif found is not None and (code := found.reason()) is not None:
        failure = (code, None)
        if code == "refs_changed":  # alone: it would have been taken
            attempt.merging = _keep_resolution(runs, step, attempt, given, found.note())
    else:
        try:
            made = runs._git.finish_conflict(
                at["worktree"],
                conflict,
                resolving.commit_message(merge.onto, merge.merged, conflict.paths),
            )
            others, shown = _read_resolution(runs, at, merging, given, made)
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        runs._fail_step(run, step, failure[0], _joined(failure[1], note))
        return
    attempt.state = "succeeded"
    resolution = _resolution(merging, conflict, given, made, others, shown)
    _note_move(step, branch, conflict.into, made)
    # Kept on the Attempt, so that a Retry that finds it on the branch takes it up again.
    attempt.merging = {**merging, "resolution": resolution}
    step.combining = {
        **at,
        "left_at": made,
        "open": False,
        "doing": None,
        "asked": False,
        "resolved": [*at["resolved"], resolution],
    }


def _read_resolution(
    runs: "Runs", at: dict[str, Any], merging: dict[str, Any], given: dict[str, str], made: str
) -> tuple[list[str], dict[str, Any]]:
    """The files the merge commit changed beside those in Conflict, and what the Gate shows of it.
    Read while git is sure to have all that they are read from. Raises GitError.
    """
    conflict, git, worktree = OpenConflict(**merging["conflict"]), runs._git, at["worktree"]
    changed = git.changed_files(worktree, conflict.tree, made)
    others = [path for path in changed if path not in conflict.paths]
    shown = resolving.shown(
        merging,
        given,
        git.differences(worktree, conflict.into, made, conflict.paths),
        git.differences(worktree, conflict.commit, made, conflict.paths),
        git.differences(worktree, conflict.tree, made, others),
    )
    return others, shown


def _resolution(
    merging: dict[str, Any],
    conflict: OpenConflict,
    given: dict[str, str],
    made: str,
    others: list[str],
    shown: dict[str, Any],
) -> dict[str, Any]:
    """A Resolution as the step lists it."""
    return {
        **merging["entry"],
        "child_branch": merging["child_branch"],
        "branch": merging["branch"],
        "files": conflict.paths,
        "other_files": others,
        "merge_commit": made,
        "reasons": {path: given[path] for path in conflict.paths},
        "shown": shown,
    }


# --- Accept: what an Attempt that failed only because other refs changed is kept for ----------


def pack_of(attempt: Attempt) -> Path:
    """The file in the Attempt's record that holds what it resolved, where Accept may need that."""
    return Path(attempt.directory) / "resolution.pack"


def has_kept(attempt: Attempt | None) -> bool:
    """Whether the Attempt holds what Accept needs to rebuild what it resolved."""
    return attempt is not None and attempt.merging is not None and "kept" in attempt.merging


def _keep_resolution(
    runs: "Runs", step: Step, attempt: Attempt, given: dict[str, str], note: str
) -> dict[str, Any]:
    """The `merging` of an Attempt that failed only because other branches or tags changed, with
    what Accept needs to carry the step on from there once the branch has been put back: the step's
    `combining` as it is to be then (`at`), the `resolution` and the `note` on what had changed. The
    commits, those of the step's earlier Resolutions among them, go into a file of the Attempt's
    record, as git may drop them. If git can't write it, `merging` is as it was, and Accept is not
    offered.
    """
    at, merging = step.combining, dict(attempt.merging or {})
    assert at is not None
    conflict = OpenConflict(**merging["conflict"])
    try:
        made = runs._git.keep_resolution(
            at["worktree"],
            conflict,
            resolving.commit_message(merging["branch"], merging["child_branch"], conflict.paths),
            _put_back_target(at),
            str(pack_of(attempt)),
        )
        others, shown = _read_resolution(runs, at, merging, given, made)
    except GitError:
        logger.exception("Could not keep what Attempt %s resolved", attempt.id)
        return merging
    resolution = _resolution(merging, conflict, given, made, others, shown)
    after = {**at, "left_at": _put_back_target(at), "open": False, "doing": None, "rebuild": made}
    return {**merging, "kept": {"at": after, "resolution": resolution, "note": note}}


def kept_questions(attempt: Attempt) -> str | None:
    """What the Attempt asked, if Accept is to leave the Run Asking."""
    return ((attempt.merging or {}).get("kept") or {}).get("questions")


def _keep_questions(
    runs: "Runs", step: Step, attempt: Attempt, questions: str, note: str
) -> dict[str, Any]:
    """As `_keep_resolution`, for an Attempt that asked: what is kept are the commits of the step's
    earlier Resolutions, up to where the merge that asked began, and Accept leaves the Run Asking
    with the branch there. If git can't write them, `merging` is as it was.
    """
    at, merging = step.combining, dict(attempt.merging or {})
    assert at is not None
    conflict = OpenConflict(**merging["conflict"])
    try:
        runs._git.keep_commits(
            at["worktree"], conflict.into, _put_back_target(at), str(pack_of(attempt))
        )
    except GitError:
        logger.exception("Could not keep what Attempt %s had resolved before it asked", attempt.id)
        return merging
    after = {**at, "left_at": _put_back_target(at), "open": False, "doing": None}
    after["rebuild"] = conflict.into
    return {**merging, "kept": {"at": after, "questions": questions, "note": note}}


def accept_note(step: Step, last: Attempt | None) -> str | None:
    """What Accepting the failed Combine step does, for the Run page to show with the offer; None
    for any other Step or where Accept is not offered.
    """
    if step.type not in MERGING_STEP_TYPES or step.state != "failed" or not has_kept(last):
        return None
    after = "the Gate" if step.type == "combine" else "the Run"
    return (
        "Accepting puts what the Agent resolved back onto the branch, then goes on to the merges "
        f"that are left and {after}."
    )


def check_accept(runs: "Runs", db: Session, task: Task, last: Attempt | None) -> None:
    """Refuse an Accept of the failed Combine step whose last Attempt this is, if what the Attempt
    resolved can't be put back onto the branch. Nothing is changed.
    """
    assert last is not None and last.merging is not None
    project = get_project(db, task.project_id)
    if (refused := rebuild_refusal(runs, task, project, last)) is not None:
        raise RuleViolation(*refused)


def begin_accept(step: Step, task: Task, last: Attempt | None) -> None:
    """Not over with an Accept: what the step's Agent resolved is put back onto the branch, whose
    merges went when it failed, before the merges that are left and the Gate. That is carried out
    when the Run is next looked at, as every merge is.
    """
    assert last is not None and last.merging is not None
    at = last.merging["kept"]["at"]
    step.combining = {**at, "worktree": task.worktree_path or at["worktree"]}
    step.state, step.finished_at = "running", None
    step.started_at = utcnow()  # a look begun before is stale now


def rebuild_refusal(
    runs: "Runs", task: Task, project: Project, attempt: Attempt
) -> tuple[str, str] | None:
    """Why what the Attempt resolved can't be put back onto the branch, as a code and in words;
    None if it can: the branch is where it was put back to, and checked out, with its files clean.
    A Worktree that is gone holds nothing to lose, and is made anew.
    """
    assert attempt.merging is not None
    at = attempt.merging["kept"]["at"]
    branch = at["branch"]
    if not project.parallel_sessions:
        return "parallel_sessions_off", "Parallel Sessions are off in this Project."
    if task.worktree_branch != branch:
        return "changed_since", f"The Task's branch is not {branch} any more."
    try:
        if needs_new_worktree(project, task):
            tip = runs._git.refs(project.working_dir).get(f"refs/heads/{branch}")
            if tip != at["left_at"]:
                return (
                    "changed_since",
                    f"{branch} is at {tip or 'no commit'}, where cdeck had left it at "
                    f"{at['left_at']}.",
                )
        else:
            assert task.worktree_path is not None
            if changed := _changed_by_others(runs, {**at, "worktree": task.worktree_path}):
                return "changed_since", changed
    except GitError as error:
        return "git_unavailable", str(error)
    if not pack_of(attempt).is_file():
        return "resolution_gone", "What the Agent resolved is not in the Attempt's record."
    return None


def _lost_rebuild(db: Session, step: Step, why: str) -> _BadCombine:
    """What the step fails with where what the Agent resolved can't be put back onto the branch:
    the reason it had failed for, so that Accept is still offered.
    """
    attempt = last_attempt_of(db, step)
    assert attempt is not None and attempt.merging is not None
    note, branch = attempt.merging["kept"]["note"], attempt.merging["branch"]
    return _BadCombine(
        "refs_changed",
        f"{note} What the Agent resolved could not be put back onto {branch}: {why}",
    )


def last_attempt_of(db: Session, step: Step) -> Attempt | None:
    from cdeck.workflows.runs import last_attempt  # here: `runs` imports this module

    assert step.id is not None
    return last_attempt(db, step.id)


def _rebuild(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Put what the Agent resolved, which the user Accepted, back onto the branch, and have the
    step be where it would have been had the check passed. Whether the step still runs. Raises
    `_BadCombine`, for the reason the step had failed for, so that Accept is still offered.

    That it has begun is saved first, with the Resolution on its Attempt, so that one that gets
    onto the branch has its Gate whatever happens next. If cdeck stops half way, it is begun again:
    the files are cdeck's own then, and only a branch that someone moved meanwhile is left alone.
    """
    assert step.combining is not None
    attempt = last_attempt_of(db, step)
    assert attempt is not None and attempt.merging is not None
    at = step.combining
    if not at["open"]:
        if (changed := _changed_by_others(runs, at)) is not None:
            raise _lost_rebuild(db, step, changed)
        kept = attempt.merging["kept"]
        if "resolution" in kept:
            resolution = kept["resolution"]
            attempt.merging = {**attempt.merging, "resolution": resolution}
            begun: dict[str, Any] = {"resolved": [*at["resolved"], resolution]}
        else:
            begun = {}
        if not _save(db, run, step, open=True, **begun):
            return False
    at = step.combining
    branch, start, made = at["branch"], _put_back_target(at), at["rebuild"]
    if (changed := _moved_in_rebuild(runs, at)) is not None:
        raise _lost_rebuild(db, step, changed)
    try:
        if _tip_of(runs, at["worktree"], branch) != made:
            runs._git.restore_resolution(at["worktree"], made, str(pack_of(attempt)))
    except (GitError, _BadCombine) as error:
        raise _lost_rebuild(db, step, str(error)) from error
    _note_move(step, branch, start, made)
    attempt.state, attempt.reason = "succeeded", None
    questions = kept_questions(attempt)
    attempt.merging = {key: value for key, value in attempt.merging.items() if key != "kept"}
    step.accepted = True
    if questions is None:
        return _save(db, run, step, left_at=made, open=False, rebuild=None)
    # What the Agent asked, as take_questions leaves the Run: Asking, the branch just before the
    # merge that asked.
    step.combining = {**at, "left_at": made, "open": False, "rebuild": None, "doing": None}
    step.combining["asked"] = True
    runs._wait_while_asking(run, step, attempt, questions)
    db.commit()
    runs._do_what_is_due()
    return False


def _moved_in_rebuild(runs: "Runs", at: dict[str, Any]) -> str | None:
    """Why the branch is not where cdeck alone has it as it puts back what was Accepted, in words;
    None if it is: checked out, and at the commit it was put back to or the one it is moved to.
    """
    if (elsewhere := _not_checked_out(runs, at)) is not None:
        return elsewhere
    branch, expected = at["branch"], (_put_back_target(at), at["rebuild"])
    try:
        tip = _tip_of_branch(runs, at)
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip in expected:
        return None
    return f"{branch} is at {tip or 'no commit'}, where cdeck had left it at {expected[0]}."


def take_questions(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    attempt: Attempt,
    questions: str,
    found: Any,
) -> None:
    """Leave the Run Asking what the Attempt asks about its Conflict, with the branch and the files
    as they were just before that merge, or fail the step where a check finds something: a failure
    wins (ADR-0021). What was merged and resolved before stays. `found` is as for `take_resolution`.

    That the merge is to be undone is saved before git is asked, so that a cdeck that stops half way
    goes on with it. Raises GitError if git can't say where the branch is, so that the next look
    asks again.
    """
    assert attempt.merging is not None and step.combining is not None
    conflict = OpenConflict(**attempt.merging["conflict"])
    failure: tuple[str, str | None] | None = None
    questions = questions.strip()
    if not step.combining.get("unmerging"):
        if (moved := _moved_by_attempt(runs, step.combining, conflict)) is not None:
            failure = ("branch_moved", moved)
        elif found is not None and (code := found.reason()) is not None:
            failure = (code, None)
            if code == "refs_changed" and questions:  # alone: Accept goes on to the questions
                attempt.merging = _keep_questions(runs, step, attempt, questions, found.note())
        elif not questions:
            failure = ("combine_conflict", "The Agent asked you, but gave no question.")
        elif not _save(db, run, step, unmerging=True):
            return  # a Cancel ended the step, which puts the branch back
    if failure is None:
        at = _take_up_unmerging(runs, step)
        try:
            if at["open"]:
                runs._git.put_back(at["worktree"], conflict.into, at["branch"])
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        runs._fail_step(run, step, failure[0], _joined(failure[1], note))
        return
    attempt.state = "succeeded"
    assert step.combining is not None
    step.combining = {**step.combining, "open": False, "doing": None, "asked": True}
    runs._wait_while_asking(run, step, attempt, questions)


def _take_up_unmerging(runs: "Runs", step: Step) -> dict[str, Any]:
    """See whether the merge of an Attempt that asked is still to be undone: not so once the
    branch is elsewhere, as by a commit of the user's made after cdeck stopped, or the Worktree is
    gone. The Attempt has ended, so nothing there is its doing then. Raises GitError if that can't
    be told.
    """
    at = step.combining
    assert at is not None
    still_open = not deleted_by_hand(at["worktree"]) and (
        runs._git.refs(at["worktree"]).get(f"refs/heads/{at['branch']}") == at["left_at"]
    )
    step.combining = {**at, "unmerging": False, "open": still_open}
    return step.combining


def note_moves(runs: "Runs", step: Step, attempt: Attempt, note: str) -> str:
    """What the checks after an Attempt of a Combine step noted, with what it did to the Task's own
    branch, which only cdeck may move here, put before it. Another cause that failed the step is
    named as itself, and this is added to it.
    """
    if attempt.merging is None or step.combining is None:
        return note
    moved = _moved_by_attempt(runs, step.combining, OpenConflict(**attempt.merging["conflict"]))
    return _joined(moved, note) or ""


def _moved_by_attempt(runs: "Runs", at: dict[str, Any], conflict: OpenConflict) -> str | None:
    """What the Attempt did to the Task's own branch, which only cdeck may move here, in words;
    None if the branch is where the merge began, and checked out. If it can't be read, the checks
    after the step have said so already, or the commit that follows does.
    """
    branch = at["branch"]
    try:
        tip = runs._git.refs(at["worktree"]).get(f"refs/heads/{branch}")
        checked_out = runs._git.checked_out_branch(at["worktree"])
    except GitError:
        return None
    if tip is None:
        return f"The Agent deleted {branch}, which was at {conflict.into}."
    if tip != conflict.into:
        return f"The Agent moved {branch} to {tip}."
    if checked_out != branch:
        return f"The Agent left {checked_out or 'no branch'} checked out in place of {branch}."
    return None


def _finish(runs: "Runs", db: Session, run: Run, step: Step, task: Task, gate: bool = True) -> None:
    """Carry the Run on after the last merge, or hold it At the Gate cdeck adds where an Agent
    resolved something, unless the merge is one that no `gate` follows. Till its `go` the step has
    no result, so nothing can read one.
    """
    at = step.combining
    assert at is not None and run.id is not None
    step.clear_waiting()
    # A Resolution that no Gate has shown always gets one, also where a Retry found it on the
    # branch, and one that a Gate showed does not.
    if not gate or all(resolution["merge_commit"] in at["seen"] for resolution in at["resolved"]):
        _succeed(runs, db, run, step, task, at["left_at"])
        return
    shown = [resolution["merge_commit"] for resolution in at["resolved"]]
    step.combining = {**at, "seen": [*at["seen"], *shown]}  # from the moment the Gate is there
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    key = resolving.gate_key(step.key)
    # A Retry after a `no` may bring another, and the one answered stays.
    before = sum((s.definition or {}).get("combine") == step.key for s in steps)
    if before:
        key = f"{key}:{before + 1}"
    gate = Step(
        run_id=run.id,
        key=key,
        position=len(steps),
        type="gate",
        definition={
            "id": key,
            "type": "gate",
            "message": resolving.gate_message(at["branch"], at["resolved"]),
            "answers": [resolving.GO, resolving.NO],
            "combine": step.key,
            "branch": at["branch"],
            "start": at["start"],
            "floor": at.get("floor"),
            "shown": shown,
            "left_at": at["left_at"],
            "resolutions": [
                {"merge_commit": resolution["merge_commit"], **resolution["shown"]}
                for resolution in at["resolved"]
                if "shown" in resolution  # not in one made before cdeck kept them
            ],
        },
    )
    db.add(gate)
    step.state = "waiting"
    runs._wait_at_gate(db, run, gate)


def _succeed(runs: "Runs", db: Session, run: Run, step: Step, task: Task, tip: str | None) -> None:
    at = step.combining
    assert at is not None
    step.output = {
        "combined": at["combined"],
        "left_out": at["left_out"],
        "branch": at["branch"],
        "tip": tip,
        "resolved": [resolving.result_entry(resolution) for resolution in at["resolved"]],
    }
    step.combining = None
    step.state, step.finished_at = "succeeded", utcnow()
    run.state = "running"
    runs._begin_next(db, run, task)


def settle_gate(runs: "Runs", db: Session, run: Run, gate: Step, combine_key: str) -> None:
    """Carry the Run on after the Answer at the Gate of a Combine step: `go` gives the step its
    result, `no` puts the branch back and fails the step. Raises as `_tip_to_keep` does where `go`
    is refused, with the Gate still to answer.
    """
    step = db.exec(
        select(Step).where(Step.run_id == run.id, Step.key == combine_key, Step.state == "waiting")
    ).one()
    assert step.combining is not None
    if (gate.output or {}).get("answer") == resolving.GO:
        task = get_task(db, run.task_id)
        tip = _tip_to_keep(runs, db, task, step.combining)
        keep_where_branch_is(runs, db, run, gate)
        _succeed(runs, db, run, step, task, tip)
    else:
        keep_where_branch_is(runs, db, run, gate)
        runs._fail_step(
            run, step, "combine_conflict", "You answered no to how the Agent resolved that."
        )


def _tip_to_keep(runs: "Runs", db: Session, task: Task, at: dict[str, Any]) -> str:
    """Where the branch of the Combine step is, which `go` takes as it is. Raises RuleViolation
    while a Session is open on the Task, if the Worktree, where it is still there, has work that
    is not on the branch, or if the branch no longer holds the work of every combined child, and
    UpstreamFailure if the Sessions or the branch can't be read.
    """
    if runs._session_host is not None and task.id in live_task_ids(runs._session_host):
        raise RuleViolation(
            "session_open",
            "A Session is open on this Task and may still change its files. End it, then "
            "answer go.",
        )
    branch = at["branch"]
    if task.worktree_path is not None and not deleted_by_hand(task.worktree_path):
        unfinished = runs._git.unfinished_work(task.worktree_path)
        if unfinished is not None:
            raise RuleViolation(
                "worktree_dirty",
                f"The Worktree of {branch}: {unfinished} go takes only what is committed on "
                "the branch. Commit the changes or remove them, then answer go.",
            )
    directory = get_project(db, task.project_id).working_dir
    try:
        tip = _tip_of(runs, directory, branch)
    except _BadCombine as error:
        raise UpstreamFailure("git_unavailable", str(error)) from error
    if tip is None:
        raise RuleViolation("branch_gone", f"There is no branch {branch} any more.")
    missing = [
        f"{entry_text(entry)} ({entry['commit'][:8]})"
        for entry in at["combined"]
        if not runs._git.commit_contains(directory, tip, entry["commit"])
    ]
    if missing:
        raise RuleViolation(
            "child_commit_missing",
            f"{branch} no longer holds the commit of every combined Child Task. Missing: "
            f"{', '.join(missing)}.",
        )
    return tip


def shows_resolutions(step: Step) -> bool:
    """Whether the Step is the Gate of a Combine step and holds what an Agent resolved."""
    return resolving.is_gate_key(step.key) and "resolutions" in (step.definition or {})


def resolutions_at(runs: "Runs", db: Session, run: Run, step: Step) -> dict[str, Any] | None:
    """What the Gate of a Combine step shows of the Conflicts an Agent resolved, None for any
    other Step: `resolutions`, `left_at`, the commit cdeck left the branch at, `tip`, where the
    branch is now or was when the Gate was answered (None if it is gone), and `moved`, whether
    that is elsewhere. `moved` is None where that can't be told.
    """
    if not shows_resolutions(step):
        return None
    definition = step.definition or {}
    since = (
        _where_branch_is(runs, db, run, definition)
        if step.state == "waiting"
        else {"tip": definition.get("tip"), "moved": definition.get("moved")}
    )
    return {"resolutions": definition["resolutions"], "left_at": definition["left_at"], **since}


def _where_branch_is(
    runs: "Runs", db: Session, run: Run, definition: dict[str, Any]
) -> dict[str, Any]:
    task = get_task(db, run.task_id)
    try:
        tip = _tip_of(runs, get_project(db, task.project_id).working_dir, definition["branch"])
    except _BadCombine:
        return {"tip": None, "moved": None}
    return {"tip": tip, "moved": tip != definition["left_at"]}


def keep_where_branch_is(runs: "Runs", db: Session, run: Run, gate: Step) -> None:
    """Note on the Gate that is being answered what it said of the branch, which goes on."""
    if shows_resolutions(gate):
        definition = gate.definition or {}
        gate.definition = {**definition, **_where_branch_is(runs, db, run, definition)}


def _changed_by_others(runs: "Runs", at: dict[str, Any]) -> str | None:
    """How the branch or the files of a Combine step with no Attempt at work differ from how
    cdeck left them, in words; None if they don't.
    """
    branch, worktree = at["branch"], at["worktree"]
    if (elsewhere := _not_checked_out(runs, at)) is not None:
        return elsewhere
    try:
        tip = runs._git.refs(worktree).get(f"refs/heads/{branch}")
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip is None:
        return f"There is no branch {branch} any more."
    if at["left_at"] is None:
        return f"{branch} is at {tip}, and cdeck could not read where its merge had left it."
    if tip != at["left_at"]:
        return f"{branch} is at {tip}, where cdeck had left it at {at['left_at']}."
    unfinished = runs._git.unfinished_work(worktree)
    return f"The Worktree of {branch}: {unfinished}" if unfinished is not None else None


def _not_checked_out(runs: "Runs", at: dict[str, Any]) -> str | None:
    """Why the Worktree is not on the branch, so that putting it back would reset another one,
    or None if it is.
    """
    if not Path(at["worktree"]).is_dir():
        return f"The Worktree of {at['branch']} was removed."
    try:
        checked_out = runs._git.checked_out_branch(at["worktree"])
    except GitError as error:
        return f"The state of {at['branch']} can't be checked: {error}"
    if checked_out == at["branch"]:
        return None
    return f"The Worktree of {at['branch']} has {checked_out or 'no branch'} checked out."


class _PutBack(NamedTuple):
    """What became of the branch of a Combine step that ended without its merges: `back` as it was
    before the step, `left` alone, as someone else changed it, or `failed` to be put back. `said` is
    that in words, empty where there was nothing to put back.
    """

    state: Literal["back", "left", "failed"]
    said: str


def _is_back(runs: "Runs", at: dict[str, Any]) -> bool:
    """Whether the branch is at the commit it began at, checked out and with its files clean: where
    a put-back leaves it, which may be done already if cdeck stopped as it did it.
    """
    try:
        return (
            _tip_of_branch(runs, at) == _put_back_target(at)
            and _not_checked_out(runs, at) is None
            and runs._git.unfinished_work(at["worktree"]) is None
        )
    except (GitError, _BadCombine):
        return False


def _put_back_target(at: dict[str, Any]) -> str:
    """The commit the branch is put back at: the last commit of the user's on it since the step
    began, if there is one, so that nothing of theirs is lost, else where the step began.
    """
    return at.get("floor") or at["start"]


def _floor_at(runs: "Runs", step: Step, tip: str) -> str | None:
    """The last commit of the user's on the branch of a step that begins anew from `tip`, None if
    it holds none since the step began. A tip that is a merge of cdeck's own, to which the user
    took the branch back, is not theirs.
    """
    at = step.combining
    assert at is not None
    if tip == at["start"]:
        return None
    made = [move for move in step.branch_moves or [] if move["new"] == tip]
    if not made:
        return tip
    floor = made[-1].get("floor")
    try:
        kept = floor and runs._git.commit_contains(at["worktree"], tip, floor)
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return floor if kept else None


def _tip_of_branch(runs: "Runs", at: dict[str, Any]) -> str | None:
    return runs._git.refs(at["worktree"]).get(f"refs/heads/{at['branch']}")


def _put_back(runs: "Runs", step: Step) -> _PutBack:
    """Put the branch of the Combine step back to before its first merge, or to the last commit of
    the user's on it since, with which the step is through. Only if branch and files are just as
    cdeck left them, or as the Attempt at work on them did: no one else can change them while it
    runs. Otherwise they are left alone, which keeps every commit of the user's and what is below
    it, and the Run says where the branch began. Putting it back again after cdeck stopped doing so
    finds it back and does nothing more.
    """
    at = step.combining
    assert at is not None
    if at.get("unmerging"):  # cdeck stopped as it undid the merge of an Attempt that asked
        try:
            at = _take_up_unmerging(runs, step)
        except GitError as error:
            step.combining = None
            return _PutBack("failed", str(error))
    if at.get("doing") is not None and not at["open"]:
        try:  # cdeck stopped as it merged: that merge may be open, or made and not recorded
            at = _settle_doing(runs, step, at)
        except _BadCombine as error:
            step.combining = None
            return _PutBack("failed", str(error))
    step.combining = None
    branch, start, target = at["branch"], at["start"], _put_back_target(at)
    if not at["open"] and at["left_at"] == target:  # nothing was merged since
        return _PutBack("back", "") if target == start else _PutBack("left", _back_text(runs, at))
    if not at["open"] and _is_back(runs, at):
        return _PutBack("back", _back_text(runs, at))
    if at["open"] and at.get("rebuild") is not None:  # an Accept that was under way
        changed = _moved_in_rebuild(runs, at)
    elif at["open"]:
        changed = _not_checked_out(runs, at)
    else:
        changed = _changed_by_others(runs, at)
    if changed is not None:
        said = f"cdeck left {branch} and its files alone. It was at {start} before the step."
        return _PutBack(
            "left", " ".join(part for part in (changed, said, _retry_note(runs, at)) if part)
        )
    try:
        runs._git.put_back(at["worktree"], target, branch)
    except GitError as error:
        return _PutBack("failed", str(error))
    _note_move(step, branch, at["left_at"], target, floor=at.get("floor"))
    return _PutBack("back", _back_text(runs, at))


def _back_text(runs: "Runs", at: dict[str, Any]) -> str:
    """Where the branch is when it is back, in words, with what a Retry does with the Resolutions
    that stay below a commit of the user's.
    """
    branch, start, floor = at["branch"], at["start"], at.get("floor")
    if floor:
        return " ".join(
            part
            for part in (
                f"{branch} is back at {floor}, your last commit on it since the step. It was at "
                f"{start} before the step.",
                _retry_note(runs, {**at, "left_at": floor}),
            )
            if part
        )
    return f"{branch} is back at {start}, as it was before the step."


def _retry_note(runs: "Runs", at: dict[str, Any]) -> str:
    """What a Retry will do with the Resolutions the branch keeps, empty if it keeps none."""
    try:
        tip = _tip_of_branch(runs, at)
        kept = [
            resolution
            for resolution in at["resolved"]
            if tip is not None
            and runs._git.commit_contains(at["worktree"], tip, resolution["merge_commit"])
        ]
    except GitError:
        return ""
    return resolving.retry_note(kept, set(at["seen"])) or ""


def put_back_on_failure(
    runs: "Runs", step: Step, reason: str, message: str | None, texts: dict[str, str]
) -> tuple[str, str | None]:
    """The branch goes back whatever the step failed for: the reason and message of the failure,
    as they are to be recorded. A branch that could not be put back is the reason then.
    """
    back = _put_back(runs, step)
    if back.state == "failed" and reason != "branch_not_restored":
        message = _joined(texts.get(reason), message or "")
        reason = "branch_not_restored"
    return reason, _joined(message, back.said)


def step_to_put_back(runs: "Runs", db: Session, run_id: int) -> Step | None:
    """The Combine step of the Run that has merged or is to, if no Agent is at work on it, so that
    a Cancel of the Run is to put its branch back at once. Where an Agent is at work, which holds
    the files, `put_back_awaiting` does it once the Agent has stopped.
    """
    if runs._running_attempt(db, run_id) is not None:
        return None
    return db.exec(
        select(Step).where(Step.run_id == run_id, col(Step.combining).is_not(None))
    ).first()


def put_back_awaiting(runs: "Runs", db: Session) -> list[int]:
    """Put back the branch of each cancelled Combine step whose Agent has stopped, or had none,
    and the ids of their Tasks. The caller holds the write lock and commits.
    """
    done: list[int] = []
    for step in occupancy.steps_awaiting_put_back(db):
        run = db.get(Run, step.run_id)
        assert run is not None
        if occupancy.agent_is_stopping(db, run.task_id):
            continue
        put_back_cancelled(runs, step)
        db.add(step)
        done.append(run.task_id)
    return done


def put_back_cancelled(runs: "Runs", step: Step) -> None:
    """Put the branch of a Combine step back as its Run was Cancelled, at its Gate or between two
    merges, and say what became of it on the step.
    """
    floor = (step.combining or {}).get("floor")
    back = _put_back(runs, step)
    if back.state != "back" or floor:  # which names the commit of the user's it left the branch at
        step.failure_message = back.said
    if back.state == "failed":
        step.failure_reason = "branch_not_restored"


def _joined(message: str | None, note: str) -> str | None:
    return " ".join(part for part in (message, note) if part) or None


def tolerates_own_moves(
    git: Git,
    directory: str,
    db: Session,
    project_id: int,
    branch: str,
    old: str,
    new: str,
    since: datetime,
    is_busy: Callable[[], bool],
) -> bool | None:
    """Whether the branch of another Task, which went from `old` to `new` while a step of this Task
    ran since `since`, was moved only by cdeck's Combine steps (ADR-0038), put-backs included,
    and by commits added to it: those between and after cdeck's moves count only where its Task
    was busy (ADR-0035). None if cdeck made no move of it then, which leaves the question to the
    ordinary check.
    """
    query = (
        select(Step.branch_moves)
        .join(Run, col(Run.id) == Step.run_id)
        .join(Task, col(Task.id) == Run.task_id)
        .where(Task.project_id == project_id, col(Step.branch_moves).is_not(None))
    )
    moves = sorted(
        (
            move
            for recorded in db.exec(query)
            for move in recorded or []
            if move["branch"] == branch and datetime.fromisoformat(move["at"]) >= as_utc(since)
        ),
        key=lambda move: datetime.fromisoformat(move["at"]),
    )
    if not moves:
        return None
    at = old
    try:
        for move in moves:
            if at != move["old"] and not (
                move["old"] is not None
                and is_busy()
                and git.commit_contains(directory, move["old"], at)
            ):
                return False
            at = move["new"]
        return at == new or (
            at is not None and is_busy() and git.branch_contains(directory, branch, at)
        )
    except GitError:
        return False


# What `blockers_steps`, which merges a Child Run's blockers, takes from the Combine step's merging.
BadCombine = _BadCombine
How = _How
begin_merging = _begin
merge_children = _merge_children
combined_entry = _combined_entry
