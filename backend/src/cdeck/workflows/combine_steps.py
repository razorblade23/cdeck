"""Combine steps (ADR-0029): merging the branches of the Completed Child Runs onto the Parent
Task's branch.

Free functions that take the `Runs` instance, as in `run_children`.
"""

from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken
from cdeck.board.worktrees import needs_new_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import BranchNotRestored, GitError, MergeConflict, OpenConflict, deleted_by_hand
from cdeck.workflows import admission, delegating, occupancy, resolving, task_text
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
    from cdeck.workflows.runs import _definition, _Look  # here: `runs` imports this module

    definition = _definition(run, step.key)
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
        return False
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
    agent = resolving.agent_definition(definition)
    try:
        if step.combining is not None and step.combining["waits"]:
            # Asked before git is, which has nothing to do while the step waits.
            waiting = admission.waits_for(runs, db, run, task, agent)
            if waiting is not None:
                return _queue(db, run, step, waiting)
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


def _queue(db: Session, run: Run, step: Step, waiting: tuple[WaitingFor, str | None]) -> bool:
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
) -> bool:
    """Note where the branch is before anything is merged, or, for a step that goes on, see to
    it that the branch is as cdeck left it: whoever changed it while the step waited is not to
    lose that. A step that had merged nothing yet begins anew then. Whether the step still runs.
    """
    assert task.worktree_path is not None and task.worktree_branch is not None
    if step.combining is not None:
        # The Worktree may have been made anew since.
        at = step.combining = {**step.combining, "worktree": task.worktree_path}
        if (changed := _changed_by_others(runs, at)) is None:
            return True
        if at["left_at"] != at["start"]:
            _check_worktree_is_clean(runs, task)
            raise _BadCombine("branch_moved", changed)
        step.combining = None
    children = _children_to_combine(runs, db, run, definition, project.working_dir)
    _check_worktree_is_clean(runs, task)
    start = _tip_of(runs, task.worktree_path, task.worktree_branch)
    if start is None:
        raise _BadCombine("worktree_failed", f"There is no branch {task.worktree_branch}.")
    return _save(
        db,
        run,
        step,
        branch=task.worktree_branch,
        worktree=task.worktree_path,
        start=start,
        left_at=start,
        merges=[
            {
                "commit": child.tip,
                "child_branch": child.branch,
                "entry": _combined_entry(child.index, child.run),
            }
            for child in children.to_merge
        ],
        combined=children.combined(),
        left_out=children.left_out,
        waits=False,
        open=False,
        resolved=[],
    )


def _tip_of(runs: "Runs", directory: str, branch: str) -> str | None:
    """Where the branch is. Raises `_BadCombine` if that can't be read."""
    try:
        return runs._git.refs(directory).get(f"refs/heads/{branch}")
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error


def _merge_children(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    agent: dict[str, Any],
    project: Project,
) -> bool:
    """Merge the children that the branch does not hold yet. Whether all are merged: if not, the
    step waits, or an Attempt is at work on a Conflict, or the Run has ended meanwhile, and all of
    that is saved.
    """
    assert step.combining is not None
    worktree, branch = step.combining["worktree"], step.combining["branch"]
    for merge in step.combining["merges"]:
        conflict: OpenConflict | None = None
        try:
            try:
                runs._git.merge_commits(worktree, [merge["commit"]])  # skips one it holds
            except MergeConflict:  # which changed nothing
                waiting = admission.waits_for(runs, db, run, task, agent)
                if waiting is not None:
                    step.combining = {**step.combining, "waits": True}
                    _queue(db, run, step, waiting)
                    return False
                conflict = runs._git.leave_conflict_open(worktree, merge["commit"])
        except BranchNotRestored as error:
            raise _BadCombine("branch_not_restored", str(error)) from error
        except GitError as error:
            raise _BadCombine("worktree_failed", str(error)) from error
        if conflict is not None:
            _start_resolving(runs, db, run, step, task, agent, project, merge, conflict)
            db.commit()
            runs._do_what_is_due()
            return False
        try:
            tip = _tip_of(runs, worktree, branch)
        except _BadCombine:
            # It may hold the merge by now, so nothing may take it to be where it was.
            step.combining = {**step.combining, "left_at": None}
            raise
        if tip != step.combining["left_at"] and not _save(db, run, step, left_at=tip):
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
) -> None:
    """Start the Attempt that resolves the Conflict just left open, or fail the step."""
    from cdeck.workflows.runs import _agent_of_step, last_attempt  # here: `runs` imports this

    assert step.id is not None and step.combining is not None
    at = step.combining = {**step.combining, "waits": False, "open": True}
    if (key := _agent_of_step(run, agent)) not in runs._adapters:
        raise _BadCombine("agent_not_available", f"There is no step adapter for {key}.")
    onto, merged = _children_involved(runs, db, run, at, project.working_dir, conflict)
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
        {},
        merging={
            "branch": at["branch"],
            "child_branch": merge["child_branch"],
            "entry": merge["entry"],
            "conflict": asdict(conflict),
            "onto": [entry for entry, _ in onto],
            "merged": [entry for entry, _ in merged],
        },
        prompt=resolving.prompt(
            at["worktree"],
            at["branch"],
            merge["child_branch"],
            conflict.paths,
            task_text.held(run),
            [told for _, told in onto],
            [told for _, told in merged],
        ),
    )


