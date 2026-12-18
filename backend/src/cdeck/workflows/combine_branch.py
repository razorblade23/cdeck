"""Where cdeck left the Task's branch as a Combine step merged onto it, and putting it back
(ADR-0038, ADR-0029).

A Combine step moves the Task's branch, so it saves where it has got to (`combining`), records each
move cdeck made (`branch_moves`), and on failure, Cancel or restart puts the branch back, unless
someone else changed it, which is never undone. This module holds that: the saving, the checks
that tell cdeck's own moves from another's, the recovery of a step that stopped half way, the
put-back and the hooks that call it. It imports no other Combine module, so that the module that
merges, and the one that resolves Conflicts, can build on it.

Leaf functions take the git Protocol and the step or `at` (the step's `combining`) they act on;
those that need more of `Runs`, such as to fail a step, take it as in `run_children`.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from sqlmodel import Session, col, select

from cdeck.board.models import Task, as_utc, utcnow
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, deleted_by_hand
from cdeck.workflows import occupancy, resolving
from cdeck.workflows.models import Run, Step, WaitingFor

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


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


def queue(db: Session, run: Run, step: Step, waiting: tuple[WaitingFor, str | None]) -> bool:
    """Have the step wait for this. Whether that is new."""
    if (run.state, step.waiting_for, step.waiting_reset) == ("queued", *waiting):
        db.rollback()
        return False
    run.state = "queued"
    step.waiting_for, step.waiting_reset = waiting
    db.commit()
    return True


def save(db: Session, run: Run, step: Step, **changes: Any) -> bool:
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


# --- the moves cdeck made, and tolerating them ---------------------------------------------------


def note_move(
    step: Step, branch: str, old: str | None, new: str | None, floor: str | None = None
) -> None:
    """Record that cdeck moved the branch, for the checks after other Tasks' steps (ADR-0038). The
    `floor` is the last commit of the user's that the commit holds, which a step that finds the
    branch there again needs to tell it from a commit of the user's: the step's own where not told.
    """
    floor = floor or (step.combining or {}).get("floor")
    move = {"branch": branch, "old": old, "new": new, "at": utcnow().isoformat(), "floor": floor}
    step.branch_moves = [*(step.branch_moves or []), move]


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


# --- restart recovery ---------------------------------------------------------------------------


def settle_doing(git: Git, step: Step, at: dict[str, Any]) -> dict[str, Any]:
    """Where cdeck stopped between asking git for a merge and recording what it made: end the
    merge if it was left open, and if the branch holds what that merge made, take that as where
    cdeck left it. A commit of the user's on top of it then still counts as the user's, and a
    branch that holds no such merge is the user's own change.
    """
    worktree, branch = at["worktree"], at["branch"]
    made = None
    try:
        git.abort_merge(worktree, at["doing"])
        tip = git.refs(worktree).get(f"refs/heads/{branch}")
        if tip is not None and at["left_at"] is not None and tip != at["left_at"]:
            made = git.merge_made(worktree, tip, at["left_at"], at["doing"])
    except GitError as error:
        raise BadCombine("worktree_failed", str(error)) from error
    changes: dict[str, Any] = {"doing": None}
    if made is not None:
        note_move(step, branch, at["left_at"], made)
        changes["left_at"] = made
    step.combining = {**at, **changes}
    return step.combining


def take_up_unmerging(git: Git, step: Step) -> dict[str, Any]:
    """See whether the merge of an Attempt that asked is still to be undone: not so once the
    branch is elsewhere, as by a commit of the user's made after cdeck stopped, or the Worktree is
    gone. The Attempt has ended, so nothing there is its doing then. Raises GitError if that can't
    be told.
    """
    at = step.combining
    assert at is not None
    still_open = not deleted_by_hand(at["worktree"]) and (
        git.refs(at["worktree"]).get(f"refs/heads/{at['branch']}") == at["left_at"]
    )
    step.combining = {**at, "unmerging": False, "open": still_open}
    return step.combining


# --- the branch checks --------------------------------------------------------------------------


def changed_by_others(git: Git, at: dict[str, Any]) -> str | None:
    """How the branch or the files of a Combine step with no Attempt at work differ from how
    cdeck left them, in words; None if they don't.
    """
    branch, worktree = at["branch"], at["worktree"]
    if (elsewhere := not_checked_out(git, at)) is not None:
        return elsewhere
    try:
        tip = git.refs(worktree).get(f"refs/heads/{branch}")
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip is None:
        return f"There is no branch {branch} any more."
    if at["left_at"] is None:
        return f"{branch} is at {tip}, and cdeck could not read where its merge had left it."
    if tip != at["left_at"]:
        return f"{branch} is at {tip}, where cdeck had left it at {at['left_at']}."
    unfinished = git.unfinished_work(worktree)
    return f"The Worktree of {branch}: {unfinished}" if unfinished is not None else None


def not_checked_out(git: Git, at: dict[str, Any]) -> str | None:
    """Why the Worktree is not on the branch, so that putting it back would reset another one,
    or None if it is.
    """
    if not Path(at["worktree"]).is_dir():
        return f"The Worktree of {at['branch']} was removed."
    try:
        checked_out = git.checked_out_branch(at["worktree"])
    except GitError as error:
        return f"The state of {at['branch']} can't be checked: {error}"
    if checked_out == at["branch"]:
        return None
    return f"The Worktree of {at['branch']} has {checked_out or 'no branch'} checked out."


def only_added_to(git: Git, at: dict[str, Any]) -> bool:
    """Whether the branch of a step with no Attempt at work holds all that cdeck left on it, with
    commits of the user's on top, and is checked out in its Worktree: a branch moved any other way
    is not the user committing, and fails the step.
    """
    try:
        tip = _tip_of_branch(git, at)
        return (
            tip is not None
            and at["left_at"] is not None
            and not_checked_out(git, at) is None
            and git.commit_contains(at["worktree"], tip, at["left_at"])
        )
    except GitError:
        return False


def is_back(git: Git, at: dict[str, Any]) -> bool:
    """Whether the branch is at the commit it began at, checked out and with its files clean: where
    a put-back leaves it, which may be done already if cdeck stopped as it did it.
    """
    try:
        return (
            _tip_of_branch(git, at) == put_back_target(at)
            and not_checked_out(git, at) is None
            and git.unfinished_work(at["worktree"]) is None
        )
    except (GitError, BadCombine):
        return False


def moved_in_rebuild(git: Git, at: dict[str, Any]) -> str | None:
    """Why the branch is not where cdeck alone has it as it puts back what was Accepted, in words;
    None if it is: checked out, and at the commit it was put back to or the one it is moved to.
    """
    if (elsewhere := not_checked_out(git, at)) is not None:
        return elsewhere
    branch, expected = at["branch"], (put_back_target(at), at["rebuild"])
    try:
        tip = _tip_of_branch(git, at)
    except GitError as error:
        return f"The state of {branch} can't be checked: {error}"
    if tip in expected:
        return None
    return f"{branch} is at {tip or 'no commit'}, where cdeck had left it at {expected[0]}."


def _tip_of_branch(git: Git, at: dict[str, Any]) -> str | None:
    return git.refs(at["worktree"]).get(f"refs/heads/{at['branch']}")


# --- the put-back target and floor --------------------------------------------------------------


def put_back_target(at: dict[str, Any]) -> str:
    """The commit the branch is put back at: the last commit of the user's on it since the step
    began, if there is one, so that nothing of theirs is lost, else where the step began.
    """
    return at.get("floor") or at["start"]


def floor_at(git: Git, step: Step, tip: str) -> str | None:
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
        kept = floor and git.commit_contains(at["worktree"], tip, floor)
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
            at = take_up_unmerging(git, step)
        except GitError as error:
            step.combining = None
            return _PutBack("failed", str(error))
    if at.get("doing") is not None and not at["open"]:
        try:  # cdeck stopped as it merged: that merge may be open, or made and not recorded
            at = settle_doing(git, step, at)
        except BadCombine as error:
            step.combining = None
            return _PutBack("failed", str(error))
    step.combining = None
    branch, start, target = at["branch"], at["start"], put_back_target(at)
    if not at["open"] and at["left_at"] == target:  # nothing was merged since
        return _PutBack("back", "") if target == start else _PutBack("left", _back_text(git, at))
    if not at["open"] and is_back(git, at):
        return _PutBack("back", _back_text(git, at))
    if at["open"] and at.get("rebuild") is not None:  # an Accept that was under way
        changed = moved_in_rebuild(git, at)
    elif at["open"]:
        changed = not_checked_out(git, at)
    else:
        changed = changed_by_others(git, at)
    if changed is not None:
        said = f"cdeck left {branch} and its files alone. It was at {start} before the step."
        return _PutBack(
            "left", " ".join(part for part in (changed, said, _retry_note(git, at)) if part)
        )
    try:
        git.put_back(at["worktree"], target, branch)
    except GitError as error:
        return _PutBack("failed", str(error))
    note_move(step, branch, at["left_at"], target, floor=at.get("floor"))
    return _PutBack("back", _back_text(git, at))


def _back_text(git: Git, at: dict[str, Any]) -> str:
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
                _retry_note(git, {**at, "left_at": floor}),
            )
            if part
        )
    return f"{branch} is back at {start}, as it was before the step."


def _retry_note(git: Git, at: dict[str, Any]) -> str:
    """What a Retry will do with the Resolutions the branch keeps, empty if it keeps none."""
    try:
        tip = _tip_of_branch(git, at)
        kept = [
            resolution
            for resolution in at["resolved"]
            if tip is not None
            and git.commit_contains(at["worktree"], tip, resolution["merge_commit"])
        ]
    except GitError:
        return ""
    return resolving.retry_note(kept, set(at["seen"])) or ""


# --- the hooks ----------------------------------------------------------------------------------


def put_back_on_failure(
    runs: "Runs", step: Step, reason: str, message: str | None, texts: dict[str, str]
) -> tuple[str, str | None]:
    """The branch goes back whatever the step failed for: the reason and message of the failure,
    as they are to be recorded. A branch that could not be put back is the reason then.
    """
    back = _put_back(runs._git, step)
    if back.state == "failed" and reason != "branch_not_restored":
        message = joined(texts.get(reason), message or "")
        reason = "branch_not_restored"
    return reason, joined(message, back.said)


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
    back = _put_back(runs._git, step)
    if back.state != "back" or floor:  # which names the commit of the user's it left the branch at
        step.failure_message = back.said
    if back.state == "failed":
        step.failure_reason = "branch_not_restored"
