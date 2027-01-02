"""Where cdeck left the Task's branch as a Combine step merged onto it, and putting it back
(ADR-0038, ADR-0029).

A Combine step moves the Task's branch, so it saves where it has got to (`combining`), records each
move cdeck made (`branch_moves`), and on failure, Cancel or restart puts the branch back, unless
someone else changed it, which is never undone. This module holds that: the saving, the checks
that tell cdeck's own moves from another's, the recovery of a step that stopped half way, the
put-back and the hooks that call it. It imports no other Combine module, so that the module that
merges, and the one that resolves Conflicts, can build on it.

Leaf functions take the git Protocol and the step or `at` (the step's `combining`) they act on;
those that need more of `Runs`, such as to fail a step, take the `RunContext` (ADR-0054).
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.models import Task, as_utc, utcnow
from cdeck.git import Git, GitError, deleted_by_hand
from cdeck.workflows import occupancy
from cdeck.workflows.branch_merging import resolving
from cdeck.workflows.branch_merging.record import (
    ROUNDS_STEP_TYPES,
    Combining,
    combining_of,
    set_combining,
)
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import AgentSteps, Look, RunContext


class BadCombine(Exception):
    """A Combine step can't merge: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def tip_of(git: Git, directory: str, branch: str) -> str | None:
    """Where the branch is. Raises `BadCombine` if that can't be read."""
    try:
        return git.refs(directory).get(f"refs/heads/{branch}")
    except GitError as error:
        raise BadCombine("worktree_failed", str(error)) from error


def joined(message: str | None, note: str) -> str | None:
    return " ".join(part for part in (message, note) if part) or None


# --- saving progress ----------------------------------------------------------------------------


def save(ctx: RunContext, db: Session, run: Run, step: Step, look: Look, **changes: Any) -> bool:
    """Save where the step has got to, at once, so that it is known whatever happens next, and
    lock other changes out again. Whether the step still runs: False if a Cancel ended it or a
    Retry began it again since `look`, which is then dropped, with nothing written.
    """
    current = combining_of(step)
    set_combining(step, Combining(**changes) if current is None else replace(current, **changes))
    ctx.commit(db)
    return ctx.relock(db, run, step, look)


# --- the moves cdeck made, and tolerating them ---------------------------------------------------


def note_move(
    step: Step, branch: str, old: str | None, new: str | None, floor: str | None = None
) -> None:
    """Record that cdeck moved the branch, for the checks after other Tasks' steps (ADR-0038). The
    `floor` is the last commit of the user's that the commit holds, which a step that finds the
    branch there again needs to tell it from a commit of the user's: the step's own where not told.
    """
    floor = floor or (at.floor if (at := combining_of(step)) is not None else None)
    move = {"branch": branch, "old": old, "new": new, "at": utcnow().isoformat(), "floor": floor}
    step.branch_moves = [*(step.branch_moves or []), move]


