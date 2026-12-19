"""Where a Child Run's branch starts when it builds on Child Runs (ADR-0024, ADR-0037).

With one blocker the branch starts at the tip of the blocker's branch. With several it starts at
the first blocker's and the others are merged in with git, in list order, leaving out any that
the branch already holds, all or nothing as a Combine step merges. One that only the default
branch holds is merged in too: the first blocker's branch may have begun before it got there.

A Worktree that was there before the Run, with or without commits of its own, gets the same: every
blocker's work is merged in, the first one's included, and its `base` is the commit after that, so
that what the branch held before is not counted as the Run's work.

The Run's `base` is where its own work begins: the commit after its blockers were merged, so that
merging them never counts as the Run's work. It is recorded when the Worktree is made, at the
first blocker's commit, and moved to the merged commit once the others are in. A Run whose
`base` holds every commit it needs is settled. A conflict leaves the Worktree clean at the first
blocker's commit with `base` there; when the user has merged the rest by hand and Retries, the
commit the Worktree then stands at becomes `base`.

A Run that holds a `resolve` (`blocker_resolve`) lets an Agent resolve such a Conflict, in a step of
its own that `branch_merging.blockers` carries out (ADR-0049). It fails all or nothing: every
merge, those already resolved included, is put back, the Worktree going back to how it was before
the merges (for a Worktree cdeck made, the first blocker's commit). That is done only if the branch
is exactly as cdeck or its running Attempt left it, never past a commit of the user's (ADR-0038):
otherwise it is left alone, and the message names the commit the Worktree began at.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cdeck.board.errors import RuleViolation
from cdeck.git import BranchNotRestored, Git, GitError, MergeConflict

if TYPE_CHECKING:
    from cdeck.workflows.models import Run


@dataclass(frozen=True)
class BlockerTip:
    """A Completed Child Run a Child Run builds on: its Task's branch, the commit it ended with,
    and how a message names its Task.
    """

    branch: str | None
    commit: str | None
    name: str


def blocker_resolve(run: "Run") -> dict[str, Any] | None:
    """What lets an Agent resolve the Conflicts met merging the Run's blockers: the `resolve` its
    Delegate step had when the Run began, and the Grants it names; None if there was none.
    """
    return run.blocker_resolve


class StackingFailed(Exception):
    """The blockers can't be merged into the Worktree: `reason` is a failure code of the step."""

    def __init__(
        self, reason: str, message: str, paths: Sequence[str] = (), merged: str | None = None
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.paths = list(paths)  # of a clash, the files in Conflict
        self.merged = merged  # and the branch (or commit) that was being merged


def start_commit(git: Git, directory: str, blocker: BlockerTip) -> str:
    """The commit a Worktree that builds on the blocker starts at: its branch's tip now. Raises
    RuleViolation `base_unavailable` if that branch is gone or no longer holds the commit the
    blocker's Run Completed with.
    """
    branch, tip = blocker.branch, blocker.commit
    try:
        current = git.refs(directory).get(f"refs/heads/{branch}") if branch else None
        if current is None:
            raise RuleViolation(
                "base_unavailable", f"The branch {branch or '(none)'} it builds on is gone."
            )
        if tip is None or not git.branch_contains(directory, branch or "", tip):
            raise RuleViolation(
                "base_unavailable",
                f"The branch {branch} no longer holds the commit its Run Completed with.",
            )
    except GitError as error:
        raise RuleViolation(
            "base_unavailable", f"The branch {branch} could not be read: {error}"
        ) from error
    return current


def settle(
    git: Git,
    directory: str,
    worktree: str,
    branch: str,
    base: str | None,
    blockers: Sequence[BlockerTip],
) -> str | None:
    """Merge into the Worktree's branch the blockers that it does not hold, and
    return the commit the Run's work begins at, or None if `base` is already that. Raises
    `StackingFailed`, with the branch, index and Worktree as they were, if it can't.

    A Worktree with unfinished work is refused before anything is merged or the base is moved:
    cdeck never commits, stashes or discards for the user.
    """
    needed = list(blockers)
    try:
        for blocker in needed:
            check_held(git, directory, blocker)
        if base is not None and all(
            git.commit_contains(directory, base, b.commit or "") for b in needed
        ):
            return None
        if base is None:
            # A Worktree that was there before the Run: what its branch holds is not the Run's work.
            head = git.refs(directory).get(f"refs/heads/{branch}")
            if head is not None and all(
                git.commit_contains(directory, head, b.commit or "") for b in needed
            ):
                return head
        unfinished = git.unfinished_work(worktree)
        if unfinished is not None:
            raise StackingFailed("worktree_dirty", f"The Worktree of {branch}: {unfinished}")
        git.merge_commits(worktree, [b.commit for b in needed if b.commit])
        tip = git.refs(directory).get(f"refs/heads/{branch}")
        if tip is None:
            raise StackingFailed("worktree_failed", f"The branch {branch} is gone.")
        return tip
    except MergeConflict as error:
        named = next((b.branch for b in needed if b.commit == error.commit), None)
        raise StackingFailed(
            "blockers_conflict",
            f"Merging {named or error.commit} onto {branch} conflicts in: "
            f"{', '.join(error.paths)}. The Worktree is as it was: merge it in a Session on "
            "this Task, then Retry.",
            error.paths,
            named or error.commit,
        ) from error
    except BranchNotRestored as error:
        raise StackingFailed("branch_not_restored", str(error)) from error
    except GitError as error:
        raise StackingFailed("worktree_failed", str(error)) from error


def check_held(git: Git, directory: str, blocker: BlockerTip) -> None:
    """Refuse a blocker whose commit is on neither its own branch nor the default one, which holds
    it once its Pull request was merged and its branch deleted.
    """
    commit, branch = blocker.commit, blocker.branch
    held = commit is not None and (
        (branch is not None and git.branch_contains(directory, branch, commit))
        or git.default_branch_holds(directory, commit)
    )
    if not held:
        raise StackingFailed(
            "base_unavailable",
            f"The branch {blocker.branch or '(none)'} of {blocker.name} no longer holds the "
            "commit its Run Completed with.",
        )
