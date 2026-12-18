"""The diff stats of a Task's branch against the default branch, against real repositories."""

from pathlib import Path

import pytest
from git_repository import GitRepositories, git

from cdeck.git import FileDiff, GitCli, GitError

pytestmark = pytest.mark.heavy


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


def make(tmp_path: Path, *, with_origin: bool = True) -> tuple[GitCli, Path, str]:
    adapter = GitCli(tmp_path / "worktrees")
    repository = tmp_path / "repository"
    GitRepositories().make_repository(repository)
    if with_origin:
        origin = tmp_path / "origin.git"
        origin.mkdir()
        git(origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
        git(repository, "remote", "add", "origin", str(origin))
        git(repository, "push", "--quiet", "origin", "main:trunk")
        git(repository, "fetch", "--quiet", "origin")
        git(repository, "remote", "set-head", "origin", "trunk")
    made = adapter.add_worktree(str(repository), "cdeck/1-task")
    return adapter, Path(made.path), made.branch


def commit_file(worktree: Path, name: str, text: str) -> None:
    (worktree / name).write_text(text)
    git(worktree, "add", "--", name)
    git(worktree, "commit", "--quiet", "-m", f"change {name}")


def test_a_branch_with_no_new_commits_has_no_diff(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)

    assert adapter.diff_stat(str(worktree), branch) == []


def test_each_changed_file_has_its_lines_added_and_removed(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)
    commit_file(worktree, "a.txt", "one\ntwo\nthree\n")
    commit_file(worktree, "b.txt", "x\n")
    commit_file(worktree, "a.txt", "one\nTWO\nthree\nfour\n")

    assert sorted(adapter.diff_stat(str(worktree), branch), key=lambda f: f.path) == [
        FileDiff("a.txt", added=4, removed=0),
        FileDiff("b.txt", added=1, removed=0),
    ]


def test_lines_a_branch_removes_are_counted(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)
    repository = tmp_path / "repository"
    (repository / "base.txt").write_text("1\n2\n3\n")
    git(repository, "add", "--", "base.txt")
    git(repository, "commit", "--quiet", "-m", "base")
    git(repository, "push", "--quiet", "origin", "main:trunk")
    git(repository, "fetch", "--quiet", "origin")
    git(worktree, "merge", "--quiet", "--ff-only", "main")
    commit_file(worktree, "base.txt", "1\n")

    assert adapter.diff_stat(str(worktree), branch) == [FileDiff("base.txt", added=0, removed=2)]


def test_a_binary_file_counts_no_lines(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)
    (worktree / "pic.bin").write_bytes(b"\x00\x01\x02")
    git(worktree, "add", "--", "pic.bin")
    git(worktree, "commit", "--quiet", "-m", "binary")

    assert adapter.diff_stat(str(worktree), branch) == [FileDiff("pic.bin", added=0, removed=0)]


def test_with_no_origin_the_diff_is_against_the_branch_the_main_checkout_is_on(
    tmp_path: Path,
) -> None:
    adapter, worktree, branch = make(tmp_path, with_origin=False)
    commit_file(worktree, "a.txt", "a\n")

    assert adapter.diff_stat(str(worktree), branch) == [FileDiff("a.txt", added=1, removed=0)]


def test_an_origin_with_no_known_default_branch_raises(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)
    git(worktree, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    git(worktree, "remote", "set-head", "origin", "--delete")

    with pytest.raises(GitError):
        adapter.diff_stat(str(worktree), branch)


def test_changes_under_the_github_folder_are_listed_by_their_paths(tmp_path: Path) -> None:
    adapter, worktree, branch = make(tmp_path)
    (worktree / ".github" / "workflows").mkdir(parents=True)
    commit_file(worktree, ".github/workflows/ci.yml", "on: push\n")
    commit_file(worktree, "src.txt", "x\n")

    paths = [d.path for d in adapter.diff_stat(str(worktree), branch)]

    assert sorted(paths) == [".github/workflows/ci.yml", "src.txt"]