def tolerates_own_moves(
    db: Session,
    project_id: int,
    branch: str,
    old: str,
    new: str,
    since: datetime,
    passes: Callable[[str, str], bool],
) -> bool:
    """Whether the branch of another Task, which went from `old` to `new` while a step of this Task
    ran since `since`, was moved by cdeck's Combine steps (ADR-0038), put-backs included, and
    otherwise only in ways that `passes(old, new)` lets through: it is asked of each move between
    and after cdeck's. False if cdeck made no move of it then.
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
        return False
    at: str | None = old
    # The last one is no move of cdeck's: it has the way from cdeck's last to `new` judged too.
    for move in [*moves, {"old": new, "new": new}]:
        reached = move["old"]
        if at != reached and (at is None or reached is None or not passes(at, reached)):
            return False
        at = move["new"]
    return True


# --- restart recovery ---------------------------------------------------------------------------


def settle_doing(git: Git, step: Step, at: Combining) -> Combining:
    """Where cdeck stopped between asking git for a merge and recording what it made: end the
    merge if it was left open, and if the branch holds what that merge made, take that as where
    cdeck left it. A commit of the user's on top of it then still counts as the user's, and a
    branch that holds no such merge is the user's own change.
    """
    worktree, branch = at.worktree, at.branch
    made = None
    try:
        git.abort_merge(worktree, at.doing)
        tip = git.refs(worktree).get(f"refs/heads/{branch}")
        if tip is not None and at.left_at is not None and tip != at.left_at:
            made = git.merge_made(worktree, tip, at.left_at, at.doing)
    except GitError as error:
        raise BadCombine("worktree_failed", str(error)) from error
    changes: dict[str, Any] = {"doing": None}
    if made is not None:
        note_move(step, branch, at.left_at, made)
        changes["left_at"] = made
    after = replace(at, **changes)
    set_combining(step, after)
    return after


def take_up_unmerging(git: Git, step: Step) -> Combining:
    """See whether the merge of an Attempt that asked is still to be undone: not so once the
    branch is elsewhere, as by a commit of the user's made after cdeck stopped, or the Worktree is
    gone. The Attempt has ended, so nothing there is its doing then. Raises GitError if that can't
    be told.
    """
    at = combining_of(step)
    assert at is not None
    still_open = not deleted_by_hand(at.worktree) and (
        git.refs(at.worktree).get(f"refs/heads/{at.branch}") == at.left_at
    )
    after = replace(at, unmerging=False, open=still_open)
    set_combining(step, after)
    return after


# --- the branch checks --------------------------------------------------------------------------


def changed_by_others(git: Git, at: Combining) -> str | None:
    """How the branch or the files of a Combine step with no Attempt at work differ from how
    cdeck left them, in words; None if they don't.
    """
    branch, worktree = at.branch, at.worktree
    if (elsewhere := not_checked_out(git, at)) is not None:
        return elsewhere
    try:
        tip = git.refs(worktree).get(f"refs/heads/{branch}")
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip is None:
        return f"There is no branch {branch} any more."
    if at.left_at is None:
        return f"{branch} is at {tip}, and cdeck could not read where its merge had left it."
    if tip != at.left_at:
        return f"{branch} is at {tip}, where cdeck had left it at {at.left_at}."
    unfinished = git.unfinished_work(worktree)
    return f"The Worktree of {branch}: {unfinished}" if unfinished is not None else None


def moved_off(git: Git, at: Combining) -> str | None:
    """How the branch differs from where cdeck left it, whatever its files hold; None if not."""
    try:
        tip = _tip_of_branch(git, at)
    except GitError as error:
        return f"The state of {at.branch} can't be checked: {error}"
    if tip == at.left_at:
        return None
    return f"{at.branch} is at {tip or 'no commit'}, where cdeck had left it at {at.left_at}."


def files_changed(git: Git, at: Combining) -> str | None:
    """Why the files may hold work of the user's, where they were noted as cdeck left them
    (`left_files`) and are not so any more; None if they are, or were not noted.
    """
    if at.left_files is None:
        return None
    try:
        if git.files_tree(at.worktree) == at.left_files:
            return None
    except GitError as error:
        return f"The state of {at.branch} can't be checked: {error}"
    return f"The files of the Worktree of {at.branch} changed since cdeck's last work there."


def not_checked_out(git: Git, at: Combining) -> str | None:
    """Why the Worktree is not on the branch, so that putting it back would reset another one,
    or None if it is.
    """
    if not Path(at.worktree).is_dir():
        return f"The Worktree of {at.branch} was removed."
    try:
        checked_out = git.checked_out_branch(at.worktree)
    except GitError as error:
        return f"The state of {at.branch} can't be checked: {error}"
    if checked_out == at.branch:
        return None
    return f"The Worktree of {at.branch} has {checked_out or 'no branch'} checked out."


def only_added_to(git: Git, at: Combining) -> bool:
    """Whether the branch of a step with no Attempt at work holds all that cdeck left on it, with
    commits of the user's on top, and is checked out in its Worktree: a branch moved any other way
    is not the user committing, and fails the step.
    """
    try:
        tip = _tip_of_branch(git, at)
        return (
            tip is not None
            and at.left_at is not None
            and not_checked_out(git, at) is None
            and git.commit_contains(at.worktree, tip, at.left_at)
        )
    except GitError:
        return False


def is_back(git: Git, at: Combining) -> bool:
    """Whether the branch is at the commit it began at, checked out and with its files clean: where
    a put-back leaves it, which may be done already if cdeck stopped as it did it.
    """
    try:
        return (
            _tip_of_branch(git, at) == at.put_back_target
            and not_checked_out(git, at) is None
            and git.unfinished_work(at.worktree) is None
        )
    except (GitError, BadCombine):
        return False


def moved_in_rebuild(git: Git, at: Combining) -> str | None:
    """Why the branch is not where cdeck alone has it as it puts back what was Accepted, in words;
    None if it is: checked out, and at the commit it was put back to or the one it is moved to.
    """
    if (elsewhere := not_checked_out(git, at)) is not None:
        return elsewhere
    branch, expected = at.branch, (at.put_back_target, at.rebuild)
    try:
        tip = _tip_of_branch(git, at)
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip in expected:
        return None
    return f"{branch} is at {tip or 'no commit'}, where cdeck had left it at {expected[0]}."


def _tip_of_branch(git: Git, at: Combining) -> str | None:
    return git.refs(at.worktree).get(f"refs/heads/{at.branch}")


# --- the floor ------------------------------------------------------------------------------------


def floor_at(git: Git, step: Step, tip: str) -> str | None:
    """The last commit of the user's on the branch of a step that begins anew from `tip`, None if
    it holds none since the step began. A tip that is a merge of cdeck's own, to which the user
    took the branch back, is not theirs.
    """
    at = combining_of(step)
    assert at is not None
    if tip == at.start:
        return None
    made = [move for move in step.branch_moves or [] if move["new"] == tip]
    if not made:
        return tip
    floor = made[-1].get("floor")
    try:
        kept = floor and git.commit_contains(at.worktree, tip, floor)
    except GitError as error:
        raise BadCombine("worktree_failed", str(error)) from error
    return floor if kept else None


# --- putting the branch back --------------------------------------------------------------------


class _PutBack(NamedTuple):
    """What became of the branch of a Combine step that ended without its merges: `back` as it was
    before the step, `left` alone, as someone else changed it, or `failed` to be put back. `said` is
    that in words, empty where there was nothing to put back.
    """

    state: Literal["back", "left", "failed"]
    said: str


def _put_back(git: Git, step: Step) -> _PutBack:
    """`_restore`, and where the branch may still hold merges of the step after it, keep on the
    step whose work that is: `merge_permission` asks those Tasks' Tracks too.
    """
    at = combining_of(step)
    assert at is not None
    back = _restore(git, step)
    if back.state != "back" or at.floor:
        # Not `combined`, which the Run page and `history` tell: some may not have been merged.
        step.output = {**(step.output or {}), "held": at.combined}
    return back


def _restore(git: Git, step: Step) -> _PutBack:
    """Put the branch of the Combine step back to before its first merge, or to the last commit of
    the user's on it since, with which the step is through. Only if branch and files are just as
    cdeck left them, or as the Attempt at work on them did: no one else can change them while it
    runs. Otherwise they are left alone, which keeps every commit of the user's and what is below
    it, and the Run says where the branch began. Putting it back again after cdeck stopped doing so
    finds it back and does nothing more.
    """
    at = combining_of(step)
    assert at is not None
    if at.unmerging:  # cdeck stopped as it undid the merge of an Attempt that asked
        try:
            at = take_up_unmerging(git, step)
        except GitError as error:
            set_combining(step, None)
            return _PutBack("failed", str(error))
    if at.doing is not None and not at.open:
        try:  # cdeck stopped as it merged: that merge may be open, or made and not recorded
            at = settle_doing(git, step, at)
        except BadCombine as error:
            set_combining(step, None)
            return _PutBack("failed", str(error))
    set_combining(step, None)
    branch, start, target = at.branch, at.start, at.put_back_target
    # What a Retry does with Resolutions that stay: a step of rounds has no Gate to tell of.
    gated = step.type not in ROUNDS_STEP_TYPES
    if not at.open and at.left_at == target:  # nothing was merged since
        return (
            _PutBack("back", "")
            if target == start
            else _PutBack("left", _back_text(git, at, gated))
        )
    if not at.open and is_back(git, at):
        return _PutBack("back", _back_text(git, at, gated))
    if at.open and at.rebuild is not None:  # an Accept that was under way
        changed = moved_in_rebuild(git, at)
    elif at.open:
        changed = not_checked_out(git, at) or (
            (moved_off(git, at) or files_changed(git, at)) if at.pinned else None
        )
    else:
        changed = changed_by_others(git, at)
    if changed is not None:
        said = f"cdeck left {branch} and its files alone. It was at {start} before the step."
        note = _retry_note(git, at) if gated else ""
        return _PutBack("left", " ".join(part for part in (changed, said, note) if part))
    try:
        git.put_back(at.worktree, target, branch)
    except GitError as error:
        return _PutBack("failed", str(error))
    note_move(step, branch, at.left_at, target, floor=at.floor)
    return _PutBack("back", _back_text(git, at, gated))


def _back_text(git: Git, at: Combining, gated: bool) -> str:
    """Where the branch is when it is back, in words, with what a Retry does with the Resolutions
    that stay below a commit of the user's.
    """
    branch, start, floor = at.branch, at.start, at.floor
    if floor:
        return " ".join(
            part
            for part in (
                f"{branch} is back at {floor}, your last commit on it since the step. It was at "
                f"{start} before the step.",
                _retry_note(git, replace(at, left_at=floor)) if gated else "",
            )
            if part
        )
    return f"{branch} is back at {start}, as it was before the step."


def _retry_note(git: Git, at: Combining) -> str:
    """What a Retry will do with the Resolutions the branch keeps, empty if it keeps none."""
    try:
        tip = _tip_of_branch(git, at)
        kept = [
            resolution
            for resolution in at.resolved
            if tip is not None and git.commit_contains(at.worktree, tip, resolution["merge_commit"])
        ]
    except GitError:
        return ""
    return resolving.retry_note(kept, set(at.seen)) or ""


# --- the hooks ----------------------------------------------------------------------------------


def put_back_on_failure(
    ctx: RunContext, step: Step, reason: str, message: str | None, texts: dict[str, str]
) -> tuple[str, str | None]:
    """The branch goes back whatever the step failed for: the reason and message of the failure,
    as they are to be recorded. A branch that could not be put back is the reason then.
    """
    back = _put_back(ctx.git, step)
    if back.state == "failed" and reason != "branch_not_restored":
        message = joined(texts.get(reason), message or "")
        reason = "branch_not_restored"
    return reason, joined(message, back.said)


def step_to_put_back(ctx: AgentSteps, db: Session, run_id: int) -> Step | None:
    """The Combine step of the Run that has merged or is to, if no Agent is at work on it, so that
    a Cancel of the Run is to put its branch back at once. Where an Agent is at work, which holds
    the files, `put_back_awaiting` does it once the Agent has stopped.
    """
    if ctx.running_attempt(db, run_id) is not None:
        return None
    return db.exec(
        select(Step).where(Step.run_id == run_id, col(Step.combining).is_not(None))
    ).first()


def put_back_awaiting(ctx: RunContext, db: Session) -> list[int]:
    """Put back the branch of each cancelled Combine step whose Agent has stopped, or had none,
    and the ids of their Tasks. The caller holds the write lock and commits.
    """
    done: list[int] = []
    for step in occupancy.steps_awaiting_put_back(db):
        run = db.get(Run, step.run_id)
        assert run is not None
        if occupancy.agent_is_stopping(db, run.task_id):
            continue
        put_back_cancelled(ctx, step)
        db.add(step)
        done.append(run.task_id)
    return done


def put_back_cancelled(ctx: RunContext, step: Step) -> None:
    """Put the branch of a Combine step back as its Run was Cancelled, at its Gate or between two
    merges, and say what became of it on the step.
    """
    floor = at.floor if (at := combining_of(step)) is not None else None
    back = _put_back(ctx.git, step)
    if back.state != "back" or floor:  # which names the commit of the user's it left the branch at
        step.failure_message = back.said
    if back.state == "failed":
        step.failure_reason = "branch_not_restored"
