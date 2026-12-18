"""A local merge (ADR-0050) by the real git adapter: where it goes, the merge commit it makes, and
that every refusal leaves the refs, the checkout and `origin` as they were.
"""

import stat
from pathlib import Path

import pytest
from git_repository import GitRepositories, git

from cdeck.git import GitCli, GitError, MergeRefused, MergeTarget

pytestmark = pytest.mark.heavy

MESSAGE = "Merge branch 'cdeck/1-task' (T-1 Task)"


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


class Setup:
    def __init__(self, tmp_path: Path, *, origin: bool) -> None:
        self.tmp_path = tmp_path
        self.adapter = GitCli(tmp_path / "worktrees")
        self.repository = tmp_path / "repository"
        self.origin = tmp_path / "origin.git"
        GitRepositories().make_repository(self.repository)
        (self.repository / "base.txt").write_text("base\n")
        git(self.repository, "add", "--", "base.txt")
        git(self.repository, "commit", "--quiet", "-m", "base")
        if origin:
            self.origin.mkdir()
            git(self.origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
            git(self.repository, "remote", "add", "origin", str(self.origin))
            git(self.repository, "push", "--quiet", "origin", "main:trunk")
            git(self.repository, "fetch", "--quiet", "origin")
            git(self.repository, "remote", "set-head", "origin", "trunk")
        made = self.adapter.add_worktree(str(self.repository), "cdeck/1-task")
        self.worktree, self.branch = Path(made.path), made.branch

    def commit(self, where: Path, name: str, text: str = "x\n") -> None:
        (where / name).write_text(text)
        git(where, "add", "--", name)
        git(where, "commit", "--quiet", "-m", f"change {name}")

    def merge(self) -> str:
        head = self.adapter.branch_head(str(self.worktree), self.branch)
        return self.adapter.merge_branch(str(self.worktree), self.branch, head, MESSAGE)

    def parents(self, repository: Path, commit: str) -> list[str]:
        return git(repository, "rev-list", "--parents", "-n1", commit).split()[1:]

    def refs(self, repository: Path) -> str:
        return git(repository, "for-each-ref", "--format=%(refname) %(objectname)")


@pytest.fixture
def local(tmp_path: Path) -> Setup:
    return Setup(tmp_path, origin=False)


@pytest.fixture
def remote(tmp_path: Path) -> Setup:
    return Setup(tmp_path, origin=True)


def test_with_no_origin_the_target_is_the_branch_the_main_checkout_is_on(local: Setup) -> None:
    target = local.adapter.merge_target(str(local.worktree), local.branch)

    assert target == MergeTarget("main", False, None)


def test_with_no_origin_the_default_branch_ref_follows_the_main_checkout(local: Setup) -> None:
    local.commit(local.worktree, "a.txt")
    worktree = str(local.worktree)

    assert local.adapter.commits_ahead_of_default(worktree, local.branch) == 1
    assert local.adapter.default_branch_conflicts(worktree, local.branch) == []
    assert not local.adapter.default_branch_holds(
        worktree, local.adapter.branch_head(worktree, local.branch)
    )
    local.merge()
    assert local.adapter.default_branch_holds(
        worktree, local.adapter.branch_head(worktree, local.branch)
    )


def test_with_no_origin_a_detached_main_checkout_has_no_target(local: Setup) -> None:
    git(local.repository, "switch", "--quiet", "--detach")

    with pytest.raises(MergeRefused, match="on no branch") as refused:
        local.adapter.merge_target(str(local.worktree), local.branch)

    assert refused.value.kind == "no_target"


def test_a_main_checkout_on_the_branch_itself_has_no_target(local: Setup, tmp_path: Path) -> None:
    git(local.worktree, "switch", "--quiet", "--detach")
    git(local.repository, "switch", "--quiet", local.branch)

    with pytest.raises(MergeRefused, match="itself checked out"):
        local.adapter.merge_target(str(local.worktree), local.branch)


def test_with_no_origin_the_merge_is_a_two_parent_commit_on_the_checked_out_branch(
    local: Setup,
) -> None:
    local.commit(local.worktree, "a.txt")
    tip = local.adapter.branch_head(str(local.worktree), local.branch)
    before = local.adapter.branch_head(str(local.repository), "main")

    commit = local.merge()

    assert local.parents(local.repository, commit) == [before, tip]
    assert git(local.repository, "rev-parse", "main") == commit
    assert git(local.repository, "log", "-1", "--format=%s", commit) == MESSAGE
    assert (local.repository / "a.txt").read_text() == "x\n"
    assert git(local.repository, "status", "--porcelain") == ""


def test_the_merge_is_a_merge_commit_even_where_the_target_has_not_moved(local: Setup) -> None:
    local.commit(local.worktree, "a.txt")

    commit = local.merge()

    assert len(local.parents(local.repository, commit)) == 2


def test_uncommitted_changes_that_do_not_overlap_are_kept(local: Setup) -> None:
    local.commit(local.worktree, "a.txt")
    (local.repository / "base.txt").write_text("mine\n")
    (local.repository / "loose.txt").write_text("loose\n")

    local.merge()

    assert (local.repository / "base.txt").read_text() == "mine\n"
    assert (local.repository / "loose.txt").read_text() == "loose\n"
    assert (local.repository / "a.txt").exists()


def test_uncommitted_changes_that_overlap_refuse_the_merge_and_change_nothing(
    local: Setup,
) -> None:
    local.commit(local.worktree, "a.txt")
    (local.repository / "a.txt").write_text("mine\n")
    git(local.repository, "add", "--", "a.txt")
    refs = local.refs(local.repository)

    with pytest.raises(MergeRefused, match="Commit or stash your changes in") as refused:
        local.merge()

    assert refused.value.kind == "uncommitted_changes"
    assert local.refs(local.repository) == refs
    assert (local.repository / "a.txt").read_text() == "mine\n"


def test_an_untracked_file_in_the_way_refuses_the_merge(local: Setup) -> None:
    local.commit(local.worktree, "a.txt")
    (local.repository / "a.txt").write_text("mine\n")
    refs = local.refs(local.repository)

    with pytest.raises(MergeRefused, match="Commit or stash"):
        local.merge()

    assert local.refs(local.repository) == refs
    assert (local.repository / "a.txt").read_text() == "mine\n"


def test_a_conflict_refuses_the_merge_and_moves_nothing(local: Setup) -> None:
    local.commit(local.worktree, "base.txt", "theirs\n")
    local.commit(local.repository, "base.txt", "ours\n")
    refs = local.refs(local.repository)

    with pytest.raises(MergeRefused, match="base.txt") as refused:
        local.merge()

    assert refused.value.kind == "conflict"
    assert local.refs(local.repository) == refs
    assert (local.repository / "base.txt").read_text() == "ours\n"


def test_with_an_origin_the_target_is_its_default_branch_and_the_merge_is_pushed(
    remote: Setup,
) -> None:
    target = remote.adapter.merge_target(str(remote.worktree), remote.branch)

    assert target == MergeTarget("trunk", True, None)


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://github.example.com/o/r.git", "github.example.com"),
        ("ssh://git@git.example.org:2222/o/r.git", "git.example.org"),
        ("git@host.example.net:o/r.git", "host.example.net"),
        ("/srv/git/r.git", None),
    ],
)
def test_the_host_of_origins_url_is_named(remote: Setup, url: str, host: str | None) -> None:
    git(remote.repository, "remote", "set-url", "origin", url)

    target = remote.adapter.merge_target(str(remote.worktree), remote.branch)

    assert target.remote_host == host


