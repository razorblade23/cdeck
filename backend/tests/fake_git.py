import contextlib
import difflib
import hashlib
import json
import os
import shutil
from collections.abc import Callable, Collection, Container, Sequence
from dataclasses import dataclass
from itertools import count
from pathlib import Path, PurePosixPath

from cdeck.git import (
    BranchConflicts,
    BranchNotRestored,
    FileDiff,
    FileDifference,
    GitCli,
    GitError,
    GitTooOld,
    MergeConflict,
    MergeRefused,
    MergeTarget,
    NewWorktree,
    OpenConflict,
    deleted_by_hand,
)


@dataclass
class _Repository:
    head: str  # the commit at the main checkout's HEAD
    folders: set[str]  # those a commit holds, relative to the top directory
    branch: str = "main"  # checked out in the main checkout


class FakeGit:
    """An in-memory git over real directories. A test says which directories are repositories,
    then looks at the Worktrees and branches made of them.

    As with the real one, a Worktree is a directory holding a `.git` file, and without that file
    it is broken.
    """

    def __init__(self, worktrees_directory: Path) -> None:
        self.worktrees_directory = worktrees_directory.resolve()
        # Each repository by the top directory of its main checkout.
        self._repositories: dict[Path, _Repository] = {}
        # The commit of each branch, by the repository and the branch's name.
        self.branches: dict[tuple[Path, str], str] = {}
        # The commit of each tag, by the repository and the tag's name.
        self.tags: dict[tuple[Path, str], str] = {}
        # The commit of the default branch of `origin` as the repository has it noted, by the
        # repository; one left out has no `origin`.
        self.origin_defaults: dict[Path, str] = {}
        # The repository and branch of each Worktree, by its top directory.
        self.worktrees: dict[Path, tuple[Path, str]] = {}
        self.locked: set[Path] = set()  # Worktrees locked as by `git worktree lock`
        self._numbers = count(1)
        # Every Worktree ever added, in order, those discarded since included.
        self.added: list[NewWorktree] = []
        # Set to make every new Worktree fail with this message.
        self.add_failure: str | None = None
        # Called once, as a Worktree is about to be added.
        self.during_add: Callable[[], object] | None = None
        # Called once, as a Worktree is about to be discarded.
        self.during_discard: Callable[[], object] | None = None
        # Every Worktree `remove_worktree` removed or deleted, in order.
        self.removed: list[Path] = []
        # Set to make every `remove_worktree` fail with this message.
        self.remove_failure: str | None = None
        # What `remove_worktree` raises for a Worktree, by its top directory, as an unexpected
        # error would be.
        self.remove_crashes: dict[Path, Exception] = {}
        # Called once, as `remove_worktree` is about to remove a Worktree.
        self.during_remove: Callable[[], object] | None = None
        # Set to make every read of the ignore rules fail with this message.
        self.ignore_failure: str | None = None
        # The paths, from a Worktree's top, that count as tracked, so that no ignore rule ignores
        # them.
        self.tracked: set[str] = set()
        # Set to make every Worktree's state unable to be checked, for this reason.
        self.unchecked_failure: str | None = None
        # Called once, as a Worktree is about to be checked for unfinished work.
        self.during_check: Callable[[], object] | None = None
        # Runs once, as the next push begins.
        self.during_push: Callable[[], object] | None = None
        # Called once, as commits are about to be merged into a Worktree.
        self.during_merge: Callable[[], object] | None = None
        # The commit each branch began at, by the repository and the branch's name.
        self._began_at: dict[tuple[Path, str], str] = {}
        # Every branch pushed, in order, as (the Worktree's top directory, the branch).
        self.pushed: list[tuple[str, str]] = []
        self.pushed_heads: dict[str, str] = {}  # where each branch was pushed
        # What each branch changes against the default branch, by the repository and the branch's
        # name; a branch left out changes nothing.
        self.diffs: dict[tuple[Path, str], list[FileDiff]] = {}
        # Set to make every diff-stat read fail with this message.
        self.diff_failure: str | None = None
        # The files two branches of a repository clash in, by the repository and the two branches'
        # names, in either order.
        self.clashes: dict[tuple[Path, str, str], list[str]] = {}
        # The files a branch clashes in with the default branch, by the repository and the branch.
        self.default_clashes: dict[tuple[Path, str], list[str]] = {}
        # Set to have the check for conflicts with the default branch fail with this message.
        self.default_conflict_failure: str | None = None
        # Set to have the check for conflicting branches find git too old, or fail with a message.
        self.git_is_old = False
        self.conflict_check_failure: str | None = None
        # The branches the check for conflicts can't read.
        self.unreadable_branches: set[str] = set()
        # Every call of that check, as (the directory, the branch, the others).
        self.conflict_checks: list[tuple[str, str, list[str]]] = []
        # Set to make every read of the differences of files fail with this message.
        self.difference_failure: str | None = None
        # Set to make every push fail with this message.
        self.push_failure: str | None = None
        # Where a local merge goes, by the repository; a repository left out has `main`, made in
        # its main checkout.
        self.merge_targets: dict[Path, MergeTarget] = {}
        # Set to make every look for where a local merge goes fail, or make every local merge
        # refuse, with this.
        self.merge_target_failure: GitError | None = None
        self.merge_refusal: MergeRefused | None = None
        # Every local merge, in order, as (the Worktree's top directory, the branch, its commit,
        # the message of the merge commit).
        self.local_merges: list[tuple[str, str, str, str]] = []
        # Set to have every new Worktree's branch get a commit as the Worktree is made, as the
        # Agent step that works in it would commit.
        self.commits_on_add = False
        # Set to have the branch of a Worktree get a commit as each Agent step that changes
        # files begins in it, as the Agent would commit what it does: after the work that began a
        # Child Run on its blockers' branches was merged in, not as the Worktree was made.
        self.agent_commits = False
        # The commit each commit made on a Worktree's branch followed, by that commit.
        self._parents: dict[str, str] = {}
        # The commit a merge commit joined to the one it followed, by the merge commit.
        self._joined: dict[str, str] = {}
        # Set, by commit, to the files that clash when a merge of that commit is to make a merge
        # commit, which then fails as a conflict does, or is left open by `leave_conflict_open`.
        self.conflicts: dict[str, list[str]] = {}
        # Every commit merged, in order, as (the Worktree's top directory, the commit).
        self.merged: list[tuple[str, str]] = []
        # The message of each commit `finish_conflict` made, by the commit.
        self.messages: dict[str, str] = {}
        # Set to make every merge fail with this message.
        self.merge_failure: str | None = None
        # Set to an exception to have a merge that succeeded raise it all the same, as cdeck
        # stopping right after git merged would leave it.
        self.crash_after_merge: Exception | None = None
        # Set to a commit to make every merge fail as one whose branch could not be put back at
        # it.
        self.merge_failure_leaves_branch_unrestored: str | None = None
        # Set to make every `put_back` fail, having changed nothing.
        self.put_back_fails = False
        # Set to make every `keep_resolution` fail with this message.
        self.keep_failure: str | None = None
        # An exception that the next call of `restore_resolution` raises once its work is done, as
        # cdeck stopping right then would leave it, by the name `restore_resolution`, or
        # `restore_files` for the files written and the branch not moved yet.
        self.crash_after: dict[str, Exception] = {}
        # The Worktrees, by their top directory, in which a merge is open.
        self.merging: set[Path] = set()
        self._merging_commit: dict[Path, str] = {}  # the commit each open merge is merging
        # The files of each commit `finish_conflict` made, and of each tree `leave_conflict_open`
        # recorded, by its id, then by the path from the Worktree's top. Other commits have those
        # of the commit they followed: none but folders, if none was made by a merge.
        self._files: dict[str, dict[str, bytes]] = {}

    def make_repository(self, directory: Path) -> None:
        """Make the directory the main checkout of a repository with one commit, and a tag `v1` of
        it, which `move_tag` moves for a test that needs a change that fails a step.
        """
        directory.mkdir(parents=True, exist_ok=True)
        self._repositories[directory.resolve()] = _Repository(self._new_commit(), set())
        self.make_tag(directory, "v1")

    def remove_repository(self, directory: Path) -> None:
        """Have the directory be in no repository any more."""
        del self._repositories[directory.resolve()]

    def commit_folder(self, repository: Path, folder: str) -> None:
        """Commit a folder to the main checkout, so that new Worktrees have it."""
        (repository / folder).mkdir(parents=True, exist_ok=True)
        found = self._repositories[repository.resolve()]
        found.folders.add(folder)
        self._commit_on_main(found)

    def commit(self, checkout: Path) -> None:
        """Commit on whatever the main checkout or Worktree has checked out."""
        found = self.worktrees.get(checkout.resolve())
        if found is None:
            self._commit_on_main(self._repositories[checkout.resolve()])
        else:
            self._commit_on_branch(found)

    def _commit_on_main(self, repository: _Repository) -> None:
        old, repository.head = repository.head, self._new_commit()
        self._parents[repository.head] = old

    def commit_on_branch(self, repository: Path, branch: str) -> None:
        """Commit on the branch though no Worktree has it checked out, as after one was removed."""
        self._commit_on_branch((repository.resolve(), branch))

    def _commit_on_branch(self, found: tuple[Path, str]) -> None:
        old = self.branches[found]
        self.branches[found] = self._new_commit()
        self._parents[self.branches[found]] = old

    def tracked_files(self, directory: str) -> list[str]:
        try:
            real = GitCli().tracked_files(directory)  # real directories, so the real git answers
        except GitError:
            real = []  # a Worktree this fake made is no repository
        return sorted({*real, *(p for p in self.tracked if (Path(directory) / p).exists())})

    def ignore_rules(self, directory: str) -> dict[str, str]:
        """A hash of each `.gitignore` below the directory, but for those inside an ignored
        folder, as git itself leaves them out.
        """
        if self.ignore_failure is not None:
            raise GitError(self.ignore_failure)
        if self.agent_commits:
            top = Path(directory).resolve()
            for path, found in self.worktrees.items():
                # An Agent that resolves a merge left open does not commit: cdeck does.
                if (top == path or path in top.parents) and path not in self.merging:
                    self._commit_on_branch(found)
        skipped = {p.rstrip("/") for p in self.ignored_paths(directory) if p.endswith("/")}
        found = {}
        for folder, names, files in os.walk(directory):
            relative = Path(folder).relative_to(directory)
            names[:] = [
                n for n in names if n != ".git" and (relative / n).as_posix() not in skipped
            ]
            if ".gitignore" in files:
                found[(relative / ".gitignore").as_posix()] = Path(folder, ".gitignore").read_text()
        return found

    def ignored_paths(self, directory: str) -> list[str]:
        """What the `.gitignore` at the top of the directory ignores, one name per line, as a name
        that is a folder where it ends in `/`. A name matches at any depth, and what is ignored is
        listed as the folders it matches. Files `self.tracked` names are never ignored.
        """
        if self.ignore_failure is not None:
            raise GitError(self.ignore_failure)
        top = Path(directory)
        rules = top / ".gitignore"
        if not rules.is_file():
            return []
        names = [n.strip() for n in rules.read_text().splitlines() if n.strip()]
        found = []
        for folder, subfolders, files in os.walk(top):
            subfolders[:] = [n for n in subfolders if n != ".git"]
            relative = Path(folder).relative_to(top)
            for name in list(subfolders):
                if name + "/" in names or name in names:
                    found.append((relative / name).as_posix() + "/")
                    subfolders.remove(name)
            for name in files:
                path = (relative / name).as_posix()
                if name in names and path not in self.tracked:
                    found.append(path)
        return found

    def deciding_rules(self, directory: str, ignored: list[str]) -> dict[str, str]:
        """`ignored_paths` reads the top `.gitignore` alone, so it decides every folder."""
        if self.ignore_failure is not None:
            raise GitError(self.ignore_failure)
        return {path: ".gitignore" for path in ignored if path.endswith("/")}

    def recent_commits(self, directory: str, count: int) -> list[str]:
        return GitCli().recent_commits(directory, count)

    def branch_contains(self, directory: str, branch: str, commit: str) -> bool:
        tip = self.branches.get((self._shared(directory), branch))
        return tip is not None and commit in self._history(tip)

    def is_on_a_branch(self, directory: str, commit: str) -> bool:
        heads = [tip for ref, tip in self.refs(directory).items() if ref.startswith("refs/heads/")]
        return any(commit in self._history(tip) for tip in heads)

    def known_origin_default(self, directory: str) -> str | None:
        return self.origin_defaults.get(self._shared(directory))

    def commit_contains(self, directory: str, tip: str, commit: str) -> bool:
        return commit in self._history(tip)

    def commits_between(self, directory: str, old: str, new: str) -> set[str]:
        return self._history(new) - self._history(old)

    def commits_beyond(self, directory: str, new: str, known: Collection[str]) -> set[str]:
        return self._history(new).difference(*(self._history(tip) for tip in known))

    def commits_since(self, directory: str, old: str, new: str) -> list[tuple[str, str]]:
        had, found = self._history(old), []
        commit: str | None = new
        while commit is not None and commit not in had:
            found.append((commit, f"Commit {commit[:7]}"))
            commit = self._parents.get(commit)
        return found[::-1]

    def files_tree(self, worktree: str) -> str:
        top = Path(worktree).resolve()
        held = sorted(
            (file.relative_to(top).as_posix(), file.read_bytes().hex())
            for file in self._files_in(top)
        )
        return hashlib.sha1(repr(held).encode()).hexdigest()

    def has_commit(self, directory: str, commit: str) -> bool:
        root = self._shared(directory)
        known = {r.head for r in self._repositories.values()}
        known |= {tip for (repository, _), tip in self.branches.items() if repository == root}
        known |= {tip for (repository, _), tip in self.tags.items() if repository == root}
        for table in (self._parents, self._joined):
            known |= set(table) | set(table.values())
        return commit in known

    def default_branch_holds(self, directory: str, commit: str) -> bool:
        return commit in self._history(self._repositories[self._shared(directory)].head)

    def merge_into_default(self, repository: Path, commit: str) -> None:
        """Have the default branch hold the commit, as after its Pull request was merged."""
        root = repository.resolve()
        old = self._repositories[root]
        made = self._new_commit()
        self._parents[made], self._joined[made] = old.head, commit
        old.head = made

    def merge_branch_into(self, repository: Path, branch: str, other: str) -> None:
        """Have the branch hold what `other` holds, as one that was merged into it."""
        root = repository.resolve()
        old = self.branches[root, branch]
        made = self._new_commit()
        self._parents[made], self._joined[made] = old, self.branches[root, other]
        self.branches[root, branch] = made

    def _history(self, tip: str) -> set[str]:
        """The commit and every one it follows, merged ones too."""
        found: set[str] = set()
        waiting = [tip]
        while waiting:
            commit = waiting.pop()
            if commit not in found:
                found.add(commit)
                waiting += [p for p in (self._parents.get(commit), self._joined.get(commit)) if p]
        return found

    def checked_out_branch(self, worktree: str) -> str | None:
        return self._branch_checked_out(worktree)[1]

    def changed_files(self, directory: str, old: str, new: str) -> list[str]:
        before, after = self._files_of(old), self._files_of(new)
        return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))

    def differences(
        self, worktree: str, old: str, new: str, paths: Sequence[str]
    ) -> list[FileDifference]:
        if self.difference_failure is not None:
            raise GitError(self.difference_failure)
        self._branch_checked_out(worktree)
        before, after = self._files_of(old), self._files_of(new)
        return [self._difference(path, before.get(path), after.get(path)) for path in paths]

    @staticmethod
    def _difference(path: str, old: bytes | None, new: bytes | None) -> FileDifference:
        if old == new:
            return FileDifference(path, "absent" if new is None else "same", False, "")
        change = "added" if old is None else "deleted" if new is None else "changed"
        if b"\0" in (old or b"") + (new or b""):
            return FileDifference(path, change, True, "")
        lines = [(side or b"").decode().splitlines() for side in (old, new)]
        hunks = list(difflib.unified_diff(*lines, lineterm=""))[2:]  # without the file's names
        return FileDifference(path, change, False, "\n".join(hunks))

    def hold_files(self, commit: str, files: dict[str, bytes]) -> None:
        """Have the commit hold exactly these files, by path."""
        self._files[commit] = files

    def merge_commits(self, worktree: str, commits: Sequence[str]) -> list[str]:
        key = self._branch_checked_out(worktree)
        hook, self.during_merge = self.during_merge, None
        if hook is not None:
            hook()
        if self.merge_failure is not None:
            raise GitError(self.merge_failure)
        if self.merge_failure_leaves_branch_unrestored is not None:
            raise BranchNotRestored(self.merge_failure_leaves_branch_unrestored)
        tip, merged = self.branches[key], []
        for commit in commits:
            if commit in self._history(tip):
                continue
            if tip in self._history(commit):
                tip = commit  # a fast-forward
            else:
                if commit in self.conflicts:
                    raise MergeConflict(commit, tip, self.conflicts[commit])
                made = self._new_commit()
                self._parents[made], self._joined[made] = tip, commit
                tip = made
            merged.append(commit)
        self.branches[key] = tip  # only now: a failure above changed nothing
        self.merged += [(worktree, commit) for commit in merged]
        if self.crash_after_merge is not None and merged:
            raise self.crash_after_merge
        return merged

    def _branch_checked_out(self, worktree: str) -> tuple[Path, str]:
        """The repository and the branch of the Worktree, given its top directory."""
        key = self.worktrees.get(Path(worktree).resolve())
        if key is None:
            raise GitError(f"{worktree} is not a working Worktree.")
        return key

    def leave_conflict_open(self, worktree: str, commit: str) -> OpenConflict | None:
        """As the real one does. Where `self.conflicts` names files that clash, each gets a
        Conflict between what it holds, or `ours`, and `theirs`.
        """
        key, top = self._branch_checked_out(worktree), Path(worktree).resolve()
        if top in self.merging:
            raise GitError(f"A merge is open in {worktree} already.")
        into = self.branches[key]
        try:
            self.merge_commits(worktree, [commit])
            return None
        except MergeConflict as error:
            paths = list(error.paths)
        markers = {}
        for path in paths:
            file = top / path
            ours = file.read_text() if file.is_file() else "ours\n"
            opening, dividing, closing = "<<<<<<< HEAD", "=======", f">>>>>>> {commit}"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(f"{opening}\n{ours}{dividing}\ntheirs\n{closing}\n")
            there = ours.splitlines()
            markers[path] = {text: there.count(text) for text in (opening, dividing, closing)}
        self.merging.add(top)
        self._merging_commit[top] = commit
        # As with git, the same files make the same tree.
        files = self._files_not_ignored(top, self._files_of(into))
        tree = hashlib.sha1(repr(sorted(files.items())).encode()).hexdigest()
        self._files[tree] = files
        return OpenConflict(commit, into, paths, tree, markers)

    def finish_conflict(self, worktree: str, conflict: OpenConflict, message: str) -> str:
        key, top = self._branch_checked_out(worktree), Path(worktree).resolve()
        made = self._commit_resolution(worktree, conflict, message)
        self.branches[key] = made
        self.merging.discard(top)
        self.merged.append((worktree, conflict.commit))
        return made

    def keep_resolution(
        self, worktree: str, conflict: OpenConflict, message: str, since: str, file: str
    ) -> str:
        if self.keep_failure is not None:
            raise GitError(self.keep_failure)
        made = self._commit_resolution(worktree, conflict, message)
        self.keep_commits(worktree, made, since, file)
        return made

    def keep_commits(self, worktree: str, commit: str, since: str, file: str) -> None:
        if self.keep_failure is not None:
            raise GitError(self.keep_failure)
        kept = {
            held: {
                "parent": self._parents.get(held),
                "joined": self._joined.get(held),
                "message": self.messages.get(held),
                "files": {path: content.hex() for path, content in self._files_of(held).items()},
            }
            for held in self._history(commit) - self._history(since)
        }
        Path(file).write_text(json.dumps(kept))

    def restore_resolution(self, worktree: str, commit: str, file: str) -> None:
        key, top = self._branch_checked_out(worktree), Path(worktree).resolve()
        try:
            kept = json.loads(Path(file).read_text())
        except (OSError, ValueError) as error:
            raise GitError(f"Could not read {file}: {error}") from error
        for id_, held in kept.items():
            for table, name in ((self._parents, "parent"), (self._joined, "joined")):
                if held[name] is not None:
                    table[id_] = held[name]
            if held["message"] is not None:
                self.messages[id_] = held["message"]
            self._files[id_] = {path: bytes.fromhex(text) for path, text in held["files"].items()}
        head = self.branches[key]
        if head not in self._history(commit):
            raise GitError(f"The branch is at {head}, which {commit} does not build on.")
        files = self._files_of(commit)
        for path in self._files_of(head).keys() - files.keys():
            (top / path).unlink(missing_ok=True)
        for path, content in files.items():
            (top / path).parent.mkdir(parents=True, exist_ok=True)
            (top / path).write_bytes(content)
        if (crash := self.crash_after.pop("restore_files", None)) is not None:
            raise crash
        self.branches[key] = commit
        if (crash := self.crash_after.pop("restore_resolution", None)) is not None:
            raise crash

    def collect_garbage(self) -> None:
        """Drop every commit that no branch, tag or HEAD holds, and every tree, as git may."""
        tips = {r.head for r in self._repositories.values()}
        tips |= {*self.branches.values(), *self.tags.values()}
        held = {commit for tip in tips for commit in self._history(tip)}
        for table in (self._parents, self._joined, self._files, self.messages):
            for commit in table.keys() - held:
                del table[commit]

    def _commit_resolution(self, worktree: str, conflict: OpenConflict, message: str) -> str:
        key, top = self._branch_checked_out(worktree), Path(worktree).resolve()
        if self.branches[key] != conflict.into:
            raise GitError(
                f"The merge of {conflict.commit} began at {conflict.into}, but the branch is at "
                f"{self.branches[key]} now."
            )
        files = self._files_not_ignored(top, self._files[conflict.tree])
        made = self._new_commit()
        self._files[made] = files
        self._parents[made], self._joined[made] = conflict.into, conflict.commit
        self.messages[made] = message
        return made

    def merge_made(self, directory: str, tip: str, into: str, commit: str) -> str | None:
        history = self._history(tip)
        if commit in self._history(into) or commit not in history:
            return None
        if into in self._history(commit):
            return commit  # a fast-forward
        for made in history:
            if (self._parents.get(made), self._joined.get(made)) == (into, commit):
                return made
        return None

    def abort_merge(self, worktree: str, commit: str) -> None:
        """The files the merge left markers in are as the branch has them again (or gone), and
        no merge is open.
        """
        top = Path(worktree).resolve()
        if top not in self.merging or self._merging_commit.get(top) != commit:
            return
        held = self._files_of(self.branches[self._branch_checked_out(worktree)])
        for file in self._files_in(top):
            path = file.relative_to(top).as_posix()
            if b"<<<<<<< HEAD" not in file.read_bytes():
                continue
            if path in held:
                file.write_bytes(held[path])
            else:
                file.unlink()
        self.merging.discard(top)

    def put_back(self, worktree: str, commit: str, branch: str | None = None) -> None:
        try:
            key, top = self._branch_checked_out(worktree), Path(worktree).resolve()
        except GitError as error:
            raise BranchNotRestored(commit) from error
        if self.put_back_fails or not self.has_commit(worktree, commit):
            raise BranchNotRestored(commit)
        files = self._files_of(commit)
        for path in self._files_not_ignored(top, self._files_of(self.branches[key])):
            (top / path).unlink()
            folder = Path(path).parent
            committed = self._repositories[key[0]].folders
            while folder != Path() and folder.as_posix() not in committed:
                if any((top / folder).iterdir()):
                    break
                (top / folder).rmdir()
                folder = folder.parent
        for path, content in files.items():
            (top / path).parent.mkdir(parents=True, exist_ok=True)
            (top / path).write_bytes(content)
        if branch is not None:
            key = self.worktrees[top] = (key[0], branch)
        self.branches[key] = commit
        self.merging.discard(top)

    def _files_of(self, commit: str) -> dict[str, bytes]:
        """The files the commit holds, by path."""
        found: str | None = commit
        while found is not None:
            if found in self._files:
                return self._files[found]
            found = self._parents.get(found)
        return {}

    def _files_not_ignored(self, top: Path, tracked: Container[str]) -> dict[str, bytes]:
        """The files of the Worktree, by path, without those ignored, unless they are tracked."""
        ignored = self.ignored_paths(str(top))
        folders = tuple(path for path in ignored if path.endswith("/"))
        found = {}
        for file in self._files_in(top):
            path = file.relative_to(top).as_posix()
            if path in tracked or not (path in ignored or path.startswith(folders)):
                found[path] = file.read_bytes()
        return found

    def make_branch(self, repository: Path, branch: str) -> None:
        root = repository.resolve()
        self.branches[root, branch] = self._repositories[root].head

    def make_tag(self, repository: Path, tag: str) -> None:
        root = repository.resolve()
        self.tags[root, tag] = self._repositories[root].head

    def rewrite_branch(self, repository: Path, branch: str) -> None:
        """Have the branch name a commit that does not hold what was on it."""
        self.branches[repository.resolve(), branch] = self._new_commit()

    def move_tag(self, repository: Path, tag: str = "v1") -> None:
        """Have the tag name another commit, which fails a step that runs meanwhile (ADR-0035)."""
        root = repository.resolve()
        assert (root, tag) in self.tags
        self.tags[root, tag] = self._new_commit()

    def refs(self, directory: str) -> dict[str, str]:
        root = self._shared(directory)
        main = self._repositories[root]
        found = {f"refs/heads/{main.branch}": main.head}
        found |= {f"refs/heads/{name}": commit for name, commit in self.branches_of(root).items()}
        found |= {f"refs/tags/{name}": c for (r, name), c in self.tags.items() if r == root}
        return found

    def branches_of(self, repository: Path) -> dict[str, str]:
        """The commit of each branch made in the repository, by its name."""
        root = repository.resolve()
        return {name: commit for (found, name), commit in self.branches.items() if found == root}

    def worktrees_of(self, repository: Path) -> list[Path]:
        root = repository.resolve()
        return [path for path, (found, _) in self.worktrees.items() if found == root]

    def delete_branch(self, repository: Path, branch: str) -> None:
        """Delete the branch, even if a Worktree is still registered with it."""
        del self.branches[repository.resolve(), branch]

    def check_out(self, repository: Path, branch: str) -> None:
        """Have the main checkout check out a branch that is there."""
        root = repository.resolve()
        self._repositories[root].head = self.branches[root, branch]
        self._repositories[root].branch = branch

    def lock(self, repository: Path, worktree: Path) -> None:
        """Lock the Worktree, as `git worktree lock` does."""
        self.locked.add(worktree)

    def switch_branch(self, worktree: Path, branch: str) -> None:
        """Have the Worktree check out a new branch."""
        repository = self.worktrees[worktree.resolve()][0]
        self.branches[repository, branch] = self.head_of(worktree)
        self.worktrees[worktree.resolve()] = (repository, branch)

    def branch_of(self, worktree: Path) -> str:
        return self.worktrees[worktree.resolve()][1]

    def head_of(self, directory: Path) -> str:
        """The commit at the HEAD of a main checkout or a Worktree."""
        if directory.resolve() in self.worktrees:
            return self.branches[self.worktrees[directory.resolve()]]
        return self._repositories[self._repository(str(directory))].head

    def _new_commit(self) -> str:
        return f"{next(self._numbers):040x}"

    def check_repository(self, directory: str) -> None:
        self._repository(directory)

    def different_repositories(self, directory: str, other: str) -> bool:
        try:
            return self._shared(directory) != self._shared(other)
        except GitError:
            return False

    def default_base(self, directory: str) -> str:
        return self._repositories[self._repository(directory)].head

    def add_worktree(self, directory: str, branch: str, base: str | None = None) -> NewWorktree:
        repository = self._begin_adding(directory)
        folders = [str(folder) for folder in PurePosixPath(branch).parents]
        if any((repository, folder) in self.branches for folder in folders):
            branch = branch.replace("/", "-")
        name, number = branch, 1
        while (repository, name) in self.branches or self._is_checked_out(repository, name):
            number += 1
            name = f"{branch}-{number}"
        if base is None:
            head = self._repositories[repository].head
        else:
            # A branch's name leads to its commit; anything else is taken as a commit.
            head = self.branches.get((repository, base), base)
        self.branches[repository, name] = head
        self._began_at[repository, name] = head
        if self.commits_on_add:
            self._commit_on_branch((repository, name))
        return self._check_out(repository, directory, name, head)

    def restore_worktree(
        self, directory: str, branch: str, old_path: str | None
    ) -> NewWorktree | None:
        repository = self._begin_adding(directory)
        if old_path is not None:
            self._unregister_gone(repository, old_path)
        if (repository, branch) not in self.branches:
            return None
        for path, held in list(self.worktrees.items()):
            ours = path.is_relative_to(self.worktrees_directory)
            if held == (repository, branch) and ours and path not in self.locked:
                self._unregister_gone(repository, str(path))
        if self._is_checked_out(repository, branch):
            raise GitError(f"fatal: '{branch}' is already checked out")
        return self._check_out(repository, directory, branch, None)

    def unregister_deleted_worktree(self, directory: str, path: str) -> None:
        with contextlib.suppress(GitError):
            self._unregister_gone(self._repository(directory), path)

    def _unregister_gone(self, repository: Path, path: str) -> None:
        old = Path(path)
        if deleted_by_hand(path) and self.worktrees.get(old, (None,))[0] == repository:
            if old in self.locked:
                raise GitError(f"fatal: cannot remove a locked working tree: {old}")
            del self.worktrees[old]

    def _begin_adding(self, directory: str) -> Path:
        hook, self.during_add = self.during_add, None
        if hook is not None:
            hook()
        repository = self._repository(directory)
        if self.add_failure is not None:
            raise GitError(self.add_failure)
        return repository

    def _is_checked_out(self, repository: Path, branch: str) -> bool:
        main = self._repositories[repository].branch
        return branch == main or (repository, branch) in self.worktrees.values()

    def _check_out(
        self, repository: Path, directory: str, branch: str, base: str | None
    ) -> NewWorktree:
        name = branch.removeprefix("cdeck/").replace("/", "-")
        path = self.worktrees_directory / f"{name}-{next(self._numbers):08x}"
        path.mkdir(parents=True)
        (path / ".git").write_text(f"gitdir: {repository}\n")
        for folder in self._repositories[repository].folders:
            (path / folder).mkdir(parents=True, exist_ok=True)
        for file, held in self._files_of(self.branches[repository, branch]).items():
            (path / file).parent.mkdir(parents=True, exist_ok=True)
            (path / file).write_bytes(held)
        self.worktrees[path] = (repository, branch)
        made = NewWorktree(str(path), branch, base, directory)
        self.added.append(made)
        return made

    def directory_in_worktree(self, directory: str, worktree: str) -> str:
        repository = self._repository(directory)
        top = Path(worktree)
        if not top.is_dir():
            raise GitError(f"The directory {worktree} does not exist.")
        found = self.worktrees.get(top.resolve())
        if found is None or not (top / ".git").is_file():
            raise GitError(f"{worktree} is not a working Worktree.")
        if found[0] != repository:
            raise GitError(f"{worktree} is not a Worktree of the repository at {directory}.")
        folder = Path(directory).resolve().relative_to(repository)
        if not (top / folder).is_dir():
            raise GitError(f"The Worktree {worktree} has no folder {folder}.")
        return str(top.resolve() / folder)

    def discard_worktree(self, worktree: NewWorktree) -> None:
        hook, self.during_discard = self.during_discard, None
        if hook is not None:
            hook()
        path = Path(worktree.path)
        found = self.worktrees.pop(path, None)
        if found is None:
            return
        shutil.rmtree(path, ignore_errors=True)
        key = (found[0], worktree.branch)
        made_for_it = worktree.base is not None and self.branches.get(key) == worktree.base
        if made_for_it and not self._is_checked_out(*key):
            del self.branches[key]

    def uncommitted_files(self, worktree: str) -> list[str]:
        return []

    def unfinished_work(self, worktree: str) -> str | None:
        hook, self.during_check = self.during_check, None
        if hook is not None:
            hook()
        if deleted_by_hand(worktree):
            return None
        path = Path(worktree)
        if path.resolve() not in self.worktrees or not (path / ".git").is_file():
            return f"its state can't be checked: {worktree} is not a working Worktree."
        if self.unchecked_failure is not None:
            return f"its state can't be checked: {self.unchecked_failure}"
        if path.resolve() in self.merging or self._uncommitted_files(path):
            return "it has uncommitted changes or untracked files."
        return None

    def commits_ahead_of_default(self, worktree: str, branch: str) -> int:
        repository = self._shared(worktree)
        began = self._began_at.get((repository, branch), self._repositories[repository].head)
        return 0 if self.branches[repository, branch] == began else 1

    def diff_stat(self, worktree: str, branch: str) -> list[FileDiff]:
        if self.diff_failure is not None:
            raise GitError(self.diff_failure)
        return list(self.diffs.get((self._shared(worktree), branch), []))

    def unmerged_work(
        self, directory: str, own: str | None, others: Sequence[str]
    ) -> dict[str, list[str] | None]:
        repository = self._shared(directory)
        tip = self.branches.get((repository, own))
        found: dict[str, list[str] | None] = {}
        for other in others:
            other_tip = self.branches.get((repository, other))
            if other_tip is None or (tip is not None and other_tip in self._history(tip)):
                continue
            if self.commits_ahead_of_default(directory, other):
                diffs = self.diffs.get((repository, other), [])
                found[other] = sorted(diff.path for diff in diffs)
        return found

    def conflicting_files(
        self, directory: str, branch: str, others: Sequence[str]
    ) -> BranchConflicts:
        self.conflict_checks.append((directory, branch, list(others)))
        if self.git_is_old:
            raise GitTooOld("git 2.30 is older than 2.38.")
        if self.conflict_check_failure is not None:
            raise GitError(self.conflict_check_failure)
        repository = self._shared(directory)
        if (repository, branch) not in self.branches:
            raise GitError(f"The branch {branch} is gone.")
        tip = self.branches[repository, branch]
        found: dict[str, list[str]] = {}
        unreadable = []
        for other in others:
            other_tip = self.branches.get((repository, other))
            if other_tip is None:
                continue
            if other in self.unreadable_branches:
                unreadable.append(other)
                continue
            if other_tip in self._history(tip) or tip in self._history(other_tip):
                continue
            files = self.clashes.get((repository, branch, other)) or self.clashes.get(
                (repository, other, branch)
            )
            if files:
                found[other] = list(files)
        return BranchConflicts(found, unreadable)

    def branch_head(self, worktree: str, branch: str) -> str:
        found = self.branches.get((self._shared(worktree), branch))
        if found is None:
            raise GitError(f"The branch {branch} is gone.")
        return found

    def default_branch_conflicts(self, worktree: str, branch: str) -> list[str]:
        if self.git_is_old:
            raise GitTooOld("git 2.30 is older than 2.38.")
        if self.default_conflict_failure is not None:
            raise GitError(self.default_conflict_failure)
        return sorted(self.default_clashes.get((self._shared(worktree), branch), []))

    def push_branch(self, worktree: str, branch: str) -> None:
        hook, self.during_push = self.during_push, None
        if hook is not None:
            hook()
        if self.push_failure is not None:
            raise GitError(self.push_failure)
        self.pushed.append((worktree, branch))
        self.pushed_heads[branch] = self.branch_head(worktree, branch)

    def merge_target(self, worktree: str, branch: str) -> MergeTarget:
        if self.merge_target_failure is not None:
            raise self.merge_target_failure
        return self.merge_targets.get(self._shared(worktree), MergeTarget("main", False))

    def merge_target_commit(self, worktree: str, branch: str) -> str:
        self.merge_target(worktree, branch)
        return self._repositories[self._shared(worktree)].head

    def merge_branch(self, worktree: str, branch: str, head: str, message: str) -> str:
        self.merge_target(worktree, branch)
        if self.merge_refusal is not None:
            raise self.merge_refusal
        repository = self._repositories[self._shared(worktree)]
        made = self._new_commit()
        self._parents[made], self._joined[made] = repository.head, head
        self.messages[made] = message
        repository.head = made
        self.local_merges.append((worktree, branch, head, message))
        return made

    def _uncommitted_files(self, worktree: Path) -> set[str]:
        """The paths of the files that differ from those of the branch's tip. As only a finished
        Conflict commits files, any file but `.git` does until then.
        """
        there = {p.relative_to(worktree).as_posix(): p for p in self._files_in(worktree)}
        committed = self._files_of(self.head_of(worktree))
        kept = {p for p, file in there.items() if committed.get(p) == file.read_bytes()}
        return (there.keys() | committed.keys()) - kept

    def _files_in(self, worktree: Path) -> list[Path]:
        return [found for found in worktree.rglob("*") if found.is_file() and found.name != ".git"]

    def remove_worktree(self, directory: str, worktree: str, *, discard: bool) -> None:
        hook, self.during_remove = self.during_remove, None
        if hook is not None:
            hook()
        if Path(worktree) in self.remove_crashes:
            raise self.remove_crashes[Path(worktree)]
        if self.remove_failure is not None:
            raise GitError(self.remove_failure)
        path = Path(worktree)
        if deleted_by_hand(worktree):
            # Only its registration is left, which the Worktree can't lead to any more.
            try:
                repository = self._repository(directory)
            except GitError:
                return
            if self.worktrees.get(path, (None,))[0] == repository:
                self._remove_registered(path, discard)
            return
        if discard and path.is_dir() and not os.path.lexists(path / ".git"):
            self._delete_without_git_file(directory, path)
            return
        repository = self._repository_of(path)
        if repository is not None:
            self._remove_registered(path, discard)
            return
        if not discard:
            raise GitError(f"{worktree} is not a Worktree of any repository: it was deleted.")
        self.worktrees.pop(path, None)
        self.removed.append(path)
        shutil.rmtree(path)

    def _delete_without_git_file(self, directory: str, path: Path) -> None:
        refused = f"{path} has no .git file, and the repository at {directory}"
        try:
            repository = self._repository(directory)
        except GitError as error:
            raise GitError(
                f"{refused} can't be asked about it, so it has to be deleted by hand: {error}"
            ) from error
        if self.worktrees.get(path, (None,))[0] != repository:
            raise GitError(
                f"{refused} does not have it registered as a Worktree, so it has to be deleted "
                "by hand."
            )
        if path in self.locked:
            raise GitError(f"{path} is a locked Worktree: unlock it first.")
        try:
            shutil.rmtree(path)
        except OSError as error:
            raise GitError(f"Could not delete {path}: {error}") from error
        del self.worktrees[path]
        self.removed.append(path)

    def _repository_of(self, worktree: Path) -> Path | None:
        """The repository its `.git` file leads to; None if that repository is gone."""
        git_file = worktree / ".git"
        named = git_file.read_text().removeprefix("gitdir: ").strip() if git_file.is_file() else ""
        if named and Path(named) not in self._repositories:
            return None
        found = self.worktrees.get(worktree.resolve())
        if not named or found is None or found[0] != Path(named):
            raise GitError(f"{worktree} is not a working Worktree.")
        return found[0]

    def _remove_registered(self, path: Path, discard: bool) -> None:
        if path in self.locked:
            raise GitError(f"fatal: cannot remove a locked working tree: {path}")
        if not discard and path.is_dir() and self._uncommitted_files(path):
            raise GitError(f"fatal: '{path}' contains modified or untracked files")
        del self.worktrees[path]
        self.removed.append(path)
        shutil.rmtree(path, ignore_errors=True)

    def _shared(self, directory: str) -> Path:
        """The main checkout of the repository the directory, which may be in a Worktree, is in."""
        path = Path(directory).resolve()
        for top, (repository, _) in self.worktrees.items():
            if path.is_dir() and path.is_relative_to(top):
                return repository
        return self._repository(directory)

    def _repository(self, directory: str) -> Path:
        """The top directory of the main checkout the directory is in."""
        path = Path(directory).resolve()
        if not path.is_dir():
            raise GitError(f"The directory {directory} does not exist.")
        for candidate in (path, *path.parents):
            if candidate in self._repositories:
                return candidate
        raise GitError("fatal: not a git repository (or any of the parent directories): .git")
