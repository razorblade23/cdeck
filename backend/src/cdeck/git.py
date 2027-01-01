"""The git adapter: the only code that runs `git`."""

import contextlib
import hashlib
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
from collections import Counter
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import IO, Literal, Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from cdeck.data_dir import data_directory

logger = logging.getLogger(__name__)


class GitError(Exception):
    """git could not do what it was asked. The message is meant for the user."""


class MergeConflict(GitError):
    """`merge_commits` stopped at a commit that does not merge cleanly, having changed nothing."""

    def __init__(self, commit: str, into: str, paths: list[str]) -> None:
        super().__init__(f"Merging {commit} onto {into} conflicts in: {', '.join(paths)}.")
        self.commit = commit  # the one that did not merge
        self.into = into  # the commit the branch was at when it did not
        self.paths = paths  # the files that clash, as git names them


class BranchNotRestored(GitError):
    """Putting a branch back at a commit failed, for `put_back` or after `merge_commits` failed: it
    may hold some of the merges, and a merge may still be open in the Worktree.
    """

    def __init__(self, start: str) -> None:
        super().__init__(
            f"The branch could not be put back at {start}: it may hold some of the merges. Check "
            "the Worktree by hand."
        )
        self.start = start  # the commit the branch was to be put back at


class MergeRefused(GitError):
    """A local merge (ADR-0050) was refused and changed nothing: no ref, checkout or remote.
    `kind` is no_target, conflict, uncommitted_changes or push_failed; the message says why.
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class GitTooOld(GitError):
    """The git on cdeck's `PATH` is older than a command it was asked to run needs."""


@dataclass(frozen=True)
class MergeTarget:
    """Where a local merge of a branch goes (ADR-0050)."""

    branch: str  # the short name of the branch merged into
    pushes: bool  # the merge is pushed to `origin`; otherwise it is made in the main checkout
    remote_host: str | None = None  # the host of `origin`'s URL, if it has one that names a host


@dataclass(frozen=True)
class NewWorktree:
    """A Worktree just made, with what it takes to undo that."""

    path: str  # its top directory
    branch: str  # the one it has checked out
    # The commit its branch began at if it was made for it, None if the branch was there before.
    base: str | None
    directory: str  # of the checkout it was made from


def deleted_by_hand(worktree: str) -> bool:
    """Whether nothing is left at a Worktree's path, so it holds nothing to lose. One that is
    broken, or can't be looked at, is still there.
    """
    return _is_gone(worktree)