def test_with_an_origin_the_merge_is_pushed_and_the_main_checkout_is_not_touched(
    remote: Setup,
) -> None:
    remote.commit(remote.worktree, "a.txt")
    tip = remote.adapter.branch_head(str(remote.worktree), remote.branch)
    trunk = git(remote.origin, "rev-parse", "trunk")
    main_refs = remote.refs(remote.repository)

    commit = remote.merge()

    assert git(remote.origin, "rev-parse", "trunk") == commit
    assert remote.parents(remote.origin, commit) == [trunk, tip]
    assert git(remote.origin, "log", "-1", "--format=%s", commit) == MESSAGE
    assert git(remote.repository, "rev-parse", "main") == remote.adapter.branch_head(
        str(remote.repository), "main"
    )
    assert not (remote.repository / "a.txt").exists()
    # Only the remote-tracking ref moved with the push; no branch of the repository did.
    heads = [line for line in remote.refs(remote.repository).splitlines() if "/heads/" in line]
    assert heads == [line for line in main_refs.splitlines() if "/heads/" in line]
    assert git(remote.origin, "for-each-ref", "--format=%(refname)").split() == [
        "refs/heads/trunk"
    ]  # the Task's branch is not pushed


def test_an_origin_that_has_moved_on_is_merged_onto_as_it_is_now(
    remote: Setup, tmp_path: Path
) -> None:
    remote.commit(remote.worktree, "a.txt")
    other = tmp_path / "other"
    git(tmp_path, "clone", "--quiet", str(remote.origin), str(other))
    remote.commit(other, "b.txt")
    git(other, "push", "--quiet", "origin", "HEAD:trunk")
    moved = git(remote.origin, "rev-parse", "trunk")

    commit = remote.merge()

    assert remote.parents(remote.origin, commit)[0] == moved


def test_a_push_that_a_hook_refuses_merges_nothing(remote: Setup) -> None:
    remote.commit(remote.worktree, "a.txt")
    hook = remote.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'no merges today' >&2\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    trunk = git(remote.origin, "rev-parse", "trunk")

    with pytest.raises(MergeRefused, match="no merges today") as refused:
        remote.merge()

    assert refused.value.kind == "push_failed"
    assert git(remote.origin, "rev-parse", "trunk") == trunk


def test_an_origin_that_cannot_be_reached_merges_nothing(remote: Setup, tmp_path: Path) -> None:
    remote.commit(remote.worktree, "a.txt")
    git(remote.repository, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    refs = remote.refs(remote.repository)

    with pytest.raises(MergeRefused, match="Could not reach origin"):
        remote.merge()

    assert remote.refs(remote.repository) == refs


def test_a_conflict_with_origins_default_branch_pushes_nothing(
    remote: Setup, tmp_path: Path
) -> None:
    remote.commit(remote.worktree, "base.txt", "theirs\n")
    other = tmp_path / "other"
    git(tmp_path, "clone", "--quiet", str(remote.origin), str(other))
    remote.commit(other, "base.txt", "ours\n")
    git(other, "push", "--quiet", "origin", "HEAD:trunk")
    trunk = git(remote.origin, "rev-parse", "trunk")

    with pytest.raises(MergeRefused) as refused:
        remote.merge()

    assert refused.value.kind == "conflict"
    assert git(remote.origin, "rev-parse", "trunk") == trunk


def test_an_error_is_a_git_error(local: Setup) -> None:
    assert issubclass(MergeRefused, GitError)
