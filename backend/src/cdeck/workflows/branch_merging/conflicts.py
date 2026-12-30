"""An Agent's Attempt at a Combine step's Conflict (ADR-0029, ADR-0038): starting it where a merge
conflicts, and taking what it ends with.

`start_resolving` starts the Attempt that resolves the Conflict just left open. When it ends,
`take_resolution` commits the merge it resolved, `take_questions` leaves the Run Asking what it
asked (after putting the merge back), and `note_moves` says what it did to the Task's own branch,
which only cdeck may move. The `Policy` says what differs between the merges of a Combine step
and those of a Child Run's blockers (ADR-0049).

This module may import `resolutions` and `branch`, and no other Combine module;
`steps` imports it. Leaf functions take the git Protocol and the step or `at` (the step's
`combining`) they act on; those that carry the Run on take the `RunContext` (ADR-0054).
"""

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError, OpenConflict
from cdeck.workflows import delegating, task_text
from cdeck.workflows.branch_merging import branch, resolutions, resolving
from cdeck.workflows.branch_merging.record import (
    CombineMerge,
    Combining,
    combining_of,
    merge_of,
    set_combining,
    set_merge,
)
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, AttemptToStart, RunContext
from cdeck.workflows.run_lookup import agent_of_step, last_attempt
from cdeck.workflows.your_words import your_words

if TYPE_CHECKING:
    from cdeck.workflows.branch_merging.policy import Policy

# Child Tasks of a Combine step: the entry of each, as the step lists it, and what an Agent is told.
_Children = list[tuple[dict[str, Any], resolving.Child]]


def _merge_recorded(merging: CombineMerge) -> resolving.Merge:
    """What a Combine step's Attempt merges, as its `merging` records it: an Agent may ask, and a
    Gate follows what it resolved."""
    return resolving.Merge.of(merging, gate=True, asking=True)


class Told(NamedTuple):
    """What an Agent is told of one merge, and the Tasks of each side as the step lists them."""

    merge: resolving.Merge
    context: resolving.Context
    onto: list[dict[str, Any]]
    merged: list[dict[str, Any]]
    refusal: str | None = None


def told_of_children(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    project: Project,
    merge: dict[str, Any],
    conflict: OpenConflict,
    policy: "Policy",
) -> Told:
    """What the Agent of a Combine step, or of a Child Run's blockers step, is told."""
    at = combining_of(step)
    assert at is not None
    onto, merged = _involved(ctx.git, db, run, at, project.working_dir, conflict, policy.belongs)
    heading, text = policy.tasks(db, run)
    return Told(
        policy.merge_of(merge, at.branch),
        resolving.Context(heading, text, [told for _, told in onto], [told for _, told in merged]),
        [entry for entry, _ in onto],
        [entry for entry, _ in merged],
        policy.refusal(db, step),
    )


def start_resolving(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    agent: dict[str, Any],
    merge: dict[str, Any],
    conflict: OpenConflict,
    tell: Callable[[], Told],
) -> None:
    """Start the Attempt that resolves the Conflict just left open, or fail the step. `tell` is
    asked for what the Agent is told once an Agent is sure to be had.
    """

    assert step.id is not None
    held = combining_of(step)
    assert held is not None
    at = replace(held, waits=False, open=True, asked=False)
    set_combining(step, at)
    if not ctx.has_adapter(key := agent_of_step(run, agent)):
        raise branch.BadCombine("agent_not_available", f"There is no step adapter for {key}.")
    told = tell()
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    last = last_attempt(db, step.id)
    ctx.start_attempt(
        AttemptToStart(
            db,
            run,
            task,
            step,
            agent,
            steps,
            (last.number if last else 0) + 1,
            step.waiting_limits or {},  # those a Retry raised, for each Attempt of it
        ),
        merging=CombineMerge(
            branch=at.branch,
            child_branch=merge["child_branch"],
            entry=merge["entry"],
            conflict=conflict,
            onto=told.onto,
            merged=told.merged,
        ),
        prompt=resolving.prompt(
            told.merge,
            at.worktree,
            conflict.paths,
            told.context,
            told.refusal,
            said=your_words(db, run, step),
        ),
    )


def _involved(
    git: Git,
    db: Session,
    run: Run,
    at: Combining,
    directory: str,
    conflict: OpenConflict,
    belongs: Callable[[Run, Run], bool],
) -> tuple[_Children, _Children]:
    """The Child Tasks the step merged whose work the branch holds already, and those that the
    merge brings, each with the entry the step lists it by and as its Run holds it. One whose Run
    is gone, or that `belongs` says is not the step's, is left out.
    """
    onto: _Children = []
    merged: _Children = []
    try:
        for entry in at.combined:
            child = db.get(Run, entry["run_id"]) if entry["run_id"] is not None else None
            if child is None or not belongs(child, run):
                continue
            told = resolving.Child(task_text.held(db, child), delegating.summary_of(db, child))
            if git.commit_contains(directory, conflict.into, entry["commit"]):
                onto.append((entry, told))
            elif git.commit_contains(directory, conflict.commit, entry["commit"]):
                merged.append((entry, told))
    except GitError as error:
        raise branch.BadCombine("worktree_failed", str(error)) from error
    return onto, merged