def _is_gone(path: str) -> bool:
    """Whether it is certain that nothing is at the path."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


@dataclass(frozen=True)
class FileDiff:
    """The lines a branch adds to and removes from one file, against the default branch. A binary
    file counts none of either.
    """

    path: str
    added: int
    removed: int


@dataclass(frozen=True)
class FileDifference:
    """How one file differs between two commits or trees."""

    path: str
    # Going from the old one to the new one. `same` has the file in both, `absent` in neither.
    change: Literal["changed", "added", "deleted", "same", "absent"]
    binary: bool  # its content differs, but git has no lines to show of it
    # The hunks as `git diff` writes them, after any line on a changed file mode, and without the
    # lines that name the file. Empty where nothing differs and for a binary file.
    text: str


@dataclass(frozen=True)
class BranchConflicts:
    """What a trial merge of one branch with others found."""

    # The files each other branch and the branch both change and clash in, by the other branch's
    # name. A branch that merges cleanly, or that was skipped, is left out.
    files: dict[str, list[str]]
    unreadable: list[str]  # the other branches that could not be compared


@dataclass(frozen=True)
class OpenConflict:
    """A merge that met a Conflict and was left open in a Worktree, and the files as git alone left
    them. It holds nothing but what JSON can, so that it can be stored: `OpenConflict(**fields)`
    makes it again from what `dataclasses.asdict` gives.
    """

    commit: str  # the one being merged
    into: str  # the commit the branch was at, and still is
    paths: list[str]  # the files in Conflict, from the Worktree's top directory
    # The id of a git tree holding every file git does not ignore as the merge left it, markers and
    # all. What differs from it later was changed by someone else. No ref holds it, so git may drop
    # it once it is older than `gc.pruneExpire`, two weeks by default.
    tree: str
    # By the path of each file in Conflict that the merge wrote conflict markers in: each marker
    # line, and how many lines the file had that read the same and are not the merge's. A file
    # without markers, as a binary or a deleted one, is left out.
    markers: dict[str, dict[str, int]]

    def holds_markers(self, path: str, content: bytes) -> bool:
        """Whether the content, which the file at the path has now, still holds a marker line that
        this merge wrote there. Text that looks like a marker and was there before is none, however
        much it looks like one: it is told by there being no more such lines than there were. So
        one case goes unseen: where a line of seven `=` that was there is gone, and one the merge
        wrote is left in its stead.
        """
        lines = Counter(_lines(content))
        return any(lines[text] > count for text, count in self.markers.get(path, {}).items())


class Git(Protocol):
    def check_repository(self, directory: str) -> None:
        """Raise GitError, saying why, unless the directory is in the checkout of a git
        repository.
        """
        ...

    def different_repositories(self, directory: str, other: str) -> bool:
        """Whether git confirms that the directories are in checkouts of two different
        repositories. False if they are in one, and if either can't be looked into or is in no
        repository, as then it can't tell.
        """
        ...

    def refs(self, directory: str) -> dict[str, str]:
        """The commit of every branch and tag of the repository the directory is in, by the ref's
        full name (`refs/heads/...`, `refs/tags/...`). Raises GitError if it can't be read.
        """
        ...

    def tracked_files(self, directory: str) -> list[str]:
        """The paths git tracks in the directory's checkout, as `git ls-files` lists them. Raises
        GitError, saying why, if they can't be listed.
        """
        ...

    def ignore_rules(self, directory: str) -> dict[str, str]:
        """A hash of each file that holds ignore rules for the directory's checkout, by its path:
        every `.gitignore` that is tracked or lies in a folder the rules of its ancestors do not
        ignore (whether git ignores the file itself or not), and `info/exclude` for the
        repository's own. One that is not there is left out, one that can't be read is `unreadable`.
        Raises GitError, saying why, if the folders can't be listed.
        """
        ...

    def ignored_paths(self, directory: str) -> list[str]:
        """What git ignores below the directory, as `git ls-files --others --ignored --directory`
        lists it: a path to a folder ends in `/` and stands for all that is in it. A path git
        tracks is never in it. Raises GitError, saying why, if it can't be listed.
        """
        ...

    def deciding_rules(self, directory: str, ignored: list[str]) -> dict[str, str]:
        """Which file's pattern ignores each folder of `ignored`, a list as `ignored_paths` gives
        for the directory: the file's name as `ignore_rules` has it, or git's own name for one
        that is none of those (the user's global excludes), by the folder as listed. A file, and a
        folder no pattern matches itself, is left out. Raises GitError, saying why, if git can't
        tell.
        """
        ...

    def recent_commits(self, directory: str, count: int) -> list[str]:
        """The newest `count` commits at the HEAD of the directory's checkout, newest first, each
        as its short hash and subject. Raises GitError, saying why, if they can't be read.
        """
        ...

    def branch_contains(self, directory: str, branch: str, commit: str) -> bool:
        """Whether the local branch is there and the commit is on it, as its tip or in its
        history. False for a branch that is gone or a commit the repository lacks.
        """
        ...

    def is_on_a_branch(self, directory: str, commit: str) -> bool:
        """Whether any local branch contains the commit. Raises GitError if git can't tell, as for
        a commit the repository lacks.
        """
        ...

    def commit_contains(self, directory: str, tip: str, commit: str) -> bool:
        """Whether the commit is `tip` or in its history. False for a commit the repository
        lacks.
        """
        ...

    def commits_between(self, directory: str, old: str, new: str) -> set[str]:
        """The commits in the history of `new`, itself included, that are not in that of `old`.
        Raises GitError if they can't be read.
        """
        ...

    def commits_beyond(self, directory: str, new: str, known: Collection[str]) -> set[str]:
        """The commits in the history of `new`, itself included, that are in that of none of
        `known`, of which one the repository lacks is passed over. Raises GitError if they can't
        be read.
        """
        ...

    def commits_since(self, directory: str, old: str, new: str) -> list[tuple[str, str]]:
        """The commits of `new` that are not in the history of `old`, following first parents,
        oldest first, each as its full hash and subject. Raises GitError if they can't be read.
        """
        ...

    def files_tree(self, worktree: str) -> str:
        """The id of a git tree holding every file of the Worktree, given its top directory, that
        git does not ignore, committed or not: the same for the same files. Changes nothing that
        shows. Raises GitError if it can't.
        """
        ...

    def has_commit(self, directory: str, commit: str) -> bool:
        """Whether the repository holds the commit. False for one it lacks, as it may for one
        another clone made.
        """
        ...

    def default_branch_holds(self, directory: str, commit: str) -> bool:
        """Whether the commit is on the default branch of `origin`, as of the default branch the
        repository knows (nothing is fetched). False for a commit the repository lacks, and where
        that branch can't be found out.
        """
        ...

    def known_origin_default(self, directory: str) -> str | None:
        """The commit of the default branch of `origin`, as the repository has both noted: `origin`
        is not asked. None if there is no `origin`, or none of its branches is noted as that.
        """
        ...

    def default_base(self, directory: str) -> str:
        """The commit a new Worktree starts at unless it builds on another: that of the default
        branch of the remote `origin`, which is fetched first, or, if that branch is unknown or
        the fetch fails, the HEAD of the checkout holding the directory. This takes a while.

        Raises GitError if there is no commit to start at.
        """
        ...

    def add_worktree(self, directory: str, branch: str, base: str | None = None) -> NewWorktree:
        """Make a new branch, and a Worktree of the repository of the checkout holding the
        directory with it checked out, in a new directory outside the repository. The branch is
        named `branch`, with a number added if that name is taken, and with hyphens for its
        slashes if a branch has the name of one of its folders (git can't have both `T-1` and
        `T-1/title`). It starts at the commit
        that the ref or commit `base` leads to, or, if `base` is None, at `default_base`. The
        Worktree gets copies of the files git
        ignores in the checkout that the `.worktreeinclude` at its top matches. No branch,
        directory or Worktree that was there before is used or changed. This takes a while.

        Raises GitError if it can't, having removed whatever it made.
        """
        ...

    def restore_worktree(
        self, directory: str, branch: str, old_path: str | None
    ) -> NewWorktree | None:
        """Make a Worktree with the branch checked out as it is, in a new directory outside the
        repository, or return None if the repository has no such branch. Two kinds of the
        repository's registrations are removed first, and no other one is touched: that of
        `old_path`, the top directory of an earlier Worktree, if that is gone, and, if the branch
        is there, any not locked that has it checked out, or uses it as it is being rebased or
        bisected there, whose directory is gone and lies in the directory this adapter makes
        Worktrees in. Before one is removed, the commits it may alone hold are kept: its HEAD
        commit, the one a rebase or bisect in it began at, and an autostash each get a new branch
        if no local branch contains them, named `cdeck/<Worktree directory name>-autostash` for
        an autostash and `-rescued` for the others, with a number added if that is taken. Nothing
        is fetched. The Worktree gets the copies of ignored files that one made by `add_worktree`
        gets. This takes a while.

        Raises GitError if it can't, as when the branch is checked out elsewhere, by a locked
        registration too, or that of `old_path` is locked, or what a registration to be removed
        holds can't be found out or kept, which leaves that one. In the last case the message
        names what failed and says how to remove the registration by hand. Whatever it made for
        the new Worktree is removed first, but a branch already made to keep a commit stays. The
        branch is never changed or removed.
        """
        ...

    def unregister_deleted_worktree(self, directory: str, path: str) -> None:
        """Remove the registration the repository at `directory` has of the Worktree whose top
        directory was `path`, if that directory is gone, first keeping the commits it may alone
        hold on new branches, as `restore_worktree` does. No other one is touched, and no branch
        that was there is changed or removed. Gives up quickly. Never raises: a registration that
        can't be removed, as a locked one or one whose commits can't be kept, is left, and logged.
        """
        ...

    def directory_in_worktree(self, directory: str, worktree: str) -> str:
        """The directory of the Worktree, given its top directory, that corresponds to
        `directory` in a checkout of the same repository.

        Raises GitError if the Worktree is missing or broken, is not one of that repository, or
        has no such directory.
        """
        ...

    def discard_worktree(self, worktree: NewWorktree) -> None:
        """Remove a Worktree made by `add_worktree` or `restore_worktree` that is not wanted
        after all, whatever it holds, and its branch if that was made for it and no commit has
        been added to it. Never raises: what can't be removed is left, and logged.
        """
        ...

    def uncommitted_files(self, worktree: str) -> list[str]:
        """The files of the Worktree with uncommitted changes, and those git neither tracks nor
        ignores.
        """
        ...

    def unfinished_work(self, worktree: str) -> str | None:
        """Why the Worktree, given its top directory, holds unfinished work, or None if it holds
        none: it has uncommitted changes or untracked files, files git ignores aside, or commits
        no local branch contains, or its state can't be checked. Such commits are looked for at a
        detached HEAD, in the autostash of a rebase or merge, where a rebase or bisect in progress
        began, and in the Worktree's own refs (`refs/worktree/`, `refs/rewritten/`,
        `refs/bisect/`), but not in `ORIG_HEAD` or other pseudo-refs. One deleted by hand holds
        none.
        """
        ...

    def commits_ahead_of_default(self, worktree: str, branch: str) -> int:
        """How many commits the branch has that the default branch of `origin` lacks, as of the
        default branch the repository knows. Raises GitError if that can't be found out.
        """
        ...

    def diff_stat(self, worktree: str, branch: str) -> list[FileDiff]:
        """What the branch changes against the default branch of `origin`, as of the default
        branch the repository knows: each file changed, with its lines added and removed, as a
        merge request would show them. Raises GitError if that can't be found out.
        """
        ...

    def conflicting_files(
        self, directory: str, branch: str, others: Sequence[str]
    ) -> BranchConflicts:
        """The files in which the branch would conflict with each of the other branches, by a
        trial merge of their committed work that touches no branch, index or checkout. The
        directory is in the repository all of them are in. A branch that is gone is skipped, as is
        one that holds or is held by the branch, and only files that both change against the
        default branch are named. The default branch is looked up once, however many others there
        are.

        Raises GitTooOld if git is older than 2.38, and GitError if the branch or the default
        branch can't be read. Another branch that can't be read is named in `unreadable`.
        """
        ...

    def unmerged_work(
        self, directory: str, own: str | None, others: Sequence[str]
    ) -> dict[str, list[str] | None]:
        """Of the other branches, each that holds commits the default branch of `origin` lacks
        and that the branch `own` doesn't contain, with the files it changes since it parted from
        that branch, sorted, or None where git can't read it. A branch that is gone is left out,
        and uncommitted work is not read. Nothing is fetched: the default branch is as the
        repository knows it.

        Raises GitError if the repository's branches or the default branch can't be found out.
        """
        ...

    def branch_head(self, worktree: str, branch: str) -> str:
        """The commit the branch is at. Raises GitError if there is no such branch."""
        ...

    def default_branch_conflicts(self, worktree: str, branch: str) -> list[str]:
        """The files in which the branch's committed work would conflict with the default branch
        of `origin`, by a trial merge that touches no branch, index or checkout: sorted, and none
        if it merges cleanly. The remote is fetched first, so that the default branch is as it is
        now; where it can't be reached, the one the repository knows is used. Raises GitTooOld if
        git is older than 2.38, and GitError if the branch or the default branch can't be read.
        """
        ...

    def push_branch(self, worktree: str, branch: str) -> None:
        """Push the branch to the remote `origin` as it is, under its own name, never forcing:
        a remote branch that has diverged refuses it. Raises GitError, saying why, if it fails.
        """
        ...

    def merge_target(self, worktree: str, branch: str) -> MergeTarget:
        """Where a local merge of the branch goes: the default branch of `origin`, pushed, if the
        repository has an `origin`; else the branch the main checkout has checked out. Raises
        MergeRefused (no_target) if the main checkout is on no branch or on the branch itself, and
        GitError if it can't be found out.
        """
        ...

    def merge_target_commit(self, worktree: str, branch: str) -> str:
        """The commit at the tip of the branch's `merge_target`, fetched first where it is
        `origin`'s; where it can't be reached, the one the repository knows. Raises as
        `merge_target` does.
        """
        ...

    def merge_branch(self, worktree: str, branch: str, head: str, message: str) -> str:
        """Merge the branch, at the commit `head`, into its `merge_target` with a merge commit that
        has both as parents, even where the target has not moved, built without touching a checkout,
        and return that commit. With an `origin` it is fetched, built on, and pushed to `origin`'s
        default branch without forcing: the main checkout and the branch are not touched. Without
        one it is fast-forwarded into the main checkout, keeping uncommitted changes that don't
        overlap it. Raises MergeRefused, changing nothing, for a conflict, changes that would be
        overwritten, a push that fails or an `origin` that can't be reached, and GitError for any
        other failure, GitTooOld if git is older than 2.38.
        """
        ...

    def checked_out_branch(self, worktree: str) -> str | None:
        """The branch the Worktree, given its top directory, has checked out, by its short name;
        None if it has none (a detached HEAD). Raises GitError if it can't be read.
        """
        ...

    def changed_files(self, directory: str, old: str, new: str) -> list[str]:
        """The paths, from the top of the repository, of the files that differ between two commits
        or trees of it, in order. A renamed file is both its old and its new path. Raises GitError
        if they can't be read.
        """
        ...

    def differences(
        self, worktree: str, old: str, new: str, paths: Sequence[str]
    ) -> list[FileDifference]:
        """How each of the files, by its path from the top of the repository, differs between two
        commits or trees of it, in the order given, whole however long it is. A renamed file is
        deleted at its old path and added at its new one. The worktree is given by its top
        directory. Raises GitError if they can't be read.
        """
        ...

    def merge_commits(self, worktree: str, commits: Sequence[str]) -> list[str]:
        """Merge the commits, in order, onto the branch the Worktree, given its top directory,
        has checked out, all or nothing, and the commits it merged. A commit the branch already
        holds is skipped. A merge is an ordinary one: it fast-forwards where the branch is an
        ancestor of the commit, and otherwise makes a merge commit. Nothing is rebased,
        cherry-picked or squashed, and no branch but the checked-out one is changed.

        Raises MergeConflict, naming the commit and the files that clash, if one does not merge
        cleanly, and GitError if git fails otherwise. Either way the branch and the Worktree are
        left as they were, files that were changed and not committed aside.
        """
        ...

    def leave_conflict_open(self, worktree: str, commit: str) -> OpenConflict | None:
        """Merge the commit onto the branch the Worktree, given its top directory, has checked out,
        and if that conflicts, leave the merge open there: the branch is where it was, and the
        files hold what git made of them, with conflict markers where it could not merge. No
        branch but the checked-out one is changed, and nothing is rebased.

        None if there was no Conflict, and then nothing is left open: the branch holds the commit,
        merged just as `merge_commits` does it, by a fast-forward or a merge commit with git's own
        message, or it held the commit already and nothing was changed.

        Uncommitted changes that are in no file the merge changes stay, and count as left by git:
        they are in the record, and `finish_conflict` commits them. The caller sees to it that
        there are none if that is not wanted. An ignored file is left as it is, unless the merged
        commit has a file at its place: git then overwrites it, here as in `merge_commits`.

        Raises GitError if a merge is open there already, or git fails otherwise, having left the
        branch and the Worktree as they were, and BranchNotRestored if that failed too.
        """
        ...

    def finish_conflict(self, worktree: str, conflict: OpenConflict, message: str) -> str:
        """Commit the files of the Worktree, given its top directory, as the merge that
        `leave_conflict_open` left open, and the commit that makes. Its parents are the commit the
        branch was at and the merged one, in this order, and its message is the given one. It holds
        every change git does not ignore, deletions and new files too, and those to ignored files
        that are tracked. What was done to the index meanwhile, ending the merge there included,
        makes no difference. The checked-out branch is moved to it, no other one is changed, and no
        merge is open any more.

        Whether the Conflict is resolved is not looked into: what the files hold is committed,
        markers too.

        Raises GitError if it can't, as when the branch is no longer where the merge began. The
        branch is then where it was and the files are untouched.
        """
        ...

    def keep_resolution(
        self, worktree: str, conflict: OpenConflict, message: str, since: str, file: str
    ) -> str:
        """Make the commit that `finish_conflict` would, and its id, but leave the branch, the files
        and the open merge as they are. No ref holds the commit, so git may drop it. The file, at
        this path, then holds all that it has beyond the commit `since`, which it has to build on:
        the commits in between and the merged ones, with their files. `restore_resolution` needs
        nothing else but `since`.

        Raises GitError if it can't.
        """
        ...

    def keep_commits(self, worktree: str, commit: str, since: str, file: str) -> None:
        """What `keep_resolution` keeps for a merge that is not made: the file holds all that the
        commit has beyond the commit `since`, for `restore_resolution` to move the branch to it.

        Raises GitError if it can't.
        """
        ...

    def restore_resolution(self, worktree: str, commit: str, file: str) -> None:
        """Move the branch the Worktree, given its top directory, has checked out up to a commit
        that `keep_resolution` made, its files too, taking from the file what git has dropped since.
        No other branch is changed, and no merge is made or opened. Changes to tracked files are
        lost, so the caller sees to it that there are none. A call that was stopped half way, at
        whatever point, can be made again.

        Raises GitError if it can't, as when the branch is not at a commit that one builds on. The
        branch is then where it was, but files may have been changed if git failed to write them.
        """
        ...

    def merge_made(self, directory: str, tip: str, into: str, commit: str) -> str | None:
        """What merging the commit onto the commit `into` made, if the commit `tip` holds it: the
        merge commit with those two parents, in this order, or the merged commit itself where the
        branch was only moved up to it. None if `tip` holds neither, or `into` held the commit
        already. Raises GitError if it can't be read.
        """
        ...

    def abort_merge(self, worktree: str, commit: str) -> None:
        """End the merge of the commit if it is open in the Worktree, given its top directory, as
        `git merge --abort` does: what the merge did to the files is undone, and changes to other
        files stay. Nothing is done if no merge, or that of another commit, is open. Raises GitError
        if it fails.
        """
        ...

    def put_back(self, worktree: str, commit: str, branch: str | None = None) -> None:
        """Put the branch the Worktree, given its top directory, has checked out back at the
        commit, whatever that loses: an open merge is ended, the commits after it are dropped from
        the branch, and uncommitted changes and untracked files are removed, repositories made
        inside the Worktree included. Files git ignores are left as they are, unless the commit
        itself has a file at their place or the merge being ended or dropped brought them. What is
        ignored is settled by the rules as of the commit: what only rules made since then ignore is
        removed. No other branch is changed.

        With `branch`, that one is put back, by its short name, and checked out whatever the
        Worktree has checked out now. It is made anew if it is gone.

        Whether that is allowed is the caller's to decide.

        Raises BranchNotRestored, naming the commit, if it fails. The files may then be put back in
        part.
        """
        ...

    def remove_worktree(self, directory: str, worktree: str, *, discard: bool) -> None:
        """Remove the Worktree, given its top directory, with the files git ignores in it, through
        the repository its `.git` file leads to. No branch is changed or removed.

        Without `discard`, git refuses one holding uncommitted changes or untracked files. With
        it, that is removed all the same, as is a Worktree that it is certain no repository
        knows: the git directory its `.git` file names is gone, as when the repository was moved
        or deleted. Of one deleted by hand, only the registration the repository of the checkout
        holding `directory` has is removed, after the commits it may alone hold are kept on new
        branches, as `restore_worktree` does. A locked Worktree is never removed.

        One whose `.git` file is certainly absent leads to no repository. With `discard`, it is
        deleted, and its registration removed, if the repository of the checkout holding
        `directory` has exactly this path registered and not locked.

        Raises GitError, with the reason, if it can't be removed, as when its repository can't
        be asked, or the commits of one deleted by hand can't be kept, which leaves its
        registration, as `restore_worktree` does. If that repository can't vouch for one without a
        `.git` file, the reason says to delete it by hand. A directory that fails to delete may be
        left in part.
        """
        ...


class _Refused(GitError):
    """git ran to its end and failed."""


# For asking where a directory stands, which is done under the database's write lock, followed there
# by several tmux commands: db.BUSY_TIMEOUT_SECONDS is sized for the whole run.
LOCKED_TIMEOUT_SECONDS = 1.0
# For the other commands that only ask or change a ref.
QUERY_TIMEOUT_SECONDS = 10.0
# For making or removing a Worktree, which writes out or deletes every file of a checkout.
WORKTREE_TIMEOUT_SECONDS = 120.0
MERGE_TREE_VERSION = (2, 38)  # of the first git with `merge-tree --write-tree`
NETWORK_TIMEOUT_SECONDS = 60.0  # for each command that talks to a remote
RESCUE_PREFIX = "cdeck/"  # of a branch made to keep a commit of a deleted Worktree
OLD_BRANCH_PREFIX = "cdeck/"  # of the branches cdeck made for Worktrees before `T-<number>/...`
REMOTE = "origin"  # the one whose default branch a new branch starts from
INCLUDE_FILE = ".worktreeinclude"  # names the ignored files a new Worktree gets copies of
KILL_SECONDS = 1.0  # for a git told to stop to clean up after itself, before it is killed
MAX_ERROR_CHARACTERS = 500  # of what a failed git printed, for the user


class GitCli:
    """Runs the `git` on cdeck's `PATH`.

    It makes each Worktree in a directory of its own in `worktrees_dir`, by default one in the
    user's data directory, under a name that is never used twice.
    """

    def __init__(
        self,
        worktrees_dir: str | os.PathLike[str] | None = None,
        *,
        add_timeout_seconds: float = WORKTREE_TIMEOUT_SECONDS,
        ref_timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
        network_timeout_seconds: float = NETWORK_TIMEOUT_SECONDS,
    ) -> None:
        default = os.path.join(data_directory(), "worktrees")
        self._worktrees_dir = os.path.abspath(worktrees_dir or default)
        self._add_timeout_seconds = add_timeout_seconds
        self._network_timeout_seconds = network_timeout_seconds  # for a command that needs it
        self._ref_timeout_seconds = ref_timeout_seconds  # for making or deleting a branch

    def check_repository(self, directory: str) -> None:
        _places(directory)

    def refs(self, directory: str) -> dict[str, str]:
        listed = _query(
            directory,
            "for-each-ref",
            "--format=%(refname) %(objectname)",
            "refs/heads",
            "refs/tags",
        )
        refs = {}
        for line in listed.splitlines():
            name, _, commit = line.rpartition(" ")
            if name:
                refs[name] = commit
        return refs

    def different_repositories(self, directory: str, other: str) -> bool:
        try:
            return not _same_path(_places(directory).repository, _places(other).repository)
        except GitError:
            return False

    def tracked_files(self, directory: str) -> list[str]:
        listed = _query(directory, "ls-files", "-z")
        return [path for path in listed.split("\0") if path]

    def ignore_rules(self, directory: str) -> dict[str, str]:
        top = _places(directory).top
        ignored = _ignored_by_ancestors(top, self.ignored_paths(top))
        tracked = _query(top, "ls-files", "-z", "--", ".gitignore", ":(glob)**/.gitignore")
        names = {path for path in tracked.split("\0") if path}
        for folder, subfolders, _ in os.walk(top):
            relative = os.path.relpath(folder, top)
            prefix = "" if relative == "." else relative.replace(os.sep, "/") + "/"
            subfolders[:] = [
                name
                for name in subfolders
                if name != ".git" and (prefix + name) not in ignored  # ignored by its ancestors
            ]
            if os.path.lexists(os.path.join(folder, ".gitignore")):
                names.add(prefix + ".gitignore")
        files = {name: os.path.join(top, name) for name in sorted(names)}
        files["info/exclude"] = _exclude_file(top)
        return {name: _hash_of(path) for name, path in files.items() if os.path.lexists(path)}

    def ignored_paths(self, directory: str) -> list[str]:
        listed = _query(
            directory,
            *("ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"),
        )
        return [path for path in listed.split("\0") if path]

    def deciding_rules(self, directory: str, ignored: list[str]) -> dict[str, str]:
        top = _places(directory).top
        sources = _ignoring_sources(directory, [path for path in ignored if path.endswith("/")])
        exclude = os.path.realpath(_exclude_file(top))
        return {
            folder: "info/exclude"
            if os.path.realpath(os.path.join(top, source)) == exclude
            else source
            for folder, source in sources.items()
        }

    def recent_commits(self, directory: str, count: int) -> list[str]:
        listed = _query(directory, "log", f"--max-count={count}", "--format=%h %s")
        return [line for line in listed.splitlines() if line]

    def commit_contains(self, directory: str, tip: str, commit: str) -> bool:
        try:
            _query(directory, "merge-base", "--is-ancestor", commit, tip)
        except GitError:
            return False
        return True

    def commits_between(self, directory: str, old: str, new: str) -> set[str]:
        return set(_query(directory, "rev-list", f"{old}..{new}").split())

    def commits_beyond(self, directory: str, new: str, known: Collection[str]) -> set[str]:
        listed = _query(directory, "rev-list", "--ignore-missing", new, "--not", *known)
        return set(listed.split())

    def commits_since(self, directory: str, old: str, new: str) -> list[tuple[str, str]]:
        listed = _query(
            directory, "log", "--first-parent", "--reverse", "--format=%H %s", f"{old}..{new}"
        )
        return [
            (commit, subject)
            for commit, _, subject in (line.partition(" ") for line in listed.splitlines())
        ]

    def files_tree(self, worktree: str) -> str:
        _check_top(worktree)
        return self._tree_as_left(worktree)

    def has_commit(self, directory: str, commit: str) -> bool:
        try:
            _query(directory, "cat-file", "-e", f"{commit}^{{commit}}")
        except GitError:
            return False
        return True

    def branch_contains(self, directory: str, branch: str, commit: str) -> bool:
        if not _has_branch(directory, branch):
            return False
        try:
            # Lists the branch only if the commit is on it; an unknown commit is an error.
            listed = _query(directory, "branch", "--list", "--contains", commit, branch)
        except GitError:
            return False
        return bool(listed.strip())

    def is_on_a_branch(self, directory: str, commit: str) -> bool:
        return not _is_on_no_branch(directory, commit, QUERY_TIMEOUT_SECONDS)

    def known_origin_default(self, directory: str) -> str | None:
        if not self._has_origin(directory):
            return None  # what a removed remote left behind says nothing
        try:
            return _commit(directory, f"refs/remotes/{REMOTE}/HEAD")
        except GitError:
            return None

    def default_branch_holds(self, directory: str, commit: str) -> bool:
        try:
            return self.commit_contains(directory, self._default_branch_ref(directory), commit)
        except GitError:
            return False

    def default_base(self, directory: str) -> str:
        return self._base(directory)

    def add_worktree(self, directory: str, branch: str, base: str | None = None) -> NewWorktree:
        commit = self._base(directory) if base is None else _commit(directory, base)
        if _is_folder_a_branch(directory, branch, QUERY_TIMEOUT_SECONDS):
            branch = branch.replace("/", "-")
        name = _make_branch(directory, branch, commit, self._ref_timeout_seconds)
        return self._check_out(directory, name, commit)

    def restore_worktree(
        self, directory: str, branch: str, old_path: str | None
    ) -> NewWorktree | None:
        if old_path is not None:
            _unregister_gone(directory, old_path, QUERY_TIMEOUT_SECONDS, self._ref_timeout_seconds)
        if not _has_branch(directory, branch):
            return None
        _unregister_gone_holders(directory, branch, self._worktrees_dir, self._ref_timeout_seconds)
        return self._check_out(directory, branch, None)

    def _check_out(self, directory: str, branch: str, base: str | None) -> NewWorktree:
        """Make a Worktree with the branch checked out, in a new directory. `base` is as in
        `NewWorktree`. Should that fail, whatever was made is removed, the branch too if it was
        made for this.
        """
        path = None
        try:
            path = self._make_directory(_directory_name(branch))
            _run(
                directory,
                *("worktree", "add", "--quiet", "--", path, branch),
                timeout_seconds=self._add_timeout_seconds,
            )
            _copy_included_files(directory, path)
        except BaseException:
            # Forced twice: a git that was killed leaves its half-made Worktree locked.
            unwanted = NewWorktree(path or "", branch, base, directory)
            _remove(unwanted, force=2, ref_timeout_seconds=self._ref_timeout_seconds)
            raise
        return NewWorktree(path, branch, base, directory)

    def unregister_deleted_worktree(self, directory: str, path: str) -> None:
        try:
            _unregister_gone(directory, path, LOCKED_TIMEOUT_SECONDS, LOCKED_TIMEOUT_SECONDS)
        except GitError:
            logger.warning(
                "Could not remove git's registration of the deleted Worktree %s",
                path,
                exc_info=True,
            )

    def directory_in_worktree(self, directory: str, worktree: str) -> str:
        ours = _places(directory)
        if not os.path.isdir(worktree):
            raise GitError(f"The directory {worktree} does not exist.")
        try:
            theirs = _places(worktree)
        except GitError as error:
            raise GitError(f"{worktree} is not a working Worktree: {error}") from error
        # git looks upwards, so a directory that is no Worktree may be inside another checkout.
        if not _same_path(theirs.top, worktree):
            raise GitError(f"{worktree} is not a working Worktree.")
        if not _same_path(theirs.repository, ours.repository):
            raise GitError(f"{worktree} is not a Worktree of the repository at {directory}.")
        if not ours.folder:
            return worktree
        found = os.path.join(worktree, ours.folder)
        inside = os.path.join(os.path.realpath(worktree), "")
        # A link in the Worktree must not lead the Session elsewhere, as to the main checkout.
        if not os.path.isdir(found) or not os.path.realpath(found).startswith(inside):
            raise GitError(f"The Worktree {worktree} has no folder {ours.folder}.")
        return found

    def discard_worktree(self, worktree: NewWorktree) -> None:
        _remove(worktree, force=1, ref_timeout_seconds=self._ref_timeout_seconds)

    def uncommitted_files(self, worktree: str) -> list[str]:
        listed = _query(
            worktree, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"
        )
        return [entry[3:] for entry in listed.split("\0") if entry]

    def unfinished_work(self, worktree: str) -> str | None:
        if deleted_by_hand(worktree):
            return None
        try:
            top = _query(worktree, "rev-parse", "--path-format=absolute", "--show-toplevel")
            # git looks upwards, so a directory that is no Worktree may be inside another checkout.
            if not _same_path(top.removesuffix("\n"), worktree):
                return f"its state can't be checked: {worktree} is not a working Worktree."
            if _query(worktree, "status", "--porcelain", "--untracked-files=all"):
                return "it has uncommitted changes or untracked files."
            if _query(worktree, "rev-list", "--max-count=1", "HEAD", "--not", "--branches"):
                return "it has commits that no branch contains."
            holder = _holder_of_unbranched_commits(worktree)
            if holder is not None:
                return f"it has commits that no branch contains, held by {holder}."
        except GitError as error:
            return f"its state can't be checked: {error}"
        return None

    def commits_ahead_of_default(self, worktree: str, branch: str) -> int:
        base = self._default_branch_ref(worktree)
        counted = _query(worktree, "rev-list", "--count", f"{base}..refs/heads/{branch}")
        return int(counted.strip())

    def diff_stat(self, worktree: str, branch: str) -> list[FileDiff]:
        base = self._default_branch_ref(worktree)
        listed = _query(
            worktree, "diff", "--numstat", "--no-renames", "-z", f"{base}...refs/heads/{branch}"
        )
        found = []
        for entry in filter(None, listed.split("\0")):
            added, removed, path = entry.split("\t", 2)
            found.append(
                FileDiff(
                    path,
                    int(added) if added.isdigit() else 0,
                    int(removed) if removed.isdigit() else 0,
                )
            )
        return found

    def conflicting_files(
        self, directory: str, branch: str, others: Sequence[str]
    ) -> BranchConflicts:
        version = _git_version(directory)
        if version < MERGE_TREE_VERSION:
            raise GitTooOld(
                f"git {'.'.join(map(str, version))} is older than "
                f"{'.'.join(map(str, MERGE_TREE_VERSION))}."
            )
        tips = self.refs(directory)
        ref = f"refs/heads/{branch}"
        if ref not in tips:
            raise GitError(f"The branch {branch} is gone.")
        base = self._default_branch_ref(directory)  # asks the remote: once, not per branch
        own = _changes(directory, base, ref)
        found: dict[str, list[str]] = {}
        unreadable: list[str] = []
        for other in others:
            other_ref = f"refs/heads/{other}"
            if other_ref not in tips:
                continue
            try:
                if self.commit_contains(directory, tips[ref], tips[other_ref]) or (
                    self.commit_contains(directory, tips[other_ref], tips[ref])
                ):
                    continue  # stacked or combined: one holds the other
                theirs = _changes(directory, base, other_ref)
                same = _Files(own, theirs)
                if not same.any_in_both:
                    continue
                clashing = {
                    path
                    for path in _clashing_files(directory, ref, other_ref)
                    if same.is_in_both(path)
                }
            except GitError:
                unreadable.append(other)
                continue
            if clashing:
                found[other] = sorted(clashing)
        return BranchConflicts(found, unreadable)

    def unmerged_work(
        self, directory: str, own: str | None, others: Sequence[str]
    ) -> dict[str, list[str] | None]:
        tips = self.refs(directory)
        base = self._noted_default_branch_ref(directory)
        own_tip = tips.get(f"refs/heads/{own}")
        found: dict[str, list[str] | None] = {}
        for other in others:
            ref = f"refs/heads/{other}"
            if ref not in tips:
                continue
            try:
                if own_tip is not None and self.commit_contains(directory, own_tip, tips[ref]):
                    continue
                if int(_query(directory, "rev-list", "--count", f"{base}..{ref}")):
                    found[other] = sorted(_changes(directory, base, ref).paths)
            except GitError:
                found[other] = None
        return found

    def branch_head(self, worktree: str, branch: str) -> str:
        return _commit(worktree, f"refs/heads/{branch}")

    def default_branch_conflicts(self, worktree: str, branch: str) -> list[str]:
        version = _git_version(worktree)
        if version < MERGE_TREE_VERSION:
            raise GitTooOld(
                f"git {'.'.join(map(str, version))} is older than "
                f"{'.'.join(map(str, MERGE_TREE_VERSION))}."
            )
        with contextlib.suppress(GitError):  # the default branch the repository knows will do
            self._ask_remote(worktree, "fetch", "--quiet", "--no-recurse-submodules", REMOTE)
        base = self._default_branch_ref(worktree)
        return sorted(_clashing_files(worktree, f"refs/heads/{branch}", base))

    def checked_out_branch(self, worktree: str) -> str | None:
        _check_top(worktree)
        try:
            ref = _query(worktree, "symbolic-ref", "--quiet", "HEAD").strip()
        except _Refused:  # detached
            return None
        return ref.removeprefix("refs/heads/")

    def changed_files(self, directory: str, old: str, new: str) -> list[str]:
        listed = _query(directory, "diff-tree", "-r", "--no-renames", "--name-only", "-z", old, new)
        return sorted(path for path in listed.split("\0") if path)

    def differences(
        self, worktree: str, old: str, new: str, paths: Sequence[str]
    ) -> list[FileDifference]:
        _check_top(worktree)
        return [_difference(worktree, old, new, path) for path in paths]

    def merge_commits(self, worktree: str, commits: Sequence[str]) -> list[str]:
        start = _query(worktree, "rev-parse", "HEAD").strip()
        merged: list[str] = []
        try:
            for commit in commits:
                if not _query(worktree, "rev-list", "--max-count=1", commit, "--not", "HEAD"):
                    continue  # the branch holds it already
                into = _query(worktree, "rev-parse", "HEAD").strip()
                try:
                    _run(
                        worktree,
                        *_identity(worktree),
                        "merge",
                        "--no-edit",
                        commit,
                        timeout_seconds=self._add_timeout_seconds,
                    )
                except _Refused as error:
                    clashing = _query(worktree, "diff", "--name-only", "--diff-filter=U")
                    if paths := clashing.splitlines():
                        raise MergeConflict(commit, into, paths) from error
                    raise
                merged.append(commit)
        except GitError:
            _undo_merges(worktree, start)
            raise
        return merged

    def leave_conflict_open(self, worktree: str, commit: str) -> OpenConflict | None:
        _check_top(worktree)
        commit = _commit(worktree, commit)  # its full id, which tells the closing markers
        into = _commit(worktree, "HEAD")
        if _is_merging(worktree):  # whose files would be taken for this one's, or be undone
            raise GitError(f"A merge is open in {worktree} already.")
        if self.commit_contains(worktree, into, commit):
            return None
        try:
            try:
                _run(
                    worktree,
                    *_identity(worktree),
                    # The user's settings must not resolve files, stash changes away or have other
                    # markers written than the record knows.
                    *("-c", "rerere.enabled=false", "-c", "merge.autoStash=false"),
                    *("-c", "merge.conflictStyle=merge"),
                    *("merge", "--no-edit", commit),
                    timeout_seconds=self._add_timeout_seconds,
                )
                return None
            except _Refused:
                paths = _unmerged_files(worktree)
                if not paths:
                    raise
            markers = {path: _markers_written(worktree, path, into, commit) for path in paths}
            return OpenConflict(
                commit=commit,
                into=into,
                paths=paths,
                tree=self._tree_as_left(worktree),
                markers={path: found for path, found in markers.items() if found},
            )
        except GitError:
            _undo_merges(worktree, into)
            raise

    def finish_conflict(self, worktree: str, conflict: OpenConflict, message: str) -> str:
        made = self._commit_resolution(worktree, conflict, message)
        self._renew_index(worktree, made)
        # Moves the branch and ends the merge, and touches no file.
        self._run_long(worktree, "reset", "--quiet", "--mixed", made)
        return made

    def keep_resolution(
        self, worktree: str, conflict: OpenConflict, message: str, since: str, file: str
    ) -> str:
        made = self._commit_resolution(worktree, conflict, message)
        self.keep_commits(worktree, made, since, file)
        return made

    def keep_commits(self, worktree: str, commit: str, since: str, file: str) -> None:
        try:
            with tempfile.TemporaryFile() as wanted, open(file, "wb") as pack:
                wanted.write(f"{_commit(worktree, commit)}\n^{_commit(worktree, since)}\n".encode())
                wanted.seek(0)
                _run(
                    worktree,
                    *("pack-objects", "--quiet", "--revs", "--stdout"),
                    timeout_seconds=self._add_timeout_seconds,
                    stdin=wanted,
                    stdout=pack,
                )
        except OSError as error:
            raise GitError(f"Could not write {file}: {error}") from error

    def restore_resolution(self, worktree: str, commit: str, file: str) -> None:
        _check_top(worktree)
        head = _commit(worktree, "HEAD")
        try:
            with open(file, "rb") as pack:
                _run(
                    worktree,
                    *("index-pack", "--stdin"),
                    timeout_seconds=self._add_timeout_seconds,
                    stdin=pack,
                )
        except OSError as error:
            raise GitError(f"Could not read {file}: {error}") from error
        if not self.commit_contains(worktree, _commit(worktree, commit), head):
            raise GitError(f"The branch is at {head}, which {commit} does not build on.")
        # Fails if anything of it is missing, before any file is touched.
        self._run_long(worktree, "rev-list", "--objects", "--quiet", commit, "--not", head)
        # It writes the index once the files are there, and moves the branch last.
        self._run_long(worktree, "reset", "--quiet", "--hard", commit)

    def _commit_resolution(self, worktree: str, conflict: OpenConflict, message: str) -> str:
        """Make the merge commit of the files as they are in the Worktree. It changes nothing
        there, and no ref.
        """
        _check_top(worktree)
        head = _commit(worktree, "HEAD")
        if head != conflict.into:
            raise GitError(
                f"The merge of {conflict.commit} began at {conflict.into}, but the branch is at "
                f"{head} now."
            )
        with _scratch_index() as index:
            # Begun from what git left, not from the Worktree's own index, which anyone may have
            # changed. A file tracked there stays tracked, whatever the ignore rules say.
            self._run_long(worktree, "read-tree", conflict.tree, index=index)
            tree = self._write_tree(worktree, index)
        # As a merge does where git is configured to sign every commit.
        signing = ["-S"] if _is_set(worktree, "commit.gpgSign") else []
        return self._run_long(
            worktree,
            *_identity(worktree),
            *("commit-tree", *signing, "-p", conflict.into, "-p", conflict.commit),
            *("-m", message, tree),
        ).strip()

    def merge_made(self, directory: str, tip: str, into: str, commit: str) -> str | None:
        if self.commit_contains(directory, into, commit) or not self.commit_contains(
            directory, tip, commit
        ):
            return None
        if self.commit_contains(directory, commit, into):
            return commit  # a fast-forward
        listed = _query(directory, "rev-list", "--parents", f"{into}..{tip}")
        for line in listed.splitlines():
            made, *parents = line.split()
            if parents == [into, commit]:
                return made
        return None

    def abort_merge(self, worktree: str, commit: str) -> None:
        _check_top(worktree)
        merged = _merged_commit(worktree)
        if merged is None or merged != _commit(worktree, commit):
            return
        _query(worktree, "merge", "--abort")

    def put_back(self, worktree: str, commit: str, branch: str | None = None) -> None:
        try:
            _check_top(worktree)
            target = _commit(worktree, commit)
            ref = f"refs/heads/{branch}"
            if branch is not None and ref not in self.refs(worktree):
                self._run_long(worktree, "update-ref", ref, target)
            brought = _added_by_open_merge(worktree)
            # An ignored file that was added to the index would be deleted as a tracked one.
            self._renew_index(worktree, "HEAD")
            # One the open merge itself brought is to go, though, so it is made a tracked one.
            if brought:
                untracked = self._run_long(worktree, "ls-files", "--others", "-z").split("\0")
                there = sorted(brought.intersection(untracked))
                for start in range(0, len(there), 100):
                    paths = there[start : start + 100]
                    self._run_long(worktree, "--literal-pathspecs", "add", "--force", "--", *paths)
            if branch is not None:
                # Only now, as the files above are those of the commit that was checked out.
                self._run_long(worktree, "symbolic-ref", "HEAD", ref)
            self._run_long(worktree, "reset", "--quiet", "--hard", target)
            # Forced twice: once spares a repository inside the Worktree.
            self._run_long(worktree, "clean", "--quiet", "-d", "--force", "--force")
        except GitError as error:
            logger.exception("Could not put %s back at %s", worktree, commit)
            raise BranchNotRestored(commit) from error

    def _run_long(self, worktree: str, *args: str, index: str | None = None) -> str:
        return _run(worktree, *args, timeout_seconds=self._add_timeout_seconds, index=index)

    def _tree_as_left(self, worktree: str) -> str:
        """The id of a tree holding the files of the Worktree, whose own index is not changed."""
        own = _query(worktree, "rev-parse", "--path-format=absolute", "--git-path", "index")
        with _scratch_index() as index:
            try:
                shutil.copyfile(own.removesuffix("\n"), index)
            except OSError as error:
                raise GitError(f"Could not read the index of {worktree}: {error}") from error
            return self._write_tree(worktree, index)

    def _write_tree(self, worktree: str, index: str) -> str:
        """The id of a tree holding what the index does, with every change git does not ignore."""
        self._run_long(worktree, "add", "--all", index=index)
        return self._run_long(worktree, "write-tree", index=index).strip()

    def _renew_index(self, worktree: str, commit: str) -> None:
        """Make the Worktree's index anew from the commit, with none of the files added to it and
        marks set in it since. An open merge stays open.
        """
        self._run_long(worktree, "read-tree", commit)
        if _is_set(worktree, "core.sparseCheckout"):
            # Marks anew the files that are left out, which would count as deleted.
            self._run_long(worktree, "sparse-checkout", "reapply")
        # So that files that are as the commit has them aren't written again. It exits 1 if some
        # are not.
        _run_to_status(
            worktree,
            *("update-index", "-q", "--refresh"),
            timeout_seconds=self._add_timeout_seconds,
        )

    def push_branch(self, worktree: str, branch: str) -> None:
        ref = f"refs/heads/{branch}"
        # No `--force`, and no `+` in the refspec: only a fast-forward is pushed.
        self._ask_remote(worktree, "push", "--", REMOTE, f"{ref}:{ref}")

    def remove_worktree(self, directory: str, worktree: str, *, discard: bool) -> None:
        if deleted_by_hand(worktree):
            # Only its registration is left, which the Worktree can't lead to any more.
            found = _find_registration(directory, worktree)
            if found is not None:
                _keep_commits(directory, found, QUERY_TIMEOUT_SECONDS, self._ref_timeout_seconds)
                _remove_registered(directory, worktree, discard)
            return
        if discard and _is_gone(os.path.join(worktree, ".git")):
            _delete_without_git_file(directory, worktree)
            return
        repository = _repository_of(worktree)
        if repository is not None:
            _remove_registered(repository, worktree, discard)
            return
        if not discard:
            raise GitError(
                f"{worktree} is not a Worktree of any repository: its repository was moved or "
                "deleted."
            )
        # git can't remove it, and no lock of a repository's holds it.
        try:
            shutil.rmtree(worktree)
        except OSError as error:
            raise GitError(f"Could not delete {worktree}: {error}") from error

    def merge_target(self, worktree: str, branch: str) -> MergeTarget:
        if self._has_origin(worktree):
            ref = self._default_branch_ref(worktree)
            host = _remote_host(_query(worktree, "remote", "get-url", REMOTE).strip())
            return MergeTarget(ref.removeprefix(f"refs/remotes/{REMOTE}/"), True, host)
        _, target = _main_checkout(worktree)
        if target == branch:
            raise MergeRefused(
                "no_target",
                f"The main checkout has the branch {branch} itself checked out, so there is "
                "nothing to merge it into: check out the branch to merge into there.",
            )
        return MergeTarget(target, False)

    def merge_target_commit(self, worktree: str, branch: str) -> str:
        target = self.merge_target(worktree, branch)
        if not target.pushes:
            return _commit(worktree, f"refs/heads/{target.branch}")
        with contextlib.suppress(GitError):
            self._ask_remote(worktree, "fetch", "--quiet", "--no-recurse-submodules", REMOTE)
        return _commit(worktree, f"refs/remotes/{REMOTE}/{target.branch}")

    def merge_branch(self, worktree: str, branch: str, head: str, message: str) -> str:
        version = _git_version(worktree)
        if version < MERGE_TREE_VERSION:
            raise GitTooOld(
                f"git {'.'.join(map(str, version))} is older than "
                f"{'.'.join(map(str, MERGE_TREE_VERSION))}."
            )
        target = self.merge_target(worktree, branch)
        if not target.pushes:
            main, _ = _main_checkout(worktree)
            commit = _merge_commit(main, _commit(main, "HEAD"), head, message)
            return _fast_forward(main, target.branch, commit)
        try:
            self._ask_remote(worktree, "fetch", "--quiet", "--no-recurse-submodules", REMOTE)
        except GitError as error:
            raise MergeRefused(
                "push_failed", f"Could not reach {REMOTE}, so nothing was merged: {error}"
            ) from error
        base = _commit(worktree, f"refs/remotes/{REMOTE}/{target.branch}")
        commit = _merge_commit(worktree, base, head, message)
        try:  # no `--force`, and no `+`: only a fast-forward is pushed
            self._ask_remote(worktree, "push", "--", REMOTE, f"{commit}:refs/heads/{target.branch}")
        except GitError as error:
            raise MergeRefused(
                "push_failed", f"Could not push to {REMOTE}, so nothing was merged: {error}"
            ) from error
        return commit

    def _has_origin(self, directory: str) -> bool:
        try:
            _query(directory, "remote", "get-url", REMOTE)  # git takes no remote's name for a path
        except GitError:
            return False
        return True

    def _base(self, directory: str) -> str:
        """The commit a new branch is to start from: that of the default branch of `origin`,
        just fetched, or else the HEAD of the checkout holding the directory.
        """
        try:
            # Asked first, as git takes the name of no remote for that of a directory.
            _query(directory, "remote", "get-url", REMOTE)
            self._ask_remote(directory, "fetch", "--quiet", "--no-recurse-submodules", REMOTE)
            return _commit(directory, self._default_branch_ref(directory))
        except GitError:
            return _head(directory)

    def _noted_default_branch_ref(self, directory: str) -> str:
        """As `_default_branch_ref`, but `origin` is asked only where the repository has not
        noted its default branch.
        """
        try:
            ref = _query(directory, "symbolic-ref", f"refs/remotes/{REMOTE}/HEAD").strip()
            _commit(directory, ref)  # it may name a branch that is gone
        except GitError:
            return self._default_branch_ref(directory)
        return ref

    def _default_branch_ref(self, directory: str) -> str:
        """The ref that follows the default branch of `origin`: the branch `origin` names now,
        or, if it can't be asked or names none, the one the repository has noted for it.

        With no `origin` it is the branch the main checkout has checked out, as a local ref
        (ADR-0050). Raises GitError if neither is known.
        """
        try:
            listed = self._ask_remote(directory, "ls-remote", "--symref", REMOTE, "HEAD")
        except GitError:
            listed = ""
        named = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", listed, re.MULTILINE)
        if named:
            return f"refs/remotes/{REMOTE}/{named[1]}"
        try:
            return _query(directory, "symbolic-ref", f"refs/remotes/{REMOTE}/HEAD").strip()
        except GitError:
            if self._has_origin(directory):
                raise
        return f"refs/heads/{_main_checkout(directory)[1]}"

    def _ask_remote(self, directory: str, *args: str) -> str:
        return _run(directory, *args, timeout_seconds=self._network_timeout_seconds)

    def _make_directory(self, name: str) -> str:
        """A new, empty directory for a Worktree, which no other call can be given."""
        try:
            os.makedirs(self._worktrees_dir, mode=0o700, exist_ok=True)
            os.chmod(self._worktrees_dir, 0o700)  # whatever the umask, or if it was there
            # Random, so that no Worktree gets the path of an earlier one, which a repository
            # may still have registered though its directory is gone.
            path = os.path.join(os.path.realpath(self._worktrees_dir), f"{name}-{uuid4().hex[:8]}")
            os.mkdir(path)
        except OSError as error:
            raise GitError(f"Could not make a directory for the Worktree: {error}") from error
        return path


@dataclass(frozen=True)
class _Places:
    """Where a directory stands in the checkout holding it."""

    top: str  # the checkout's top directory
    repository: str  # the git directory that all checkouts of the repository share
    folder: str  # the directory, relative to `top`; empty if it is that


@dataclass(frozen=True)
class _Registration:
    """What a repository has registered of one of its checkouts."""

    path: str  # its top directory
    head: str | None = None  # the commit at its HEAD, None if there is none to be had
    branch: str | None = None  # the one it has checked out, None if it has none
    locked: str | None = None  # why it is locked, empty if no reason is given; None if it isn't


def _ignored_by_ancestors(top: str, listed: list[str]) -> set[str]:
    """Of the folders `ignored_paths` lists, those that the rules of the folders above them
    ignore. It also lists a folder whose every file is ignored, by the folder's own `.gitignore`
    perhaps, and such a folder has to be looked in.
    """
    folders = [path for path in listed if path.endswith("/")]
    return {folder.rstrip("/") for folder in _ignoring_sources(top, folders)}


def _ignoring_sources(directory: str, folders: list[str]) -> dict[str, str]:
    """The file whose pattern ignores each folder (a path from the directory, ending in `/`), by
    the folder: the path `git check-ignore -v` gives, relative to the checkout's top unless it is
    absolute. A folder that no pattern ignores is left out.
    """
    sources: dict[str, str] = {}
    for start in range(0, len(folders), 100):
        # git reads each path as a pathspec, where `:/build` is `build` at the top; the `./` has it
        # taken literally (`check-ignore` refuses `--literal-pathspecs`). git gives it back as is.
        batch = {"./" + folder.rstrip("/"): folder for folder in folders[start : start + 100]}
        with tempfile.TemporaryFile() as stdin:
            stdin.write(b"".join(os.fsencode(path) + b"\0" for path in batch))
            stdin.seek(0)
            try:
                found = _run(
                    directory,
                    *("check-ignore", "-v", "-z", "--stdin"),  # `-z` leaves names unquoted
                    timeout_seconds=QUERY_TIMEOUT_SECONDS,
                    stdin=stdin,
                )
            except _Refused as error:
                if str(error) != "git exited with status 1.":
                    raise
                continue  # none of these is ignored
        fields = found.split("\0")
        # Each match is its source, line number, pattern and path. A `!` pattern ignores nothing.
        for source, pattern, path in zip(fields[0::4], fields[2::4], fields[3::4], strict=False):
            if not pattern.startswith("!"):
                sources[batch[path]] = source
    return sources


def _exclude_file(top: str) -> str:
    """The path of the repository's `info/exclude`, whether or not it is there."""
    path = _query(top, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    return path.strip()


def _hash_of(path: str) -> str:
    """A hash of the file's content, or `unreadable` where it can't be read (a link that leads
    nowhere or to a folder, a file with no permissions), so that such a file is no error.
    """
    try:
        with open(path, "rb") as file:
            return hashlib.sha256(file.read()).hexdigest()
    except OSError:
        return "unreadable"


def _places(directory: str) -> _Places:
    """Raises GitError unless the directory is in the checkout of a repository."""
    output = _run(
        directory,
        # The folder first: it is the only one not to be made absolute.
        *("rev-parse", "--show-prefix", "--path-format=absolute"),
        *("--show-toplevel", "--git-common-dir"),
        timeout_seconds=LOCKED_TIMEOUT_SECONDS,
    )
    folder, top, repository = output.split("\n")[:3]
    return _Places(top, repository, folder.rstrip("/"))


def _main_checkout(directory: str) -> tuple[str, str]:
    """The top directory of the main checkout of the repository the directory is in, and the
    branch it has checked out. Raises MergeRefused (no_target) if it is on none.
    """
    listed = _query(directory, "worktree", "list", "--porcelain")
    first = listed.split("\n\n", 1)[0].splitlines()
    path = next((line[len("worktree ") :] for line in first if line.startswith("worktree ")), "")
    if not path or "bare" in first:
        raise GitError("The repository has no main checkout to merge into.")
    branch = next(
        (line[len("branch refs/heads/") :] for line in first if " refs/heads/" in line), ""
    )
    if not branch:
        raise MergeRefused(
            "no_target",
            f"The main checkout {path} is on no branch, so there is nothing to merge into: check "
            "out the branch to merge into there.",
        )
    return path, branch


def _remote_host(url: str) -> str | None:
    """The host a remote's URL names; None for a path on this machine."""
    if "://" in url:
        return urlsplit(url).hostname
    found = re.match(r"^(?:[^@/]+@)?([^/:@]+):(?!//)", url)
    return found[1] if found and not url.startswith(("/", ".")) else None


def _merge_commit(directory: str, ours: str, ref: str, message: str) -> str:
    """A merge commit of the ref onto the commit, with both as parents, built by a trial merge
    that touches no branch, index or checkout. Raises MergeRefused (conflict) if they clash.
    """
    status, printed = _run_to_status(
        directory,
        "merge-tree",
        "--write-tree",
        "--no-messages",
        ours,
        ref,
        timeout_seconds=QUERY_TIMEOUT_SECONDS,
    )
    if status == 1:
        files = sorted(_clashing_files(directory, ours, ref))
        raise MergeRefused(
            "conflict",
            f"The branch conflicts with the target in {', '.join(files)}. Resolve it in a "
            "Session, then merge.",
        )
    if status != 0:
        raise GitError(f"git merge-tree failed with status {status}.")
    tree = printed.split()[0]
    made = _query(
        directory, *_identity(directory), "commit-tree", tree, "-p", ours, "-p", ref, "-m", message
    )
    return made.strip()


def _fast_forward(main: str, branch: str, commit: str) -> str:
    """Move the main checkout, on the branch, to the commit, which holds what it is at. Changes
    to its files that don't overlap are kept. Raises MergeRefused (uncommitted_changes) where git
    would overwrite some, and GitError if it can't be done, as where the branch has moved on.
    """
    status, _, why = _run_to_end(
        main, "merge", "--ff-only", commit, timeout_seconds=WORKTREE_TIMEOUT_SECONDS
    )
    if status == 0:
        return commit
    if status > 0 and "would be overwritten" in why:
        raise MergeRefused(
            "uncommitted_changes",
            f"Nothing was merged: the merge would overwrite uncommitted changes. Commit or stash "
            f"your changes in {main}, then merge. git said: {why}",
        )
    raise GitError(f"Could not merge into {branch} in {main}: {why or f'git exited with {status}'}")


def _same_path(one: str, other: str) -> bool:
    return os.path.realpath(one) == os.path.realpath(other)


def _head(directory: str) -> str:
    """The commit at the HEAD of the checkout holding the directory."""
    try:
        return _commit(directory, "HEAD")
    except GitError as error:
        raise GitError(f"Could not find a commit at HEAD in {directory}: {error}") from error


def _commit(directory: str, ref: str) -> str:
    """The commit the ref leads to."""
    return _query(directory, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def _copy_included_files(directory: str, worktree: str) -> None:
    """Copy into the Worktree the files of the checkout holding the directory that git ignores
    and the `.worktreeinclude` at its top matches, links as links. A file the Worktree already
    has is left. Without a `.worktreeinclude` nothing is copied.

    Raises GitError if a file can't be copied.
    """
    top = _query(directory, "rev-parse", "--path-format=absolute", "--show-toplevel")
    top = top.removesuffix("\n")
    include = os.path.join(top, INCLUDE_FILE)
    if not os.path.isfile(include):
        return
    # git reads both sets of patterns, but only one at a time.
    matched = _ignored_files(top, f"--exclude-from={include}")
    if not matched:
        return
    inside = os.path.join(os.path.realpath(worktree), "")
    for name in sorted(matched & _ignored_files(top, "--exclude-standard")):
        target = os.path.join(worktree, name)
        parent = os.path.dirname(target)
        # A link committed there must not lead the copy elsewhere, as into the main checkout.
        if not os.path.join(os.path.realpath(parent), "").startswith(inside):
            raise GitError(f"Could not copy {name}: it would land outside the Worktree.")
        try:
            os.makedirs(parent, exist_ok=True)
            if not os.path.lexists(target):
                shutil.copy2(os.path.join(top, name), target, follow_symlinks=False)
        except OSError as error:
            raise GitError(f"Could not copy {name} into the Worktree: {error}") from error


def _ignored_files(top: str, patterns: str) -> set[str]:
    """The untracked files of the checkout that the patterns, given as an option of
    `git ls-files`, match: their paths relative to its top directory.
    """
    output = _run(
        top,
        *("ls-files", "-z", "--others", "--ignored", patterns),
        timeout_seconds=WORKTREE_TIMEOUT_SECONDS,
    )
    # A name ending in a slash is a repository inside this one, whose files are its own.
    return {name for name in output.split("\0") if name and not name.endswith("/")}


def _make_branch(
    directory: str,
    branch: str,
    base: str,
    timeout_seconds: float,
    query_timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
) -> str:
    """Make a new branch at the commit, named `branch`, with a number added if that is taken,
    and return its name. Should git not get to its end, as when it takes too long or cdeck is
    interrupted, the branch is removed if it was made, and no other name is tried.
    """
    name, number = branch, 1
    while True:
        if not _is_taken(directory, name, query_timeout_seconds):
            try:
                # The empty old value: only if there is no such branch, even as of this moment.
                ref = f"refs/heads/{name}"
                _run(directory, "update-ref", ref, base, "", timeout_seconds=timeout_seconds)
                return name
            except _Refused:
                # Unless the name turns out to be taken, it failed for another reason.
                if not _is_taken(directory, name, query_timeout_seconds):
                    raise
            except BaseException:
                # It may have made the branch, which was not there when just looked for.
                try:
                    _delete_unused_branch(
                        directory, name, base, timeout_seconds, query_timeout_seconds
                    )
                except GitError:
                    logger.exception("Could not make sure that no branch %s is left", name)
                raise
        number += 1
        name = f"{branch}-{number}"


def _directory_name(branch: str) -> str:
    """What the directory of a Worktree with the branch is named after: the whole branch, as one
    name, but without the prefix of an old one.
    """
    return branch.removeprefix(OLD_BRANCH_PREFIX).replace("/", "-")


def _is_folder_a_branch(directory: str, branch: str, timeout_seconds: float) -> bool:
    """Whether a branch has the name of a folder the branch would be in."""
    parts = branch.split("/")
    folders = [f"refs/heads/{'/'.join(parts[:end])}" for end in range(1, len(parts))]
    if not folders:
        return False
    listed = _run(
        directory,
        *("for-each-ref", "--format=%(refname)", *folders),
        timeout_seconds=timeout_seconds,
    )
    return not set(folders).isdisjoint(listed.splitlines())  # those under them are listed too


def _is_taken(directory: str, branch: str, timeout_seconds: float) -> bool:
    """Whether there is a branch of this name, or one under it, or a Worktree still has such a
    branch checked out.
    """
    return bool(_branch_commits(directory, branch, timeout_seconds)) or _is_checked_out(
        directory, branch, timeout_seconds
    )


def _is_checked_out(directory: str, branch: str, timeout_seconds: float) -> bool:
    """Whether a checkout registered with the repository has the branch checked out."""
    return any(found.branch == branch for found in _registered(directory, timeout_seconds))


def _has_branch(directory: str, branch: str) -> bool:
    ref = f"refs/heads/{branch}"
    # Those under it are listed too.
    return ref in _query(directory, "for-each-ref", "--format=%(refname)", ref).splitlines()


def _find_registration(directory: str, worktree: str) -> _Registration | None:
    """What the repository of the checkout holding the directory has registered of the Worktree.
    None if it has not registered it, or there is no such repository, as when it was moved or
    deleted.

    Raises GitError if that can't be found out.
    """
    if not os.path.isdir(directory):
        return None
    try:
        registered = _registered(directory)
    except _Refused:  # no repository there
        return None
    return next((found for found in registered if _same_path(found.path, worktree)), None)


def _repository_of(worktree: str) -> str | None:
    """The git directory shared by the repository that has the Worktree, given its top directory,
    as found from the Worktree itself; None if it is positively known that no repository has it:
    the git directory its `.git` file names is gone, as when the repository was moved or deleted.

    Raises GitError, with git's reason, if that can't be found out or it is no working Worktree.
    """
    named = _named_git_directory(worktree)
    if named is not None and _is_gone(named):
        return None
    output = _run(
        worktree,
        *("rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"),
        timeout_seconds=QUERY_TIMEOUT_SECONDS,
    )
    top, repository = output.split("\n")[:2]
    # git looks upwards, so a directory that is no Worktree may be inside another checkout.
    if not _same_path(top, worktree):
        raise GitError(f"{worktree} is not a working Worktree.")
    return repository


def _named_git_directory(worktree: str) -> str | None:
    """The git directory the Worktree's `.git` file names, or None if it has no such file or the
    file can't be read.
    """
    try:
        with open(os.path.join(worktree, ".git"), encoding="utf-8") as file:
            first = file.readline()
    except (OSError, UnicodeDecodeError):
        return None
    if not first.startswith("gitdir: "):
        return None
    return os.path.join(worktree, first.removeprefix("gitdir: ").rstrip("\n"))


def _remove_registered(directory: str, worktree: str, discard: bool) -> None:
    """Have the repository of the directory, which has the Worktree registered, remove it."""
    # Forced once at most: twice would remove a locked one.
    force = ["--force"] if discard else []
    _run(
        directory,
        *("worktree", "remove", *force, "--", worktree),
        timeout_seconds=WORKTREE_TIMEOUT_SECONDS,
    )


def _unregister_gone(
    directory: str, path: str, timeout_seconds: float, ref_timeout_seconds: float
) -> None:
    """Remove the repository's registration of the Worktree at the path, if it has one and the
    directory is gone, keeping its commits first (see `_keep_commits`). A locked one is refused.
    """
    if not deleted_by_hand(path):
        return
    for found in _registered(directory, timeout_seconds):
        if _same_path(found.path, path):
            _keep_commits(directory, found, timeout_seconds, ref_timeout_seconds)
            _unregister(directory, found.path, timeout_seconds)


def _unregister_gone_holders(
    directory: str, branch: str, worktrees_dir: str, ref_timeout_seconds: float
) -> None:
    """Remove the repository's registration of each Worktree that has the branch checked out, or
    uses it in a rebase or bisect, whose directory is gone and lies in `worktrees_dir`, and that
    isn't locked, keeping its commits first (see `_keep_commits`).
    """
    inside = os.path.join(os.path.realpath(worktrees_dir), "")
    for found in _registered(directory):
        ours = os.path.realpath(found.path).startswith(inside)
        if not ours or found.locked is not None or not _is_gone(found.path):
            continue
        if found.branch == branch or _is_rebasing_or_bisecting(directory, found, branch):
            _keep_commits(directory, found, QUERY_TIMEOUT_SECONDS, ref_timeout_seconds)
            _unregister(directory, found.path, QUERY_TIMEOUT_SECONDS)


def _is_rebasing_or_bisecting(directory: str, found: _Registration, branch: str) -> bool:
    """Whether git takes the registered Worktree, its HEAD detached, to use the branch, as that
    is being rebased or bisected there. False, and logged, if that can't be found out: should
    git be able to tell, it refuses to check the branch out elsewhere.
    """
    if found.branch is not None:
        return False
    try:
        for own in _own_git_directories(directory, found.path, QUERY_TIMEOUT_SECONDS):
            names = ["rebase-merge/head-name"]
            if not os.path.exists(os.path.join(own, "rebase-apply", "applying")):  # not `git am`
                names.append("rebase-apply/head-name")
            if os.path.exists(os.path.join(own, "BISECT_LOG")):
                names.append("BISECT_START")
            for name in names:
                held = _read_if_there(os.path.join(own, name))
                if held is not None and held.rstrip("\n").removeprefix("refs/heads/") == branch:
                    return True
    except GitError:
        logger.warning(
            "Could not find out whether the deleted Worktree %s uses the branch %s",
            found.path,
            branch,
            exc_info=True,
        )
    return False


def _keep_commits(
    directory: str, found: _Registration, timeout_seconds: float, ref_timeout_seconds: float
) -> None:
    """Keep the commits that the registration of a deleted Worktree may alone hold, before it is
    removed: its HEAD commit, the one a rebase or bisect in it began at, and the autostash of a
    rebase or merge. Each that no local branch contains gets a new branch, named after the
    Worktree's directory.

    Raises GitError if the registration is locked, as it is then not to be removed, or if what it
    holds can't be found out or kept. The message then says how to remove it by hand.
    """
    if found.locked is not None:
        raise _locked(found)
    own_directories: list[str] = []
    try:
        own_directories = _own_git_directories(directory, found.path, timeout_seconds)
        # Each commit, what its branch's name is to end in, and where git names it.
        held: list[tuple[str, str, str]] = []
        head_file = os.path.join(own_directories[0], "HEAD")
        if found.head is not None:
            held.append((found.head, "rescued", head_file))
        elif found.branch is None:  # on a branch without a commit it would hold none
            raise GitError(f"No commit can be read from {head_file}.")
        for own in own_directories:
            for commit, source in _starting_commits(directory, own, timeout_seconds):
                held.append((commit, "rescued", source))
            for commit, source in _autostashes(directory, own, timeout_seconds):
                held.append((commit, "autostash", source))
        for commit, kind, source in held:
            try:
                # Asked one at a time: a branch just made may contain the next.
                if not _is_on_no_branch(directory, commit, timeout_seconds):
                    continue
                name = _make_branch(
                    directory,
                    f"{RESCUE_PREFIX}{os.path.basename(found.path)}-{kind}",
                    commit,
                    ref_timeout_seconds,
                    timeout_seconds,
                )
            except GitError as error:
                raise GitError(f"The commit {commit}, named by {source}: {error}") from error
            logger.warning(
                "Kept the commit %s of the deleted Worktree %s on the new branch %s",
                commit,
                found.path,
                name,
            )
    except GitError as error:
        records = f" ({', '.join(own_directories)})" if own_directories else ""
        # Not `worktree prune`, which would remove others' too.
        command = shlex.join(["git", "-C", directory, "worktree", "remove", found.path])
        why = str(error).rstrip(".")
        raise GitError(
            f"Could not keep the commits of the deleted Worktree {found.path}, so git's "
            f"registration of it is left: {why}. To remove it by hand, first save what you need "
            f"of git's records of it{records}, as with `git branch <name> <commit>`, then run "
            f"`{command}`."
        ) from error


def _holder_of_unbranched_commits(worktree: str) -> str | None:
    """What in the Worktree, its HEAD aside, holds a commit that no local branch contains, as the
    user is to be told; None if nothing does. These are the places that go with the Worktree,
    pseudo-refs such as `ORIG_HEAD` aside, which ordinary commands leave behind.

    Raises GitError if that can't be found out.
    """
    own = _query(worktree, "rev-parse", "--absolute-git-dir").removesuffix("\n")
    for holder, find in (
        ("the autostash of a rebase or merge", _autostashes),
        ("the start of a rebase or bisect in progress", _starting_commits),
    ):
        for commit, _ in find(worktree, own, QUERY_TIMEOUT_SECONDS):
            if _is_on_no_branch(worktree, commit, QUERY_TIMEOUT_SECONDS):
                return holder
    # Run in the Worktree, these match its own refs only. A ref to no commit is passed over.
    globs = [f"--glob=refs/{kind}/*" for kind in ("worktree", "rewritten", "bisect")]
    if _query(worktree, "rev-list", "--max-count=1", *globs, "--not", "--branches"):
        return "a ref of the Worktree's own"
    return None


def _is_on_no_branch(directory: str, commit: str, timeout_seconds: float) -> bool:
    """Whether no local branch contains the commit."""
    return bool(
        _run(
            directory,
            *("rev-list", "--max-count=1", commit, "--not", "--branches"),
            timeout_seconds=timeout_seconds,
        )
    )


def _own_git_directories(directory: str, path: str, timeout_seconds: float) -> list[str]:
    """The git directories the repository keeps for its registration of the Worktree at the path,
    where the state of that Worktree is.

    Raises GitError if none can be found.
    """
    common = _run(
        directory,
        *("rev-parse", "--path-format=absolute", "--git-common-dir"),
        timeout_seconds=timeout_seconds,
    )
    parent = os.path.join(common.removesuffix("\n"), "worktrees")
    try:
        names = os.listdir(parent)
    except OSError as error:
        raise GitError(f"Could not look into {parent}: {error}") from error
    found = []
    for name in names:
        own = os.path.join(parent, name)
        try:
            named = _read_if_there(os.path.join(own, "gitdir"))
        except GitError:  # of another Worktree, unless none is found
            continue
        # It names the Worktree's `.git` file, which may be relative to the directory it is in.
        if named is not None:
            top = os.path.dirname(os.path.join(own, named.rstrip("\n")))
            if _same_path(top, path):
                found.append(own)
    if not found:
        raise GitError(f"Could not find git's own directory for the Worktree {path}.")
    return found


def _starting_commits(directory: str, own: str, timeout_seconds: float) -> list[tuple[str, str]]:
    """The commits that a rebase or bisect in the Worktree whose git directory is `own` began at,
    to be gone back to, each with the file that names it.

    Raises GitError if that can't be found out.
    """
    names = ["rebase-merge/orig-head", "BISECT_START"]
    if not os.path.exists(os.path.join(own, "rebase-apply", "applying")):  # not `git am`
        names.append("rebase-apply/orig-head")
    found = []
    for name in names:
        file = os.path.join(own, name)
        text = _read_if_there(file)
        if text is None:
            continue
        # A bisect begun on a branch names that instead.
        if name == "BISECT_START" and text.strip() and not _is_commit_id(text.strip()):
            continue
        found.append((_named_commit(directory, file, text, timeout_seconds), file))
    return found


def _autostashes(directory: str, own: str, timeout_seconds: float) -> list[tuple[str, str]]:
    """The commits holding what a rebase or merge stashed away in the Worktree whose git
    directory is `own`, to be applied again at its end, each with the file or ref that names it.

    Raises GitError if that can't be found out.
    """
    found = []
    for name in ("rebase-merge/autostash", "rebase-apply/autostash", "MERGE_AUTOSTASH"):
        source = os.path.join(own, name)
        text = _read_if_there(source)
        if text is None and name == "MERGE_AUTOSTASH":
            # It is a ref, which a repository may keep in other than a file.
            source = f"worktrees/{os.path.basename(own)}/{name}"
            try:
                listed = _run(
                    directory, "rev-parse", "--revs-only", source, timeout_seconds=timeout_seconds
                )
            except GitError as error:
                raise GitError(f"Could not read the ref {source}: {error}") from error
            text = listed or None
        if text is not None:
            found.append((_named_commit(directory, source, text, timeout_seconds), source))
    return found


def _is_commit_id(text: str) -> bool:
    """Whether the text is a commit's full object name."""
    return re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", text) is not None


def _named_commit(directory: str, source: str, text: str, timeout_seconds: float) -> str:
    """The commit that `text`, as read from `source`, names.

    Raises GitError if it names none the repository has.
    """
    commit = text.strip()
    if not _is_commit_id(commit):
        raise GitError(f"{source} names no commit.")
    try:
        _run(
            directory,
            *("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"),
            timeout_seconds=timeout_seconds,
        )
    except GitError as error:
        raise GitError(
            f"The commit {commit}, named by {source}, can't be looked up: {error}"
        ) from error
    return commit


def _read_if_there(path: str) -> str | None:
    """What the file holds, or None if there is no such file.

    Raises GitError if it can't be read.
    """
    try:
        with open(path, "rb") as file:
            return os.fsdecode(file.read())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise GitError(f"Could not read {path}: {error}") from error


def _locked(found: _Registration) -> GitError:
    reason = f" ({found.locked})" if found.locked else ""
    return GitError(
        f"{found.path} is a locked Worktree{reason}: unlock it with `git worktree unlock` first."
    )


def _unregister(directory: str, path: str, timeout_seconds: float) -> None:
    """Remove the registration of a Worktree, listed as `path`, whose directory is gone."""
    # Not `worktree prune`, which would remove others' too, and not forced.
    _run(directory, "worktree", "remove", "--", path, timeout_seconds=timeout_seconds)


def _delete_without_git_file(directory: str, worktree: str) -> None:
    """Delete a Worktree that has no `.git` file, and its registration, if the repository of the
    checkout holding the directory vouches for it: it has exactly this path registered and not
    locked.
    """
    refused = f"{worktree} has no .git file, and the repository at {directory}"
    try:
        registered = _registered(directory)
    except GitError as error:
        raise GitError(
            f"{refused} can't be asked about it, so it has to be deleted by hand: {error}"
        ) from error
    found = next((found for found in registered if found.path == worktree), None)
    if found is None:
        raise GitError(
            f"{refused} does not have it registered as a Worktree, so it has to be deleted by hand."
        )
    if found.locked is not None:
        raise _locked(found)
    # git won't remove such a directory itself.
    try:
        shutil.rmtree(worktree)
    except OSError as error:
        raise GitError(f"Could not delete {worktree}: {error}") from error
    _unregister(directory, worktree, WORKTREE_TIMEOUT_SECONDS)


def _delete_unused_branch(
    directory: str,
    branch: str,
    base: str,
    timeout_seconds: float,
    query_timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
) -> None:
    """Delete the branch if it is there, still where it began and checked out nowhere."""
    unmoved = _branch_commits(directory, branch, query_timeout_seconds) == [base]
    if unmoved and not _is_checked_out(directory, branch, query_timeout_seconds):
        # Naming the commit: only if the branch is there still, even as of this moment.
        ref = f"refs/heads/{branch}"
        _run(directory, "update-ref", "-d", ref, base, timeout_seconds=timeout_seconds)


def _branch_commits(directory: str, branch: str, timeout_seconds: float) -> list[str]:
    """The commits of the branch of this name and of those under it."""
    ref = f"refs/heads/{branch}"
    listed = _run(
        directory, "for-each-ref", "--format=%(objectname)", ref, timeout_seconds=timeout_seconds
    )
    return listed.split()


def _registered(
    directory: str, timeout_seconds: float = QUERY_TIMEOUT_SECONDS
) -> list[_Registration]:
    """Each checkout registered with the repository."""
    found: list[_Registration] = []
    listed = _run(directory, "worktree", "list", "--porcelain", timeout_seconds=timeout_seconds)
    for line in listed.split("\n"):
        field, _, value = line.partition(" ")
        if field == "worktree":
            found.append(_Registration(value))
        elif field == "HEAD" and value.strip("0"):  # all zeros stands for no commit
            found[-1] = replace(found[-1], head=value)
        elif field == "branch":
            found[-1] = replace(found[-1], branch=value.removeprefix("refs/heads/"))
        elif field == "locked":
            found[-1] = replace(found[-1], locked=value)
    return found


def _remove(worktree: NewWorktree, *, force: int, ref_timeout_seconds: float) -> None:
    """Remove a Worktree of an attempt, `path` empty if it got no directory, and its branch if
    that was made for it, is still where it began and no other Worktree has it. `force` is how
    many times git is told to. Never raises.
    """
    directory, path = worktree.directory, worktree.path
    try:
        if path and any(_same_path(found.path, path) for found in _registered(directory)):
            _run(
                directory,
                *("worktree", "remove", *["--force"] * force, "--", path),
                timeout_seconds=WORKTREE_TIMEOUT_SECONDS,
            )
        if path and os.path.lexists(path):  # never registered, or git has left it
            shutil.rmtree(path)
        if worktree.base is not None:
            _delete_unused_branch(directory, worktree.branch, worktree.base, ref_timeout_seconds)
    except (GitError, OSError):
        logger.exception(
            "Could not remove all of the unused Worktree %s on the branch %s",
            path,
            worktree.branch,
        )


def _identity(directory: str) -> list[str]:
    """Options that give a merge commit an author where git has none configured."""
    try:
        _query(directory, "config", "user.name")
        _query(directory, "config", "user.email")
    except GitError:
        return ["-c", "user.name=cdeck", "-c", "user.email=cdeck@localhost"]
    return []


def _undo_merges(worktree: str, start: str) -> None:
    """Put the branch back at `start`, ending a merge that stopped half way first. Files that were
    changed and not committed are kept: if they are in the way, nothing is reset, and that is
    logged and raised as `BranchNotRestored`.
    """
    with contextlib.suppress(GitError):
        _query(worktree, "merge", "--abort")
    try:
        _query(worktree, "reset", "--keep", start)
    except GitError as error:
        logger.exception("Could not put %s back at %s after a merge failed", worktree, start)
        raise BranchNotRestored(start) from error


def _check_top(worktree: str) -> None:
    """Raises GitError unless the directory is the top one of a working checkout. git looks upwards,
    so in any other it would work on the checkout around it.
    """
    if _repository_of(worktree) is None:
        raise GitError(f"{worktree} is not a Worktree of any repository.")


# How the lines of a patch begin that only name the file.
_NAMING_LINES = ("diff --git ", "index ", "--- ", "+++ ")


def _difference(worktree: str, old: str, new: str, path: str) -> FileDifference:
    # Nothing the user or the repository configured may run or change what is written.
    patch = _query(
        worktree,
        *("--literal-pathspecs", "diff-tree", "-r", "-p", "--no-renames", "--no-color"),
        *("--no-ext-diff", "--no-textconv", old, new, "--", path),
    )
    if not patch:
        return FileDifference(
            path, "same" if _has_file(worktree, new, path) else "absent", False, ""
        )
    shown: list[str] = []
    heading = True
    # A line of the file's content begins with one of ` +-`, so none is taken for a heading.
    added = deleted = binary = False
    for line in patch.removesuffix("\n").split("\n"):
        if line.startswith("diff --git "):  # twice for a file that became a link
            heading = True
        elif line.startswith("@@"):
            heading = False
        if heading:
            added |= line.startswith("new file mode ")
            deleted |= line.startswith("deleted file mode ")
            binary |= line.startswith("Binary files ")
            if line.startswith(_NAMING_LINES):
                continue
        shown.append(line)
    change: Literal["changed", "added", "deleted"] = "changed"
    if added != deleted:
        change = "added" if added else "deleted"
    # Bytes that are no UTF-8 can't be sent on.
    text = os.fsencode("\n".join(shown)).decode("utf-8", "replace")
    return FileDifference(path, change, binary, "" if binary else text)


def _has_file(worktree: str, commit: str, path: str) -> bool:
    try:
        _query(worktree, "cat-file", "-e", f"{commit}:{path}")
    except _Refused:
        return False
    return True


def _lines_at(worktree: str, commit: str, path: str) -> Counter[str]:
    """How many times each line is in the file as of the commit, none if it has no such file."""
    try:
        content = _query(worktree, "cat-file", "blob", f"{commit}:{path}")
    except _Refused:
        return Counter()
    return Counter(_lines(os.fsencode(content)))


def _is_merging(worktree: str) -> bool:
    """Whether a merge is open in the Worktree, or files in Conflict are left in its index."""
    return _merged_commit(worktree) is not None or bool(_unmerged_files(worktree))


def _merged_commit(worktree: str) -> str | None:
    """The commit that the merge open in the Worktree is merging, None if none is open."""
    try:
        return _query(worktree, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").strip()
    except _Refused:
        return None


def _unmerged_files(worktree: str) -> list[str]:
    """The files in Conflict, as the Worktree's index has them."""
    listed = _query(worktree, "diff", "--name-only", "--diff-filter=U", "-z")
    return [path for path in listed.split("\0") if path]


def _added_by_open_merge(worktree: str) -> set[str]:
    """The files that the commit being merged in the Worktree has added since it left the branch.
    Empty if no merge is open.
    """
    merged = _merged_commit(worktree)
    if merged is None:
        return set()
    listed = _query(
        worktree,
        *("diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", f"HEAD...{merged}"),
    )
    return {path for path in listed.split("\0") if path}


@contextlib.contextmanager
def _scratch_index() -> Iterator[str]:
    """The path for an index of cdeck's own, which is gone afterwards."""
    with tempfile.TemporaryDirectory(prefix="cdeck-index-") as directory:
        yield os.path.join(directory, "index")


def _is_set(directory: str, setting: str) -> bool:
    """Whether git's config turns the setting on there."""
    try:
        return _query(directory, "config", "--type=bool", setting).strip() == "true"
    except _Refused:  # it says nothing of it
        return False


def _lines(content: bytes) -> list[str]:
    """The lines of a file, without their ends, be those Unix's or Windows's."""
    return [line.removesuffix("\r") for line in os.fsdecode(content).split("\n")]


def _markers_written(worktree: str, path: str, into: str, commit: str) -> dict[str, int]:
    """The conflict marker lines that merging the commit onto the commit `into` wrote into the
    file, each with how many lines reading the same are not the merge's. Empty if it wrote none.

    The closing markers name the commit's full id, which no file of that commit or of one before it
    can hold. So there is one Conflict for each that our side did not have, and each has one opening
    and one dividing marker too, however many lines of the file look like those.
    """
    file = os.path.join(worktree, path)
    if os.path.islink(file) or not os.path.isfile(file):
        return {}
    try:
        with open(file, "rb") as opened:
            lines = _lines(opened.read())
    except OSError as error:
        raise GitError(f"Could not read {file}: {error}") from error
    counts = Counter(lines)
    # git may write longer markers than usual, and ends them in the file's path on a side if that
    # differs between the sides.
    closing = {
        text: found
        for text in counts
        if (found := re.fullmatch(f"(>+) {commit}(:.*)?", text, re.DOTALL))
    }
    written: dict[str, int] = {}
    for text, found in closing.items():
        size = len(found[1])
        opening = "<" * size + " HEAD"
        our_path = path
        if found[2] is not None:
            opening = next((line for line in lines if line.startswith(f"{opening}:")), opening)
            our_path = opening.partition(":")[2] or path
        # Not from the index: for a file both sides renamed, that has markers of this merge in it.
        conflicts = counts[text] - _lines_at(worktree, into, our_path)[text]
        if conflicts <= 0:
            continue
        for marker in (opening, "=" * size, text):
            written[marker] = max(counts[marker] - conflicts, 0)
    return written


def _query(directory: str, *args: str) -> str:
    return _run(directory, *args, timeout_seconds=QUERY_TIMEOUT_SECONDS)


def _git_version(directory: str) -> tuple[int, int]:
    """The major and minor version of the git on the `PATH`, as it says."""
    said = _query(directory, "version")
    found = re.match(r"git version (\d+)\.(\d+)", said)
    if found is None:
        raise GitError(f"Could not tell git's version from: {said.strip()[:100]}")
    return int(found[1]), int(found[2])


@dataclass(frozen=True)
class _Changes:
    """What a ref changes against the base: the paths it touches, and the pairs of paths it
    renamed or copied, as (old, new).
    """

    paths: set[str]
    renames: list[tuple[str, str]]


class _Files:
    """The files two refs change, a renamed file being one file under both its names."""

    def __init__(self, own: _Changes, other: _Changes) -> None:
        self._parent: dict[str, str] = {}
        for old, new in [*own.renames, *other.renames]:
            self._join(old, new)
        self._own = {self._root(path) for path in own.paths}
        self._other = {self._root(path) for path in other.paths}

    @property
    def any_in_both(self) -> bool:
        return bool(self._own & self._other)

    def is_in_both(self, path: str) -> bool:
        return self._root(path) in self._own & self._other

    def _root(self, path: str) -> str:
        while (parent := self._parent.get(path, path)) != path:
            path = parent
        return path

    def _join(self, one: str, other: str) -> None:
        self._parent[self._root(one)] = self._root(other)


def _changes(directory: str, base: str, ref: str) -> _Changes:
    """What the ref changes against the base, from where it left it, renames found."""
    listed = _query(
        directory, "diff", "--name-status", "--find-renames", "-z", f"{base}...{ref}"
    ).split("\0")
    paths: set[str] = set()
    renames: list[tuple[str, str]] = []
    i = 0
    while i < len(listed) and listed[i]:
        status = listed[i][0]
        if status in "RC":  # the status, then the old path and the new one
            old, new = listed[i + 1], listed[i + 2]
            paths |= {old, new}
            renames.append((old, new))
            i += 3
        else:
            paths.add(listed[i + 1])
            i += 2
    return _Changes(paths, renames)


def _clashing_files(directory: str, ref: str, other: str) -> set[str]:
    """The files in which a trial merge of the two refs conflicts, none if it merges cleanly.

    `git merge-tree` exits 1 for a conflict and above 1 for an error.
    """
    status, printed = _run_to_status(
        directory,
        "merge-tree",
        "--write-tree",
        "--name-only",
        "--no-messages",
        "-z",
        ref,
        other,
        timeout_seconds=QUERY_TIMEOUT_SECONDS,
    )
    if status == 0:
        return set()
    if status != 1:
        raise GitError(f"git merge-tree failed with status {status}.")
    # The tree's id, then each path, each ended by a NUL; messages, if any came, after an empty
    # field.
    fields = printed.split("\0")[1:]
    return set(fields[: fields.index("")] if "" in fields else fields)


def _run(
    directory: str,
    *args: str,
    timeout_seconds: float,
    index: str | None = None,
    stdin: IO[bytes] | None = None,
    stdout: IO[bytes] | None = None,
) -> str:
    """What `git` prints when run in the directory with these arguments, on the index file at the
    path `index`, if given, instead of the checkout's own. It reads the file `stdin`, if given, and
    nothing otherwise. With a file `stdout` it prints there, and this is empty.

    Raises GitError if it can't be run, fails, or takes longer than this.
    """
    status, printed, why = _run_to_end(
        directory,
        *args,
        timeout_seconds=timeout_seconds,
        index=index,
        stdin=stdin,
        stdout=stdout,
    )
    if status != 0:
        # A negative status is that of a git ended by a signal, before it was through.
        failure = _Refused if status > 0 else GitError
        raise failure(why or f"git exited with status {status}.")
    return printed


def _run_to_status(directory: str, *args: str, timeout_seconds: float) -> tuple[int, str]:
    """The exit status of `git` run in the directory with these arguments, and what it printed.

    Raises GitError if it can't be run, is ended by a signal, or takes longer than this.
    """
    status, printed, why = _run_to_end(directory, *args, timeout_seconds=timeout_seconds)
    if status < 0:
        raise GitError(why or f"git exited with status {status}.")
    return status, printed


def _run_to_end(
    directory: str,
    *args: str,
    timeout_seconds: float,
    index: str | None = None,
    stdin: IO[bytes] | None = None,
    stdout: IO[bytes] | None = None,
) -> tuple[int, str, str]:
    """The exit status of `git`, what it printed and, if it failed, why. `index`, `stdin` and
    `stdout` are as in `_run`.

    Raises GitError if it can't be run or takes longer than this.
    """
    if not os.path.isdir(directory):
        raise GitError(f"The directory {directory} does not exist.")
    environment = _environment()
    if index is not None:
        environment["GIT_INDEX_FILE"] = index
    # To files rather than pipes: whatever a hook leaves running must not keep cdeck waiting.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(
                ["git", *args],
                cwd=directory,
                env=environment,
                stdin=subprocess.DEVNULL if stdin is None else stdin,
                stdout=out if stdout is None else stdout,
                stderr=err,
                # No terminal to prompt on, and a process group by which all it starts can be
                # ended.
                start_new_session=True,
            )
        except FileNotFoundError as error:
            raise GitError("git is not installed or not on cdeck's PATH.") from error
        except OSError as error:
            raise GitError(f"Could not run git: {error}") from error
        try:
            status = process.wait(timeout_seconds)
        except subprocess.TimeoutExpired as error:
            raise GitError(f"git did not finish within {timeout_seconds} s.") from error
        finally:
            if process.returncode is None:
                _end(process)
        out.seek(0)
        err.seek(0)
        why = " ".join(os.fsdecode(err.read()).split())[-MAX_ERROR_CHARACTERS:] if status else ""
        return status, os.fsdecode(out.read()), why


def _end(process: subprocess.Popen[bytes]) -> None:
    """End a git and whatever it started, giving it a moment to clean up."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(KILL_SECONDS)
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _environment() -> dict[str, str]:
    """cdeck's environment, as git is to get it: without the variables that would point it
    elsewhere or configure it, as a git hook running cdeck would set, and asking for nothing.
    """
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["SSH_ASKPASS_REQUIRE"] = "never"
    return environment
