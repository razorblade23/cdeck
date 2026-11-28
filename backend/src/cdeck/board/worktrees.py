"""The rules for Worktrees: which directory a Task's Session runs in, and when one is removed.

Of the other rules it imports only those for Projects, so that those for Tasks, Sessions, linking
and Sync can import it.
"""

import logging
import re
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Thread

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.errors import DomainError, NotFound, RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.turns import turn_to_open
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, NewWorktree, deleted_by_hand
from cdeck.session_host import SessionHost

logger = logging.getLogger(__name__)

BRANCH_PREFIX = "cdeck/"
MAX_SLUG_CHARACTERS = 40


def branch_name(task: Task) -> str:
    """The name for the branch of a new Worktree of the Task: `cdeck/<task id>-<title slug>`."""
    return BRANCH_PREFIX + "-".join(part for part in (str(task.id), _slug(task.title)) if part)


def _slug(title: str) -> str:
    """The title's letters and digits, as far as ASCII has them, lowercase, with a hyphen
    between runs of them, cut short if long; empty if there are none.
    """
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    words = re.findall("[a-z0-9]+", plain.lower())
    return "-".join(words)[:MAX_SLUG_CHARACTERS].rstrip("-")


def needs_new_worktree(project: Project, task: Task) -> bool:
    """Whether a Session of the Task can be opened only once a Worktree has been made for it: it
    has none and the switch calls for one, or its Worktree's directory is gone. This looks at the
    filesystem, so the answer can change between two calls.
    """
    if task.worktree_path is None:
        return project.parallel_sessions
    return deleted_by_hand(task.worktree_path)


def add_worktree(
    git: Git,
    task_id: int,
    working_dir: str,
    new_branch: str,
    branch: str | None,
    old_path: str | None,
) -> NewWorktree:
    """Make a Worktree for the Task: with the `branch` it already has, or, if it has none or that
    one is gone, with a new one named after `new_branch`. `old_path` is that of the Task's earlier
    Worktree. This takes a while, so hold no lock meanwhile.
    """
    try:
        if branch is not None:
            restored = git.restore_worktree(working_dir, branch, old_path)
            if restored is not None:
                return restored
        return git.add_worktree(working_dir, new_branch)
    except GitError as error:
        raise RuleViolation(
            "worktree_failed",
            f"Could not make a Worktree for this Task: {error}",
            task_id=task_id,
        ) from error


def session_directory(git: Git, project: Project, task: Task, new: NewWorktree | None) -> str:
    """The directory a Session of the Task is to run in: that of the `new` Worktree made for it,
    if it needed one, else that of its own, and else the Project's working directory. A Task with
    a Worktree never falls back to the latter: one that can't be used is refused.
    """
    worktree = task.worktree_path if new is None else new.path
    if worktree is None:
        return project.working_dir
    try:
        return git.directory_in_worktree(project.working_dir, worktree)
    except GitError as error:
        raise RuleViolation(
            "worktree_unusable",
            f"This Task's Worktree can't be used: {error}",
            task_id=task.id,
            worktree=worktree,
        ) from error


@contextmanager
def project_turn(project_id: int, *, wait: bool) -> Iterator[None]:
    """Hold the Project's opening turn (see `turns`), so that no Session is opened in it
    meanwhile. With `wait`, wait for an opening under way, which can take minutes; without it,
    refuse. Take it before the database's write lock, never while holding that.
    """
    turn = turn_to_open(project_id)
    if not turn.acquire(blocking=wait):
        raise RuleViolation(
            "session_opening",
            "A Session is being opened in this Project, so its Worktree was not removed: try "
            "again once it is open.",
            project_id=project_id,
        )
    try:
        yield
    finally:
        turn.release()


def remove_worktree(
    db: Session,
    host: SessionHost,
    git: Git,
    task_id: int,
    *,
    discard_unfinished: bool,
    wait_for_turn: bool = False,
) -> None:
    """Remove the Task's Worktree, keeping its branch, in the Project's turn, which is waited for
    only with `wait_for_turn`. See `remove_worktree_in_turn`. Callable from a request or a
    background thread; the caller must hold no write lock.
    """
    project_id = _task(db, task_id).project_id
    db.rollback()  # no transaction stays open while waiting for the turn
    with project_turn(project_id, wait=wait_for_turn):
        remove_worktree_in_turn(
            db, host, git, task_id, project_id, discard_unfinished=discard_unfinished
        )


def remove_done_worktree(db: Session, host: SessionHost, git: Git, task_id: int) -> bool:
    """Try once to remove the Worktree of a Done Task, keeping its branch, as when the Task has
    entered Done or its Session has ended. Nothing is done for a Task that is not Done or has no
    Worktree. It is kept while the Task has a live Session, while the Sessions can't be queried,
    if git refuses, and if it holds unfinished work, which is then marked on the Task.

    This waits for the Project's turn, so call it only once the change that calls for it is
    committed, holding neither a turn nor the write lock. Never raises, as that change stands.
    Returns whether the Worktree was removed or marked.
    """
    try:
        db.rollback()  # read afresh
        task = db.get(Task, task_id)
        if task is None or task.column != "done" or task.worktree_path is None:
            return False  # without waiting for a turn, which can take minutes
        project_id = task.project_id
        db.rollback()  # no transaction stays open while waiting for the turn
        with project_turn(project_id, wait=True):
            try:
                remove_worktree_in_turn(
                    db,
                    host,
                    git,
                    task_id,
                    project_id,
                    discard_unfinished=False,
                    only_if_done=True,  # it may have left Done during the wait
                )
            except RuleViolation as refusal:
                if refusal.reason != "worktree_unfinished":
                    raise
                return _mark_unfinished(db, task_id, refusal.data["worktree"])
            return True
    except DomainError as refusal:  # an expected reason to keep it
        db.rollback()
        logger.info("Kept the Worktree of the Done Task %s: %s", task_id, refusal.message)
    except Exception:
        db.rollback()
        logger.exception("Could not remove the Worktree of the Done Task %s", task_id)
    return False


