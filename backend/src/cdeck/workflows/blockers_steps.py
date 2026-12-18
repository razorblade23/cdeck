"""The step cdeck adds to a Child Run whose blockers' branches clash (ADR-0049): `cdeck:blockers`,
labelled "Merging blockers", where an Agent resolves, without asking and with no Gate, the Conflicts
met merging them into the Worktree. It exists only for a Run that holds a `resolve` of its Delegate
step (`stacking.blocker_resolve`), and only once there was a Conflict.

It is recorded in the Run only, as the Gate of a Combine step is, and put just before the first
step that changes files. The merges, the Attempts that resolve them and the put-back of the branch
are the Combine step's own (`combine_steps`): this module says what is merged, what the Agent is
told, and what becomes of the Run after.
"""

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.git import GitError, OpenConflict
from cdeck.workflows import (
    admission,
    checks,
    combine_steps,
    delegating,
    resolving,
    run_blockers,
    stacking,
    task_text,
)
from cdeck.workflows.models import Attempt, Run, Step

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs

KEY = "cdeck:blockers"
LABEL = "Merging blockers"
TYPE = "blockers"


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
    runs: "Runs", db: Session, run: Run, task: Task, step: Step, error: stacking.StackingFailed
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
        or runs._attempts_of(db, step.id)
    ):
        runs._fail_step(run, step, error.reason, error.message)
        return False
    if protected:
        merge = resolving.Merge(task.worktree_branch or "", error.merged or "", False, False)
        runs._fail_step(
            run, step, "blockers_conflict", resolving.protected_message(merge, protected)
        )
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


def carry_out(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Carry the step on from wherever it has got to, as a Combine step with an Agent is: merge the
    blockers one by one, start an Attempt where one conflicts once it is the step's turn, and once
    all are merged set the Run's `base` after them and go on, with no Gate. Whether anything
    changed.
    """
    found = combine_steps.look_at(runs, db, run, step)
    if found is None:
        return False
    project, waiting, failure = found
    if waiting is not None:
        if (run.state, step.waiting_for) == ("queued", waiting):
            db.rollback()
            return False
        run.state, step.waiting_for, step.waiting_reset = "queued", waiting, None
    elif failure is not None:
        step.clear_waiting()
        runs._fail_step(run, step, *failure)
    else:
        return _carry_out(runs, db, run, step, project)
    db.commit()
    runs._do_what_is_due()
    return True


def _carry_out(runs: "Runs", db: Session, run: Run, step: Step, project: Any) -> bool:
    task = get_task(db, run.task_id)
    agent = agent_definition(run)
    how = combine_steps.How("blockers_conflict", _merge_of, _start_resolving)
    try:
        if step.combining is not None and step.combining["waits"]:
            waiting = admission.waits_for(runs, db, run, task, agent)
            if waiting is not None:
                return combine_steps.queue(db, run, step, waiting)
        if not combine_steps.begin_merging(
            runs, db, run, step, task, {}, project, plan=lambda: _plan(runs, db, run, task)
        ):
            return True
        if not combine_steps.merge_children(runs, db, run, step, task, agent, project, how):
            return True
        _finish(runs, db, run, step, task)
    except combine_steps.BadCombine as error:
        step.clear_waiting()
        runs._fail_step(run, step, error.reason, str(error))
    except stacking.StackingFailed as error:
        step.clear_waiting()
        runs._fail_step(run, step, error.reason, error.message)
    db.commit()
    runs._do_what_is_due()
    return True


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


def _plan(
    runs: "Runs", db: Session, run: Run, task: Task
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """What the step merges, as a Combine step's `merges`, `combined` and `left_out`: every blocker
    that is not the Worktree's start, in order. The first holds its own commit already, which the
    merge skips; all are checked to be held.
    """
    directory = _directory(db, task)
    merges, combined = [], []
    for index, blocker, branch in _blockers(db, run):
        commit = blocker.end_commit
        assert commit is not None
        stacking.check_held(
            runs._git, directory, stacking.BlockerTip(branch, commit, _name(blocker))
        )
        entry = combine_steps.combined_entry(index, blocker, commit)
        combined.append(entry)
        merges.append({"commit": commit, "child_branch": branch or commit, "entry": entry})
    return merges, combined, []


def _directory(db: Session, task: Task) -> str:
    from cdeck.board.projects import get_project

    return get_project(db, task.project_id).working_dir


def _name(blocker: Run) -> str:
    return (
        f"T-{blocker.task_id}" if blocker.issue_number is None else f"Issue #{blocker.issue_number}"
    )


def _merge_of(merge: dict[str, Any], branch: str) -> resolving.Merge:
    """A blocker's branch merged onto the Child Run's: no Gate follows, and the Agent can't ask."""
    return resolving.Merge(branch, merge["child_branch"], gate=False, asking=False)


def _start_resolving(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    agent: dict[str, Any],
    project: Any,
    merge: dict[str, Any],
    conflict: OpenConflict,
) -> None:
    """Start the Attempt that resolves the Conflict just left open, or fail the step."""
    from cdeck.workflows.runs import _agent_of_step, last_attempt  # here: `runs` imports this

    assert step.id is not None and step.combining is not None
    at = step.combining = {**step.combining, "waits": False, "open": True, "asked": False}
    if (key := _agent_of_step(run, agent)) not in runs._adapters:
        raise combine_steps.BadCombine(
            "agent_not_available", f"There is no step adapter for {key}."
        )
    onto, merged = _involved(runs, db, at, project.working_dir, conflict)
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
        step.waiting_limits or {},
        merging={
            "branch": at["branch"],
            "child_branch": merge["child_branch"],
            "entry": merge["entry"],
            "conflict": asdict(conflict),
            "onto": [entry for entry, _ in onto],
            "merged": [entry for entry, _ in merged],
        },
        prompt=resolving.prompt(
            _merge_of(merge, at["branch"]),
            at["worktree"],
            conflict.paths,
            resolving.Context(
                _tasks_text(db, run), [told for _, told in onto], [told for _, told in merged]
            ),
        ),
    )