def _children_involved(
    runs: "Runs",
    db: Session,
    run: Run,
    at: dict[str, Any],
    directory: str,
    conflict: OpenConflict,
) -> tuple["_Children", "_Children"]:
    """The combined Child Tasks whose work the branch holds already, and those that the merge
    brings, each with the entry the step lists it by and as its Run holds it. One whose Run is
    gone is left out.
    """
    onto: _Children = []
    merged: _Children = []
    try:
        for entry in at["combined"]:
            child = db.get(Run, entry["run_id"]) if entry["run_id"] is not None else None
            if child is None or child.parent_run_id != run.id:
                continue
            told = resolving.Child(task_text.held(child), delegating._summary_of(db, child))
            if runs._git.commit_contains(directory, conflict.into, entry["commit"]):
                onto.append((entry, told))
            elif runs._git.commit_contains(directory, conflict.commit, entry["commit"]):
                merged.append((entry, told))
    except GitError as error:
        raise _BadCombine("worktree_failed", str(error)) from error
    return onto, merged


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
    branch, child_branch = merging["branch"], merging["child_branch"]
    failure: tuple[str, str | None] | None = None
    made, others, shown = "", [], {}
    given = resolving.reasons_given(output)
    if (moved := _moved_by_attempt(runs, at, conflict)) is not None:
        failure = ("branch_moved", moved)
    elif (problem := resolving.problem(output, conflict, at["worktree"])) is not None:
        failure = ("combine_conflict", problem)
    elif found is not None and (code := found.reason()) is not None:
        failure = (code, None)
    else:
        try:
            made = runs._git.finish_conflict(
                at["worktree"],
                conflict,
                resolving.commit_message(branch, child_branch, conflict.paths),
            )
            changed = runs._git.changed_files(at["worktree"], conflict.tree, made)
            others = [path for path in changed if path not in conflict.paths]
            # Read now, while git is sure to have all that they are read from.
            git, worktree = runs._git, at["worktree"]
            shown = resolving.shown(
                merging,
                given,
                git.differences(worktree, conflict.into, made, conflict.paths),
                git.differences(worktree, conflict.commit, made, conflict.paths),
                git.differences(worktree, conflict.tree, made, others),
            )
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        runs._fail_step(run, step, failure[0], _joined(failure[1], note))
        return
    attempt.state = "succeeded"
    resolution = {
        **merging["entry"],
        "child_branch": child_branch,
        "branch": branch,
        "files": conflict.paths,
        "other_files": others,
        "merge_commit": made,
        "reasons": {path: given[path] for path in conflict.paths},
        "shown": shown,
    }
    step.combining = {
        **at,
        "left_at": made,
        "open": False,
        "resolved": [*at["resolved"], resolution],
    }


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


def _finish(runs: "Runs", db: Session, run: Run, step: Step, task: Task) -> None:
    """Carry the Run on after the last merge, or hold it At the Gate cdeck adds where an Agent
    resolved something. Till its `go` the step has no result, so nothing can read one.
    """
    at = step.combining
    assert at is not None and run.id is not None
    step.clear_waiting()
    if not at["resolved"]:
        _succeed(runs, db, run, step, task, at["left_at"])
        return
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    key = f"{resolving.GATE_PREFIX}{step.key}"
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
    return step.key.startswith(resolving.GATE_PREFIX) and "resolutions" in (step.definition or {})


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


def _put_back(runs: "Runs", step: Step) -> _PutBack:
    """Put the branch of the Combine step back to before its first merge, with which the step is
    through. Only if branch and files are just as cdeck left them, or as the Attempt at work on
    them did: no one else can change them while it runs. Otherwise they are left alone.
    """
    at = step.combining
    assert at is not None
    step.combining = None
    branch, start = at["branch"], at["start"]
    if not at["open"] and at["left_at"] == start:
        return _PutBack("back", "")  # nothing was merged
    changed = _not_checked_out(runs, at) if at["open"] else _changed_by_others(runs, at)
    if changed is not None:
        said = f"cdeck left {branch} and its files alone. It was at {start} before the step."
        return _PutBack("left", f"{changed} {said}")
    try:
        runs._git.put_back(at["worktree"], start, branch)
    except GitError as error:
        return _PutBack("failed", str(error))
    return _PutBack("back", f"{branch} is back at {start}, as it was before the step.")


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
    a Cancel of the Run is to put its branch back. An Agent that is at work holds the files.
    """
    if runs._running_attempt(db, run_id) is not None:
        return None
    return db.exec(
        select(Step).where(Step.run_id == run_id, col(Step.combining).is_not(None))
    ).first()


def put_back_cancelled(runs: "Runs", step: Step) -> None:
    """Put the branch of a Combine step back as its Run was Cancelled, at its Gate or between two
    merges, and say what became of it on the step.
    """
    back = _put_back(runs, step)
    if back.state != "back":
        step.failure_message = back.said
    if back.state == "failed":
        step.failure_reason = "branch_not_restored"


def _joined(message: str | None, note: str) -> str | None:
    return " ".join(part for part in (message, note) if part) or None