def remove_done_worktree_in_background(
    engine: Engine,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
) -> None:
    """`remove_done_worktree` in a thread of its own, for a caller that must not be held up.
    `changed` is called if the Worktree was removed or marked. Never raises.
    """

    def remove() -> None:
        with Session(engine) as db:
            if remove_done_worktree(db, host, git, task_id):
                changed()

    try:
        # A daemon, as one waiting for git or for a turn must not keep the process alive.
        Thread(target=remove, name="worktree-removal", daemon=True).start()
    except Exception:  # the caller must go on
        logger.exception("Could not remove the Worktree of Task %s", task_id)


def _mark_unfinished(db: Session, task_id: int, worktree: str) -> bool:
    """Note on a Task that is still Done that this Worktree of it holds unfinished work. Returns
    whether it was noted.
    """
    lock_out_other_changes(db)
    task = db.get(Task, task_id)
    noted = task is not None and task.column == "done" and task.worktree_path == worktree
    if noted:
        task.worktree_unfinished = True
        db.add(task)
    db.commit()
    return noted


def remove_worktree_in_turn(
    db: Session,
    host: SessionHost,
    git: Git,
    task_id: int,
    project_id: int,
    *,
    discard_unfinished: bool,
    only_if_done: bool = False,
) -> None:
    """Remove the Task's Worktree, keeping its branch, and commit that the Task has none. The
    caller holds the turn (`project_turn`) of the Project with `project_id`, the Task's, so no
    Session is opened in the Worktree meanwhile, and no write lock.

    Refused while the Task has a live Session, or while the Sessions can't be queried, and, with
    `only_if_done`, for a Task that is not Done. One holding unfinished work, which includes one
    whose state can't be checked, is refused unless `discard_unfinished`; then it is removed all
    the same, though never if it is locked. One deleted by hand holds nothing to lose. git is
    asked with no write lock held: that is taken only for the Session check and the save. A
    refusal changes nothing, and leaves no transaction open.
    """
    try:
        _remove_worktree_in_turn(
            db, host, git, task_id, project_id, discard_unfinished, only_if_done
        )
    except BaseException:
        db.rollback()
        raise


def _remove_worktree_in_turn(
    db: Session,
    host: SessionHost,
    git: Git,
    task_id: int,
    project_id: int,
    discard_unfinished: bool,
    only_if_done: bool,
) -> None:
    lock_out_other_changes(db)
    task = _task(db, task_id)
    if task.project_id != project_id:  # its id was given to a new Task, of another Project
        raise NotFound("task_not_found", f"Task {task_id} was deleted.")
    worktree = task.worktree_path
    if worktree is None:
        raise RuleViolation("no_worktree", "This Task has no Worktree.", task_id=task_id)
    if only_if_done and task.column != "done":
        raise RuleViolation("task_not_done", "This Task is not in Done.", task_id=task_id)
    if task_id in live_task_ids(host):
        raise RuleViolation(
            "worktree_has_session",
            "This Task has a live Session in its Worktree. Stop it before removing the Worktree.",
            task_id=task_id,
            attach_command=host.attach_command(task_id),
        )
    working_dir = get_project(db, task.project_id).working_dir
    db.rollback()  # git can be slow, so the write lock is given up
    unfinished = check_unfinished_work(git, task_id, worktree, discard_unfinished)
    try:
        # Forced only to discard what was found: whatever turns up meanwhile, git refuses.
        git.remove_worktree(working_dir, worktree, discard=unfinished is not None)
    except GitError as error:
        raise RuleViolation(
            "worktree_not_removed",
            f"Could not remove the Worktree: {error}",
            task_id=task_id,
            worktree=worktree,
        ) from error
    lock_out_other_changes(db)
    task = db.get(Task, task_id)
    if task is not None and task.worktree_path == worktree:  # the Task may be gone meanwhile
        task.worktree_path = None
        task.worktree_unfinished = False
        db.add(task)
    db.commit()


def check_unfinished_work(
    git: Git, task_id: int, worktree: str, discard_unfinished: bool
) -> str | None:
    """What unfinished work the Task's Worktree holds, if any, refusing to have it removed with
    that unless `discard_unfinished`. git can be slow, so hold no write lock meanwhile.
    """
    unfinished = git.unfinished_work(worktree)
    if unfinished is not None and not discard_unfinished:
        raise RuleViolation(
            "worktree_unfinished",
            f"The Worktree at {worktree} holds unfinished work, which removing it would discard: "
            f"{unfinished}",
            task_id=task_id,
            worktree=worktree,
            unfinished=unfinished,
        )
    return unfinished


def _task(db: Session, task_id: int) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFound("task_not_found", f"Task {task_id} does not exist.")
    return task
