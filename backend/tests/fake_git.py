import shutil
from collections.abc import Callable
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from cdeck.git import GitError, NewWorktree


@dataclass
class _Repository:
    head: str  # the commit at the main checkout's HEAD
    folders: set[str]  # those a commit holds, relative to the top directory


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
        # The repository and branch of each Worktree, by its top directory.
        self.worktrees: dict[Path, tuple[Path, str]] = {}
        self._numbers = count(1)
        # Every Worktree ever added, in order, those discarded since included.
        self.added: list[NewWorktree] = []
        # Set to make every new Worktree fail with this message.
        self.add_failure: str | None = None
        # Called once, as a Worktree is about to be added.
        self.during_add: Callable[[], object] | None = None
        # Called once, as a Worktree is about to be discarded.
        self.during_discard: Callable[[], object] | None = None

    def make_repository(self, directory: Path) -> None:
        """Make the directory the main checkout of a repository with one commit."""
        directory.mkdir(parents=True, exist_ok=True)
        self._repositories[directory.resolve()] = _Repository(self._new_commit(), set())

    def remove_repository(self, directory: Path) -> None:
        """Have the directory be in no repository any more."""
        del self._repositories[directory.resolve()]

    def commit_folder(self, repository: Path, folder: str) -> None:
        """Commit a folder to the main checkout, so that new Worktrees have it."""
        (repository / folder).mkdir(parents=True, exist_ok=True)
        found = self._repositories[repository.resolve()]
        found.folders.add(folder)
        found.head = self._new_commit()

    def commit(self, checkout: Path) -> None:
        """Commit on whatever the main checkout or Worktree has checked out."""
        found = self.worktrees.get(checkout.resolve())
        if found is None:
            self._repositories[checkout.resolve()].head = self._new_commit()
        else:
            self.branches[found] = self._new_commit()

    def make_branch(self, repository: Path, branch: str) -> None:
        root = repository.resolve()
        self.branches[root, branch] = self._repositories[root].head

    def branches_of(self, repository: Path) -> dict[str, str]:
        """The commit of each branch made in the repository, by its name."""
        root = repository.resolve()
        return {name: commit for (found, name), commit in self.branches.items() if found == root}

    def worktrees_of(self, repository: Path) -> list[Path]:
        root = repository.resolve()
        return [path for path, (found, _) in self.worktrees.items() if found == root]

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

    def same_repository(self, directory: str, other: str) -> bool:
        try:
            return self._shared(directory) == self._shared(other)
        except GitError:
            return False

    def add_worktree(self, directory: str, branch: str) -> NewWorktree:
        hook, self.during_add = self.during_add, None
        if hook is not None:
            hook()
        repository = self._repository(directory)
        if self.add_failure is not None:
            raise GitError(self.add_failure)
        name, number = branch, 1
        while (repository, name) in self.branches:
            number += 1
            name = f"{branch}-{number}"
        path = self.worktrees_directory / f"{name.rsplit('/', 1)[-1]}-{next(self._numbers):08x}"
        head = self._repositories[repository].head
        path.mkdir(parents=True)
        (path / ".git").write_text(f"gitdir: {repository}\n")
        for folder in self._repositories[repository].folders:
            (path / folder).mkdir(parents=True, exist_ok=True)
        self.branches[repository, name] = head
        self.worktrees[path] = (repository, name)
        made = NewWorktree(str(path), name, head, directory)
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
        checked_out = key in self.worktrees.values()
        if not checked_out and self.branches.get(key) == worktree.base:
            del self.branches[key]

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
