"""Pushing a Task's branch, which never forces (ADR-0020), against real repositories."""

from pathlib import Path

import pytest
from git_repository import GitRepositories, git

from cdeck.git import GitCli, GitError

pytestmark = pytest.mark.heavy


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.adapter = GitCli(tmp_path / "worktrees")
        self.repositories = GitRepositories()
        self.repository = tmp_path / "repository"
        self.origin = tmp_path / "origin.git"
        self.origin.mkdir()
        git(self.origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
        self.repositories.make_repository(self.repository)
        git(self.repository, "remote", "add", "origin", str(self.origin))
        git(self.repository, "push", "--quiet", "origin", "main:trunk")
        git(self.repository, "fetch", "--quiet", "origin")
        git(self.repository, "remote", "set-head", "origin", "trunk")
        made = self.adapter.add_worktree(str(self.repository), "cdeck/1-task")
        self.worktree, self.branch = Path(made.path), made.branch

    def remote_commit(self) -> str | None:
        found = git(
            self.origin, "for-each-ref", "--format=%(objectname)", f"refs/heads/{self.branch}"
        )
        return found or None


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def test_a_branch_with_no_new_commits_is_not_ahead_of_the_default_branch(setup: Setup) -> None:
    assert setup.adapter.commits_ahead_of_default(str(setup.worktree), setup.branch) == 0


def test_each_commit_of_the_branch_is_counted(setup: Setup) -> None:
    setup.repositories.commit(setup.worktree)
    setup.repositories.commit(setup.worktree)

    assert setup.adapter.commits_ahead_of_default(str(setup.worktree), setup.branch) == 2


def test_the_branch_is_pushed_as_it_is(setup: Setup) -> None:
    setup.repositories.commit(setup.worktree)

    setup.adapter.push_branch(str(setup.worktree), setup.branch)

    assert setup.remote_commit() == git(setup.worktree, "rev-parse", "HEAD")


def test_a_remote_branch_that_has_diverged_is_refused_and_left_as_it_is(
    setup: Setup, tmp_path: Path
) -> None:
    setup.repositories.commit(setup.worktree)
    setup.adapter.push_branch(str(setup.worktree), setup.branch)
    # Someone else's commit replaces it on the remote, which only a force push could undo.
    elsewhere = tmp_path / "elsewhere"
    git(tmp_path, "clone", "--quiet", str(setup.origin), str(elsewhere))
    git(elsewhere, "switch", "--quiet", "--create", "other", "origin/trunk")
    # A different message, or within one second it would be the very commit pushed before.
    git(elsewhere, "commit", "--quiet", "--allow-empty", "-m", "someone else's commit")
    git(elsewhere, "push", "--quiet", "--force", "origin", f"other:{setup.branch}")
    theirs = setup.remote_commit()
    setup.repositories.commit(setup.worktree)

    with pytest.raises(GitError):
        setup.adapter.push_branch(str(setup.worktree), setup.branch)

    assert setup.remote_commit() == theirs
