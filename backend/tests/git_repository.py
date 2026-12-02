"""A temporary repository for tests of the real git adapter, made and looked into with `git`."""

import os
import subprocess
from pathlib import Path


def git(directory: Path, *args: str) -> str:
    """What `git` prints in the directory, which must succeed. Nothing of the environment the
    tests run in, or of the user's config, takes part.
    """
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    return subprocess.run(
        ["git", *args], cwd=directory, env=environment, check=True, capture_output=True, text=True
    ).stdout.strip()


class GitRepositories:
    """What a test does to and asks of real repositories, as it does of `FakeGit`."""

    def make_repository(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        git(directory, "init", "--quiet", "--initial-branch=main")
        self.commit(directory)

    def commit(self, checkout: Path) -> None:
        git(checkout, "commit", "--quiet", "--allow-empty", "-m", "a commit")

    def commit_folder(self, repository: Path, folder: str) -> None:
        (repository / folder).mkdir(parents=True, exist_ok=True)
        (repository / folder / "kept.txt").write_text("kept")
        git(repository, "add", "--", folder)
        self.commit(repository)

    def make_branch(self, repository: Path, branch: str) -> None:
        git(repository, "branch", branch)

    def make_tag(self, repository: Path, tag: str) -> None:
        git(repository, "tag", tag)

    def branches_of(self, repository: Path) -> dict[str, str]:
        """The commit of each branch, by its name."""
        format_ = "--format=%(refname:short) %(objectname)"
        lines = git(repository, "for-each-ref", format_, "refs/heads")
        return dict(line.split(" ") for line in lines.splitlines())

    def delete_branch(self, repository: Path, branch: str) -> None:
        """Delete the branch, even if a Worktree is still registered with it."""
        git(repository, "update-ref", "-d", f"refs/heads/{branch}")

    def check_out(self, repository: Path, branch: str) -> None:
        """Have the main checkout check out a branch that is there."""
        git(repository, "switch", "--quiet", branch)

    def lock(self, repository: Path, worktree: Path) -> None:
        git(repository, "worktree", "lock", str(worktree))

    def switch_branch(self, worktree: Path, branch: str) -> None:
        """Have the Worktree check out a new branch."""
        git(worktree, "switch", "--quiet", "-c", branch)

    def branch_of(self, checkout: Path) -> str:
        return git(checkout, "branch", "--show-current")

    def head_of(self, checkout: Path) -> str:
        return git(checkout, "rev-parse", "HEAD")

    def worktrees_of(self, repository: Path) -> list[Path]:
        """The Worktrees registered with the repository, its main checkout aside."""
        lines = git(repository, "worktree", "list", "--porcelain").splitlines()
        return [Path(line.removeprefix("worktree ")) for line in lines if "worktree " in line][1:]
