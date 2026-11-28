"""The rules for Worktrees: which directory a Task's Session runs in."""

import os
import re
import unicodedata

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError, NewWorktree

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
    """Whether a Session of the Task can be opened only once a Worktree has been made for it."""
    return task.worktree_path is None and project.parallel_sessions


def deleted_by_hand(worktree: str) -> bool:
    """Whether nothing is left at a Worktree's path, so it holds nothing to lose. One that is
    broken, or can't be looked at, is still there.
    """
    try:
        os.lstat(worktree)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def add_worktree(git: Git, task_id: int, working_dir: str, branch: str) -> NewWorktree:
    """Make a Worktree for the Task. This takes a while, so hold no lock meanwhile."""
    try:
        return git.add_worktree(working_dir, branch)
    except GitError as error:
        raise RuleViolation(
            "worktree_failed",
            f"Could not make a Worktree for this Task: {error}",
            task_id=task_id,
        ) from error


def session_directory(git: Git, project: Project, task: Task, new: NewWorktree | None) -> str:
    """The directory a Session of the Task is to run in: that of its Worktree, or of the `new`
    one made for it if it needs that, and else the Project's working directory. A Task with a
    Worktree never falls back to the latter: one that can't be used is refused.
    """
    worktree = task.worktree_path
    if needs_new_worktree(project, task):
        assert new is not None
        worktree = new.path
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
