"""A Resolution's record, and keeping and rebuilding it for Retry and Accept at the Combine step's
Gate (ADR-0038, ADR-0029).

A Conflict an Agent resolves is committed as a merge, and what is known of it is a Resolution: the
files it covers, the reasons given, what the Gate shows. This module holds how that is read and
recorded (`read_resolution`, `resolution`, `resolutions_held`), how an Attempt that failed only
because other refs changed keeps what it resolved, or what it asked, in a file of its record
(`keep_resolution`, `keep_questions`, `kept_questions`, `pack_of`, `has_kept`), and how Accept
offers (`accept_note`, `check_accept`, `rebuild_refusal`) and carries out (`begin_accept`,
`rebuild`) the putting of that back onto the branch once it has been put back. It imports
`branch` only, so that the modules that merge, and that show the Gate, can build on it.

Leaf functions take the git Protocol and the step or `at` (the step's `combining`) they act on;
those that carry the Run on take the `RunContext` (ADR-0054).
"""

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.worktrees import needs_new_worktree
from cdeck.git import Git, GitError, OpenConflict
from cdeck.workflows.branch_merging import branch, resolving
from cdeck.workflows.branch_merging.record import (
    MERGING_STEP_TYPES,
    ROUNDS_STEP_TYPES,
    CombineMerge,
    Combining,
    Kept,
    combining_of,
    merge_of,
    resolution_of,
    set_combining,
    set_merge,
)
from cdeck.workflows.models import MERGE_STEP_TYPE, Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, Look, RunContext
from cdeck.workflows.run_lookup import last_attempt

logger = logging.getLogger(__name__)


