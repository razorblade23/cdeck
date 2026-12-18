"""Combine steps (ADR-0029): merging the branches of the Completed Child Runs onto the Parent
Task's branch.

Free functions that take the `Runs` instance, as in `run_children`.
"""

from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken
from cdeck.board.worktrees import needs_new_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import (
    BranchNotRestored,
    GitError,
    MergeConflict,
    OpenConflict,
    deleted_by_hand,
)
from cdeck.workflows import (
    admission,
    checks,
    combine_branch,
    combine_resolutions,
    delegating,
    occupancy,
    resolving,
    task_text,
)
from cdeck.workflows.combining import entry_text
from cdeck.workflows.models import Attempt, Run, Step, WaitingFor

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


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
        except combine_branch.BadCombine as error:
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
    `BadCombine`, having changed nothing, naming why it can't.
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


def _check_worktree_is_clean(runs: "Runs", task: Task) -> None:
    """Raises `BadCombine` if the Task's Worktree holds unfinished work."""
    assert task.worktree_path is not None
    unfinished = runs._git.unfinished_work(task.worktree_path)
    if unfinished is not None:
        raise combine_branch.BadCombine(
            "worktree_dirty", f"The Worktree of {task.worktree_branch}: {unfinished}"
        )


def _children_to_combine(
    runs: "Runs", db: Session, run: Run, definition: dict[str, Any], directory: str
) -> "_Combining":
    """The Child Runs of the Delegate step the Join names, as a Combine step takes them. Raises
    `BadCombine` where a child's branch no longer holds the commit its Run Completed with.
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
            raise combine_branch.BadCombine(
                "base_unavailable", f"The branch {branch} could not be read: {error}"
            ) from error
        if not held or branch is None or tip is None:
            raise combine_branch.BadCombine(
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
                return combine_branch.queue(db, run, step, waiting)
        if not _begin(runs, db, run, step, task, definition, project):
            return True
        if not _merge_children(runs, db, run, step, task, agent, project):
            return True
        _finish(runs, db, run, step, task)
    except combine_branch.BadCombine as error:
        step.clear_waiting()
        runs._fail_step(run, step, error.reason, str(error))
    db.commit()
    runs._do_what_is_due()
    return True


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
            return combine_resolutions.rebuild(runs, db, run, step)
        if at.get("doing") is not None:
            at = combine_branch.settle_doing(runs._git, step, at)
        # Where cdeck stopped as it put the branch back, which may be done: what put it back,
        # a failure, is found again from what the step left, so the step begins anew.
        target = combine_branch.put_back_target(at)
        if at["left_at"] == target or not combine_branch.is_back(runs._git, at):
            if (changed := combine_branch.changed_by_others(runs._git, at)) is None:
                return True
            # An Agent that asked left the branch as just before its merge, whatever the user did
            # to it since is theirs, and the step goes on from there.
            asked = at.get("asked") and combine_branch.not_checked_out(runs._git, at) is None
            added = (
                not asked
                and at["left_at"] != target
                and combine_branch.only_added_to(runs._git, at)
            )
            if at["left_at"] != target and not asked and not added:
                _check_worktree_is_clean(runs, task)
                raise combine_branch.BadCombine("branch_moved", changed)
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
    tip = combine_branch.tip_of(runs._git, task.worktree_path, task.worktree_branch)
    if tip is None:
        raise combine_branch.BadCombine(
            "worktree_failed", f"There is no branch {task.worktree_branch}."
        )
    if began_at is not None and tip == (step.combining or {})["left_at"]:
        return True  # what was found is gone again, and the branch never moved
    floor = combine_branch.floor_at(runs._git, step, tip) if began_at is not None else None
    start = began_at or tip
    kept, seen = combine_resolutions.resolutions_held(runs, db, run, step, task.worktree_path, tip)
    return combine_branch.save(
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
        if not combine_branch.save(db, run, step, doing=merge["commit"]):
            return False
        try:
            try:
                runs._git.merge_commits(worktree, [merge["commit"]])  # skips one it holds
            except MergeConflict as clash:  # which changed nothing
                if protected := [path for path in clash.paths if checks.is_protected(path)]:
                    raise combine_branch.BadCombine(
                        how.conflict_reason,
                        resolving.protected_message(how.merge_of(merge, branch), protected),
                    ) from clash
                waiting = admission.waits_for(runs, db, run, task, agent)
                if waiting is not None:
                    step.combining = {**step.combining, "waits": True}
                    combine_branch.queue(db, run, step, waiting)
                    return False
                conflict = runs._git.leave_conflict_open(worktree, merge["commit"])
        except BranchNotRestored as error:
            raise combine_branch.BadCombine("branch_not_restored", str(error)) from error
        except GitError as error:
            raise combine_branch.BadCombine("worktree_failed", str(error)) from error
        if conflict is not None:
            _start_resolving(runs, db, run, step, task, agent, project, merge, conflict, how)
            db.commit()
            runs._do_what_is_due()
            return False
        try:
            tip = combine_branch.tip_of(runs._git, worktree, branch)
        except combine_branch.BadCombine:
            # It may hold the merge by now, so nothing may take it to be where it was.
            step.combining = {**step.combining, "left_at": None}
            raise
        if tip != step.combining["left_at"]:
            combine_branch.note_move(step, branch, step.combining["left_at"], tip)
            step.combining = {**step.combining, "asked": False}
        if not combine_branch.save(db, run, step, left_at=tip, doing=None):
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
        raise combine_branch.BadCombine(
            "agent_not_available", f"There is no step adapter for {key}."
        )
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
        raise combine_branch.BadCombine("worktree_failed", str(error)) from error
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
            attempt.merging = combine_resolutions.keep_resolution(
                runs._git, step, attempt, given, found.note()
            )
    else:
        try:
            made = runs._git.finish_conflict(
                at["worktree"],
                conflict,
                resolving.commit_message(merge.onto, merge.merged, conflict.paths),
            )
            others, shown = combine_resolutions.read_resolution(runs._git, at, merging, given, made)
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        runs._fail_step(run, step, failure[0], combine_branch.joined(failure[1], note))
        return
    attempt.state = "succeeded"
    resolution = combine_resolutions.resolution(merging, conflict, given, made, others, shown)
    combine_branch.note_move(step, branch, conflict.into, made)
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
                attempt.merging = combine_resolutions.keep_questions(
                    runs._git, step, attempt, questions, found.note()
                )
        elif not questions:
            failure = ("combine_conflict", "The Agent asked you, but gave no question.")
        elif not combine_branch.save(db, run, step, unmerging=True):
            return  # a Cancel ended the step, which puts the branch back
    if failure is None:
        at = combine_branch.take_up_unmerging(runs._git, step)
        try:
            if at["open"]:
                runs._git.put_back(at["worktree"], conflict.into, at["branch"])
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        runs._fail_step(run, step, failure[0], combine_branch.joined(failure[1], note))
        return
    attempt.state = "succeeded"
    assert step.combining is not None
    step.combining = {**step.combining, "open": False, "doing": None, "asked": True}
    runs._wait_while_asking(run, step, attempt, questions)


def note_moves(runs: "Runs", step: Step, attempt: Attempt, note: str) -> str:
    """What the checks after an Attempt of a Combine step noted, with what it did to the Task's own
    branch, which only cdeck may move here, put before it. Another cause that failed the step is
    named as itself, and this is added to it.
    """
    if attempt.merging is None or step.combining is None:
        return note
    moved = _moved_by_attempt(runs, step.combining, OpenConflict(**attempt.merging["conflict"]))
    return combine_branch.joined(moved, note) or ""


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
        tip = combine_branch.tip_of(runs._git, directory, branch)
    except combine_branch.BadCombine as error:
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
        tip = combine_branch.tip_of(
            runs._git, get_project(db, task.project_id).working_dir, definition["branch"]
        )
    except combine_branch.BadCombine:
        return {"tip": None, "moved": None}
    return {"tip": tip, "moved": tip != definition["left_at"]}


def keep_where_branch_is(runs: "Runs", db: Session, run: Run, gate: Step) -> None:
    """Note on the Gate that is being answered what it said of the branch, which goes on."""
    if shows_resolutions(gate):
        definition = gate.definition or {}
        gate.definition = {**definition, **_where_branch_is(runs, db, run, definition)}


# What `blockers_steps`, which merges a Child Run's blockers, takes from the Combine step's merging.
How = _How
begin_merging = _begin
merge_children = _merge_children
combined_entry = _combined_entry