def _tasks_text(db: Session, run: Run) -> str:
    """The Parent Task's text and the Child Task's, as their Runs hold them."""
    parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
    child = f"# The Child Task\n\n{task_text.held(run)}"
    return f"{task_text.held(parent)}\n\n{child}" if parent is not None else child


def _involved(
    runs: "Runs", db: Session, at: dict[str, Any], directory: str, conflict: OpenConflict
) -> tuple[
    list[tuple[dict[str, Any], resolving.Child]], list[tuple[dict[str, Any], resolving.Child]]
]:
    """The blockers whose work the branch holds already, and those the merge brings, each with its
    entry and its Run's text and summary. One whose Run is gone is left out.
    """
    onto: list[tuple[dict[str, Any], resolving.Child]] = []
    merged: list[tuple[dict[str, Any], resolving.Child]] = []
    try:
        for entry in at["combined"]:
            blocker = db.get(Run, entry["run_id"]) if entry["run_id"] is not None else None
            if blocker is None:
                continue
            told = resolving.Child(task_text.held(blocker), delegating._summary_of(db, blocker))
            if runs._git.commit_contains(directory, conflict.into, entry["commit"]):
                onto.append((entry, told))
            elif runs._git.commit_contains(directory, conflict.commit, entry["commit"]):
                merged.append((entry, told))
    except GitError as error:
        raise combine_steps.BadCombine("worktree_failed", str(error)) from error
    return onto, merged


def _finish(runs: "Runs", db: Session, run: Run, step: Step, task: Task) -> None:
    """The last merge is made: the Run's work begins after it, so that neither the merges nor what
    the Agent resolved count as the Run's. No Gate: the steps after this one, and the checks of the
    Merge step, are what verify it.
    """
    at = step.combining
    assert at is not None
    step.clear_waiting()
    run.base = at["left_at"]
    if not runs._attempts_of(db, step.id):  # nothing conflicted: no step to show
        db.delete(step)
        db.flush()
        run.state = "running"
        runs._begin_next(db, run, task)
        return
    step.output = {
        "branch": at["branch"],
        "tip": at["left_at"],
        "resolved": [resolving.result_entry(resolution) for resolution in at["resolved"]],
    }
    step.combining = None
    step.state, step.finished_at = "succeeded", utcnow()
    run.state = "running"
    runs._begin_next(db, run, task)


def resolutions_of(db: Session, step: Step) -> dict[str, Any] | None:
    """What the Run page shows of the Conflicts the step's Agent resolved, in the shape the Gate of
    a Combine step shows them: None for any other Step, or one with no Resolution.
    """
    if step.type != TYPE:
        return None
    attempts = db.exec(
        select(Attempt).where(Attempt.step_id == step.id).order_by(col(Attempt.number))
    )
    found = [
        resolution
        for attempt in attempts
        if (resolution := (attempt.merging or {}).get("resolution")) is not None
    ]
    shown = [
        {"merge_commit": resolution["merge_commit"], **resolution["shown"]}
        for resolution in found
        if "shown" in resolution
    ]
    if not shown:
        return None
    return {"resolutions": shown, "left_at": shown[-1]["merge_commit"], "tip": None, "moved": None}
