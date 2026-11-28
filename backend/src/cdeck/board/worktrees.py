"""The rules for Worktrees: which directory a Task's Session runs in."""

import re
import unicodedata

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError, NewWorktree, directory_is_gone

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
    return directory_is_gone(task.worktree_path)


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