def take_resolution(
    ctx: RunContext,
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
    conflict_reason: str,
) -> None:
    """Commit the merge whose Conflict the Attempt says it resolved, after the checks that what it
    left can be taken, or fail the step. The next merge follows when the Run is next looked at.
    `found` is what the checks after the step found, if they were made.
    """
    at, merging = combining_of(step), merge_of(attempt)
    assert at is not None and merging is not None
    conflict = merging.conflict
    merge = _merge_recorded(merging)
    branch_name = merge.onto
    failure: tuple[str, str | None] | None = None
    made, others, shown = "", [], {}
    given = resolving.reasons_given(output)
    if (moved := _moved_by_attempt(ctx.git, at, conflict)) is not None:
        failure = ("branch_moved", moved)
    elif (problem := resolving.problem(output, conflict, at.worktree)) is not None:
        failure = (conflict_reason, problem)
    elif found is not None and (code := found.reason()) is not None:
        failure = (code, None)
        if code == "refs_changed":  # alone: it would have been taken
            set_merge(
                attempt,
                resolutions.keep_resolution(ctx.git, step, attempt, given, found.note()),
            )
    else:
        try:
            made = ctx.git.finish_conflict(
                at.worktree,
                conflict,
                resolving.commit_message(merge.onto, merge.merged, conflict.paths),
            )
            others, shown = resolutions.read_resolution(ctx.git, at, merging, given, made)
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        ctx.fail(run, step, failure[0], branch.joined(failure[1], note))
        return
    attempt.state = "succeeded"
    resolution = resolutions.resolution(merging, conflict, given, made, others, shown)
    branch.note_move(step, branch_name, conflict.into, made)
    # Kept on the Attempt, so that a Retry that finds it on the branch takes it up again.
    set_merge(attempt, replace(merging, resolution=resolution))
    set_combining(
        step,
        replace(
            at,
            left_at=made,
            open=False,
            doing=None,
            asked=False,
            resolved=[*at.resolved, resolution],
        ),
    )


def take_questions(
    ctx: AgentSteps,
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
    merging, held = merge_of(attempt), combining_of(step)
    assert merging is not None and held is not None
    conflict = merging.conflict
    failure: tuple[str, str | None] | None = None
    questions = questions.strip()
    if not held.unmerging:
        if (moved := _moved_by_attempt(ctx.git, held, conflict)) is not None:
            failure = ("branch_moved", moved)
        elif found is not None and (code := found.reason()) is not None:
            failure = (code, None)
            if code == "refs_changed" and questions:  # alone: Accept goes on to the questions
                set_merge(
                    attempt,
                    resolutions.keep_questions(ctx.git, step, attempt, questions, found.note()),
                )
        elif not questions:
            failure = ("combine_conflict", "The Agent asked you, but gave no question.")
        elif not branch.save(ctx, db, run, step, ctx.begin_look(step), unmerging=True):
            return  # a Cancel ended the step, which puts the branch back
    if failure is None:
        at = branch.take_up_unmerging(ctx.git, step)
        try:
            if at.open:
                ctx.git.put_back(at.worktree, conflict.into, at.branch)
        except GitError as error:
            failure = ("worktree_failed", str(error))
    if failure is not None:
        attempt.state, attempt.reason = "failed", failure[0]
        note = found.note() if found is not None else ""
        ctx.fail(run, step, failure[0], branch.joined(failure[1], note))
        return
    attempt.state = "succeeded"
    after = combining_of(step)
    assert after is not None
    set_combining(step, replace(after, open=False, doing=None, asked=True))
    ctx.wait_while_asking(run, step, attempt, questions)


def note_moves(ctx: RunContext, step: Step, attempt: Attempt, note: str) -> str:
    """What the checks after an Attempt of a Combine step noted, with what it did to the Task's own
    branch, which only cdeck may move here, put before it. Another cause that failed the step is
    named as itself, and this is added to it.
    """
    merging, at = merge_of(attempt), combining_of(step)
    if merging is None or at is None:
        return note
    moved = _moved_by_attempt(ctx.git, at, merging.conflict)
    return branch.joined(moved, note) or ""


def _moved_by_attempt(git: Git, at: Combining, conflict: OpenConflict) -> str | None:
    """What the Attempt did to the Task's own branch, which only cdeck may move here, in words;
    None if the branch is where the merge began, and checked out. If it can't be read, the checks
    after the step have said so already, or the commit that follows does.
    """
    branch_name = at.branch
    try:
        tip = git.refs(at.worktree).get(f"refs/heads/{branch_name}")
        checked_out = git.checked_out_branch(at.worktree)
    except GitError:
        return None
    if tip is None:
        return f"The Agent deleted {branch_name}, which was at {conflict.into}."
    if tip != conflict.into:
        return f"The Agent moved {branch_name} to {tip}."
    if checked_out != branch_name:
        return f"The Agent left {checked_out or 'no branch'} checked out in place of {branch_name}."
    return None