def resolutions_held(
    ctx: AgentSteps, db: Session, run: Run, step: Step, worktree: str, tip: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """The Resolutions of earlier tries of the step that the branch holds, which a put-back was not
    allowed to drop, and the merge commits of all that a Gate of this Run has shown.
    """
    kept: list[dict[str, Any]] = []
    try:
        for attempt in sorted(ctx.attempts_of(db, step.id), key=lambda a: a.number):
            resolution = resolution_of(attempt)
            if (
                resolution is not None
                and resolution not in kept  # an Accept may have it on two Attempts
                and ctx.git.commit_contains(worktree, tip, resolution["merge_commit"])
            ):
                kept.append(resolution)
    except GitError as error:
        raise branch.BadCombine("worktree_failed", str(error)) from error
    seen = [
        commit
        for gate in db.exec(select(Step).where(Step.run_id == run.id, Step.type == "gate"))
        if (gate.definition or {}).get("combine") == step.key
        for commit in (gate.definition or {}).get("shown", [])
    ]
    return kept, seen


def read_resolution(
    git: Git, at: Combining, merging: CombineMerge, given: dict[str, str], made: str
) -> tuple[list[str], dict[str, Any]]:
    """The files the merge commit changed beside those in Conflict, and what the Gate shows of it.
    Read while git is sure to have all that they are read from. Raises GitError.
    """
    conflict, worktree = merging.conflict, at.worktree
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


def resolution(
    merging: CombineMerge,
    conflict: OpenConflict,
    given: dict[str, str],
    made: str,
    others: list[str],
    shown: dict[str, Any],
) -> dict[str, Any]:
    """A Resolution as the step lists it."""
    return {
        **merging.entry,
        "child_branch": merging.child_branch,
        "branch": merging.branch,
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
    merge = merge_of(attempt) if attempt is not None else None
    return merge is not None and merge.kept is not None


def keep_resolution(
    git: Git, step: Step, attempt: Attempt, given: dict[str, str], note: str
) -> CombineMerge:
    """The `merging` of an Attempt that failed only because other branches or tags changed, with
    what Accept needs to carry the step on from there once the branch has been put back: the step's
    `combining` as it is to be then (`at`), the `resolution` and the `note` on what had changed. The
    commits, those of the step's earlier Resolutions among them, go into a file of the Attempt's
    record, as git may drop them. If git can't write it, `merging` is as it was, and Accept is not
    offered.
    """
    at, merging = combining_of(step), merge_of(attempt)
    assert at is not None and merging is not None
    conflict = merging.conflict
    try:
        made = git.keep_resolution(
            at.worktree,
            conflict,
            resolving.commit_message(merging.branch, merging.child_branch, conflict.paths),
            at.put_back_target,
            str(pack_of(attempt)),
        )
        others, shown = read_resolution(git, at, merging, given, made)
    except GitError:
        logger.exception("Could not keep what Attempt %s resolved", attempt.id)
        return merging
    record = resolution(merging, conflict, given, made, others, shown)
    after = replace(at, left_at=at.put_back_target, open=False, doing=None, rebuild=made)
    return replace(merging, kept=Kept(after, note, resolution=record))


def kept_questions(attempt: Attempt) -> str | None:
    """What the Attempt asked, if Accept is to leave the Run Asking."""
    merge = merge_of(attempt)
    return merge.kept.questions if merge is not None and merge.kept is not None else None


def keep_questions(
    git: Git, step: Step, attempt: Attempt, questions: str, note: str
) -> CombineMerge:
    """As `keep_resolution`, for an Attempt that asked: what is kept are the commits of the step's
    earlier Resolutions, up to where the merge that asked began, and Accept leaves the Run Asking
    with the branch there. If git can't write them, `merging` is as it was.
    """
    at, merging = combining_of(step), merge_of(attempt)
    assert at is not None and merging is not None
    conflict = merging.conflict
    try:
        git.keep_commits(at.worktree, conflict.into, at.put_back_target, str(pack_of(attempt)))
    except GitError:
        logger.exception("Could not keep what Attempt %s had resolved before it asked", attempt.id)
        return merging
    after = replace(at, left_at=at.put_back_target, open=False, doing=None, rebuild=conflict.into)
    return replace(merging, kept=Kept(after, note, questions=questions))


def accept_note(step: Step, last: Attempt | None) -> str | None:
    """What Accepting the failed Combine step does, for the Run page to show with the offer; None
    for any other Step or where Accept is not offered.
    """
    if step.state != "failed" or not has_kept(last):
        return None
    if step.type in ROUNDS_STEP_TYPES:
        then = (
            "goes on to the merge" if step.type == MERGE_STEP_TYPE else "looks for a Conflict again"
        )
        return (
            "Accepting puts what the Agent resolved back onto the branch, then runs the Verify "
            f"commands, if there are any, and {then}."
        )
    if step.type not in MERGING_STEP_TYPES:
        return None
    after = "the Gate" if step.type == "combine" else "the Run"
    return (
        "Accepting puts what the Agent resolved back onto the branch, then goes on to the merges "
        f"that are left and {after}."
    )


def check_accept(ctx: RunContext, db: Session, task: Task, last: Attempt | None) -> None:
    """Refuse an Accept of the failed Combine step whose last Attempt this is, if what the Attempt
    resolved can't be put back onto the branch. Nothing is changed.
    """
    assert last is not None and merge_of(last) is not None
    project = get_project(db, task.project_id)
    if (refused := rebuild_refusal(ctx.git, task, project, last)) is not None:
        raise RuleViolation(*refused)


def begin_accept(step: Step, task: Task, last: Attempt | None) -> None:
    """Not over with an Accept: what the step's Agent resolved is put back onto the branch, whose
    merges went when it failed, before the merges that are left and the Gate. That is carried out
    when the Run is next looked at, as every merge is.
    """
    merge = merge_of(last) if last is not None else None
    assert merge is not None and merge.kept is not None
    at = merge.kept.at
    set_combining(step, replace(at, worktree=task.worktree_path or at.worktree))
    step.state, step.finished_at = "running", None
    step.started_at = utcnow()  # a look begun before is stale now


def rebuild_refusal(
    git: Git, task: Task, project: Project, attempt: Attempt
) -> tuple[str, str] | None:
    """Why what the Attempt resolved can't be put back onto the branch, as a code and in words;
    None if it can: the branch is where it was put back to, and checked out, with its files clean.
    A Worktree that is gone holds nothing to lose, and is made anew.
    """
    merge = merge_of(attempt)
    assert merge is not None and merge.kept is not None
    at = merge.kept.at
    branch_name = at.branch
    if not project.parallel_sessions:
        return "parallel_sessions_off", "Parallel Sessions are off in this Project."
    if task.worktree_branch != branch_name:
        return "changed_since", f"The Task's branch is not {branch_name} any more."
    try:
        if needs_new_worktree(project, task):
            tip = git.refs(project.working_dir).get(f"refs/heads/{branch_name}")
            if tip != at.left_at:
                return (
                    "changed_since",
                    f"{branch_name} is at {tip or 'no commit'}, where cdeck had left it at "
                    f"{at.left_at}.",
                )
        else:
            assert task.worktree_path is not None
            if changed := branch.changed_by_others(git, replace(at, worktree=task.worktree_path)):
                return "changed_since", changed
    except GitError as error:
        return "git_unavailable", str(error)
    if not pack_of(attempt).is_file():
        return "resolution_gone", "What the Agent resolved is not in the Attempt's record."
    return None


def _lost_rebuild(db: Session, step: Step, why: str) -> branch.BadCombine:
    """What the step fails with where what the Agent resolved can't be put back onto the branch:
    the reason it had failed for, so that Accept is still offered.
    """
    attempt = last_attempt_of(db, step)
    merge = merge_of(attempt) if attempt is not None else None
    assert merge is not None and merge.kept is not None
    note, branch_name = merge.kept.note, merge.branch
    return branch.BadCombine(
        "refs_changed",
        f"{note} What the Agent resolved could not be put back onto {branch_name}: {why}",
    )


def last_attempt_of(db: Session, step: Step) -> Attempt | None:

    assert step.id is not None
    return last_attempt(db, step.id)


def rebuild(ctx: AgentSteps, db: Session, run: Run, step: Step, look: Look) -> bool:
    """Put what the Agent resolved, which the user Accepted, back onto the branch, and have the
    step be where it would have been had the check passed. Whether the step still runs. Raises
    `BadCombine`, for the reason the step had failed for, so that Accept is still offered.

    That it has begun is saved first, with the Resolution on its Attempt, so that one that gets
    onto the branch has its Gate whatever happens next. If cdeck stops half way, it is begun again:
    the files are cdeck's own then, and only a branch that someone moved meanwhile is left alone.
    """
    at = combining_of(step)
    attempt = last_attempt_of(db, step)
    assert at is not None and attempt is not None
    merge = merge_of(attempt)
    assert merge is not None and merge.kept is not None
    if not at.open:
        if (changed := branch.changed_by_others(ctx.git, at)) is not None:
            raise _lost_rebuild(db, step, changed)
        kept = merge.kept
        if kept.resolution is not None:
            resolution = kept.resolution
            set_merge(attempt, replace(merge, resolution=resolution))
            begun: dict[str, Any] = {"resolved": [*at.resolved, resolution]}
        else:
            begun = {}
        if not branch.save(ctx, db, run, step, look, open=True, **begun):
            return False
    at = combining_of(step)
    assert at is not None and at.rebuild is not None
    branch_name, start, made = at.branch, at.put_back_target, at.rebuild
    if (changed := branch.moved_in_rebuild(ctx.git, at)) is not None:
        raise _lost_rebuild(db, step, changed)
    try:
        if branch.tip_of(ctx.git, at.worktree, branch_name) != made:
            ctx.git.restore_resolution(at.worktree, made, str(pack_of(attempt)))
    except (GitError, branch.BadCombine) as error:
        raise _lost_rebuild(db, step, str(error)) from error
    branch.note_move(step, branch_name, start, made)
    attempt.state, attempt.reason = "succeeded", None
    questions = kept_questions(attempt)
    merge = merge_of(attempt)
    assert merge is not None
    set_merge(attempt, replace(merge, kept=None))
    step.accepted = True
    if questions is None:
        return branch.save(ctx, db, run, step, look, left_at=made, open=False, rebuild=None)
    # What the Agent asked, as take_questions leaves the Run: Asking, the branch just before the
    # merge that asked.
    set_combining(step, replace(at, left_at=made, open=False, rebuild=None, doing=None, asked=True))
    ctx.wait_while_asking(run, step, attempt, questions)
    ctx.commit(db)
    return False
