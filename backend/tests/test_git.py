"""The git adapter, against temporary repositories.

Those that say what any adapter does run against the fake the other tests use too, so that it
behaves as the real one does.
"""

import contextlib
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from fake_git import FakeGit
from git_repository import GitRepositories, git

from cdeck.git import BranchNotRestored, Git, GitCli, GitError, MergeConflict, NewWorktree


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the user's git config from the adapter, as the tests can't have it say anything."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


HEAVY_FIXTURES = {"real"}  # see heavy_tests.py


@dataclass
class World:
    """An adapter, and the repositories it works on."""

    adapter: Git
    worktrees_directory: Path
    repository: Path  # the main checkout, with one commit
    root: Path  # a directory outside every repository
    repositories: GitRepositories | FakeGit

    def branches(self) -> dict[str, str]:
        """The branches made since the repository was, by name."""
        found = self.repositories.branches_of(self.repository)
        return {name: commit for name, commit in found.items() if name != "main"}

    def worktrees(self) -> list[Path]:
        return self.repositories.worktrees_of(self.repository)


def real_world(tmp_path: Path) -> World:
    worktrees = tmp_path / "data" / "worktrees"
    world = World(
        GitCli(worktrees), worktrees, tmp_path / "repository", tmp_path, GitRepositories()
    )
    world.repositories.make_repository(world.repository)
    return world


@pytest.fixture(params=[pytest.param("real", marks=pytest.mark.heavy), "fake"])
def world(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    if request.param == "real":
        return real_world(tmp_path)
    fake = FakeGit(tmp_path / "data" / "worktrees")
    fake.make_repository(tmp_path / "repository")
    return World(fake, fake.worktrees_directory, tmp_path / "repository", tmp_path, fake)


@pytest.fixture
def real(tmp_path: Path) -> World:
    return real_world(tmp_path)


def test_refs_name_every_branch_and_tag_with_its_commit(world: World) -> None:
    world.repositories.make_branch(world.repository, "topic")
    world.repositories.make_tag(world.repository, "v1")  # which the fake begins with
    head = world.repositories.head_of(world.repository)

    assert world.adapter.refs(str(world.repository)) == {
        "refs/heads/main": head,
        "refs/heads/topic": head,
        "refs/tags/v1": head,
    }


def test_refs_of_a_directory_in_no_repository_are_refused(world: World) -> None:
    with pytest.raises(GitError):
        world.adapter.refs(str(world.root))


def test_a_commit_is_on_a_branch_for_as_long_as_a_branch_holds_it(world: World) -> None:
    repository = str(world.repository)
    world.repositories.commit(world.repository)
    made = world.adapter.add_worktree(repository, "topic")
    shared = world.repositories.head_of(world.repository)
    world.repositories.commit(Path(made.path))
    own = world.repositories.head_of(Path(made.path))
    assert world.adapter.is_on_a_branch(repository, own)

    world.repositories.delete_branch(world.repository, "topic")

    assert not world.adapter.is_on_a_branch(repository, own)
    assert world.adapter.is_on_a_branch(repository, shared)


def test_a_commit_the_repository_lacks_is_not_told_to_be_on_no_branch(real: World) -> None:
    with pytest.raises(GitError):
        real.adapter.is_on_a_branch(str(real.repository), "1" * 40)


def test_without_an_origin_its_default_branch_is_not_known(world: World) -> None:
    assert world.adapter.known_origin_default(str(world.repository)) is None


def test_the_default_branch_of_origin_is_known_as_noted_without_asking_it(
    real: World, tmp_path: Path
) -> None:
    origin, repository = tmp_path / "origin.git", str(real.repository)
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=trunk", str(origin))
    git(real.repository, "remote", "add", "origin", str(origin))
    git(real.repository, "push", "--quiet", "origin", "main:trunk")
    git(real.repository, "remote", "set-head", "origin", "trunk")
    pushed = real.repositories.head_of(real.repository)
    real.repositories.commit(real.repository)
    shutil.rmtree(origin)

    assert real.adapter.known_origin_default(repository) == pushed
    git(real.repository, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    assert real.adapter.known_origin_default(repository) is None


def test_a_checkout_and_a_folder_in_it_are_in_a_repository(world: World) -> None:
    (world.repository / "folder").mkdir()

    world.adapter.check_repository(str(world.repository))
    world.adapter.check_repository(str(world.repository / "folder"))


def test_the_checkouts_and_folders_of_a_repository_are_in_the_same_one(world: World) -> None:
    (world.repository / "folder").mkdir()
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")

    for other in (world.repository / "folder", Path(made.path)):
        assert world.adapter.different_repositories(str(world.repository), str(other)) is False
        assert world.adapter.different_repositories(str(other), str(world.repository)) is False


def test_a_checkout_of_another_repository_is_in_a_different_one(world: World) -> None:
    other = world.root / "elsewhere"
    world.repositories.make_repository(other)

    assert world.adapter.different_repositories(str(world.repository), str(other)) is True
    assert world.adapter.different_repositories(str(other), str(world.repository)) is True


@pytest.mark.parametrize("name", ["plain", "missing"])
def test_a_directory_in_no_repository_is_not_known_to_be_in_a_different_one(
    world: World, name: str
) -> None:
    other = world.root / name
    if name == "plain":
        other.mkdir()

    assert world.adapter.different_repositories(str(world.repository), str(other)) is False
    assert world.adapter.different_repositories(str(other), str(world.repository)) is False


def test_a_repository_git_cannot_read_is_not_known_to_be_a_different_one(real: World) -> None:
    other = real.root / "elsewhere"
    real.repositories.make_repository(other)
    (other / ".git" / "config").write_text("[broken")

    assert real.adapter.different_repositories(str(real.repository), str(other)) is False


@pytest.mark.parametrize("name", ["plain", "missing"])
def test_a_directory_in_no_repository_is_refused_with_the_reason(world: World, name: str) -> None:
    (world.root / "plain").mkdir()
    expected = "not a git repository" if name == "plain" else "does not exist"

    with pytest.raises(GitError, match=expected):
        world.adapter.check_repository(str(world.root / name))


def test_a_new_worktree_is_outside_the_repository_on_a_new_branch_from_head(world: World) -> None:
    head = world.repositories.head_of(world.repository)
    (world.repository / "uncommitted.txt").write_text("stays here")

    made = world.adapter.add_worktree(str(world.repository), "cdeck/1-title")

    path = Path(made.path)
    assert path.is_relative_to(world.worktrees_directory.resolve())
    assert not path.is_relative_to(world.repository.resolve())
    assert (made.branch, made.base) == ("cdeck/1-title", head)
    assert world.repositories.branch_of(path) == "cdeck/1-title"
    assert world.repositories.head_of(path) == head
    assert world.branches() == {"cdeck/1-title": head}
    assert world.worktrees() == [path]
    assert not (path / "uncommitted.txt").exists()
    assert (world.repository / "uncommitted.txt").read_text() == "stays here"


def test_a_new_worktree_starts_at_the_base_it_is_given(world: World) -> None:
    world.repositories.make_branch(world.repository, "cdeck/1-blocker")
    blocker = world.repositories.head_of(world.repository)
    world.repositories.commit(world.repository)
    assert world.repositories.head_of(world.repository) != blocker

    made = world.adapter.add_worktree(str(world.repository), "cdeck/2-child", "cdeck/1-blocker")

    assert made.base == blocker
    assert world.repositories.head_of(Path(made.path)) == blocker
    assert world.branches()["cdeck/2-child"] == blocker


def test_the_default_base_is_the_commit_a_new_worktree_starts_at_without_one(
    world: World,
) -> None:
    world.repositories.commit(world.repository)
    head = world.repositories.head_of(world.repository)

    assert world.adapter.default_base(str(world.repository)) == head
    made = world.adapter.add_worktree(
        str(world.repository), "cdeck/1", world.adapter.default_base(str(world.repository))
    )
    assert made.base == head


def test_a_taken_branch_name_gets_a_number_and_what_had_it_is_left(world: World) -> None:
    world.repositories.make_branch(world.repository, "cdeck/1-title")
    old = world.repositories.head_of(world.repository)
    world.repositories.commit(world.repository)
    new = world.repositories.head_of(world.repository)

    second = world.adapter.add_worktree(str(world.repository), "cdeck/1-title")
    third = world.adapter.add_worktree(str(world.repository), "cdeck/1-title")

    assert [second.branch, third.branch] == ["cdeck/1-title-2", "cdeck/1-title-3"]
    assert second.path != third.path
    assert world.branches() == {
        "cdeck/1-title": old,
        "cdeck/1-title-2": new,
        "cdeck/1-title-3": new,
    }


def test_a_branch_named_like_the_folder_of_the_new_one_makes_it_do_without(world: World) -> None:
    world.repositories.make_branch(world.repository, "T-1")

    made = [world.adapter.add_worktree(str(world.repository), "T-1/title") for _ in range(2)]

    assert [worktree.branch for worktree in made] == ["T-1-title", "T-1-title-2"]


@pytest.mark.parametrize(
    ("branch", "name"),
    [("T-42/fix-it", "T-42-fix-it"), ("T-42", "T-42"), ("cdeck/42-fix-it", "42-fix-it")],
)
def test_the_directory_of_a_worktree_is_named_after_its_branch_and_not_nested(
    world: World, branch: str, name: str
) -> None:
    first = Path(world.adapter.add_worktree(str(world.repository), branch).path)
    shutil.rmtree(first)
    again = world.adapter.restore_worktree(str(world.repository), branch, str(first))

    assert again is not None
    for path in (first, Path(again.path)):
        assert re.fullmatch(re.escape(name) + "-[0-9a-f]{8}", path.name)
    assert first.parent == Path(again.path).parent


def test_a_folder_of_the_checkout_has_its_counterpart_in_the_worktree(world: World) -> None:
    world.repositories.commit_folder(world.repository, "apps/web")
    folder = world.repository / "apps" / "web"

    made = world.adapter.add_worktree(str(folder), "cdeck/1")

    found = world.adapter.directory_in_worktree(str(folder), made.path)
    assert found == str(Path(made.path) / "apps" / "web")
    top = world.adapter.directory_in_worktree(str(world.repository), made.path)
    assert top == made.path


def test_a_folder_the_worktree_lacks_is_refused(world: World) -> None:
    (world.repository / "untracked").mkdir()
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")

    with pytest.raises(GitError, match="untracked"):
        world.adapter.directory_in_worktree(str(world.repository / "untracked"), made.path)


def test_a_worktree_on_another_branch_since_is_still_usable(world: World) -> None:
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    world.repositories.switch_branch(Path(made.path), "elsewhere")

    assert world.adapter.directory_in_worktree(str(world.repository), made.path) == made.path


@pytest.mark.parametrize("damage", ["removed", "without .git", "of another repository"])
def test_a_worktree_that_cannot_be_used_is_refused(world: World, damage: str) -> None:
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    directory = world.repository
    if damage == "removed":
        shutil.rmtree(made.path)
    elif damage == "without .git":
        (Path(made.path) / ".git").unlink()
    else:
        directory = world.root / "other"
        world.repositories.make_repository(directory)

    with pytest.raises(GitError):
        world.adapter.directory_in_worktree(str(directory), made.path)


def test_a_discarded_worktree_goes_with_what_it_holds_and_its_empty_branch(world: World) -> None:
    kept = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    made = world.adapter.add_worktree(str(world.repository), "cdeck/2")
    (Path(made.path) / "untracked.txt").write_text("made by the attempt")

    world.adapter.discard_worktree(made)

    assert not Path(made.path).exists()
    assert world.worktrees() == [Path(kept.path)]
    assert list(world.branches()) == ["cdeck/1"]


def test_discarding_a_worktree_keeps_a_branch_that_was_committed_to(world: World) -> None:
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    world.repositories.commit(Path(made.path))
    committed = world.repositories.head_of(Path(made.path))

    world.adapter.discard_worktree(made)

    assert not Path(made.path).exists()
    assert world.branches() == {"cdeck/1": committed}


def test_discarding_a_worktree_already_gone_is_not_an_error(world: World) -> None:
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    world.adapter.discard_worktree(made)

    world.adapter.discard_worktree(made)

    assert world.worktrees() == []


def deleted_worktree(world: World, branch: str = "cdeck/1") -> NewWorktree:
    """A Worktree whose directory was deleted by hand, with a commit on its branch."""
    made = world.adapter.add_worktree(str(world.repository), branch)
    world.repositories.commit(Path(made.path))
    shutil.rmtree(made.path)
    return made


@pytest.mark.parametrize("merged", [False, True], ids=["unmerged", "merged"])
def test_a_deleted_worktree_is_made_again_with_its_branch_as_it_is(
    world: World, merged: bool
) -> None:
    gone = deleted_worktree(world)
    if merged:  # nothing is on the branch that the main checkout lacks
        world.repositories.delete_branch(world.repository, "cdeck/1")
        world.repositories.make_branch(world.repository, "cdeck/1")
        world.repositories.commit(world.repository)
    branches = world.branches()

    made = world.adapter.restore_worktree(str(world.repository), "cdeck/1", gone.path)

    assert made is not None
    path = Path(made.path)
    assert path.parent == world.worktrees_directory.resolve()
    assert made.path != gone.path
    assert (made.branch, made.base) == ("cdeck/1", None)
    assert world.repositories.branch_of(path) == "cdeck/1"
    assert world.repositories.head_of(path) == branches["cdeck/1"]
    assert world.branches() == branches
    assert world.worktrees() == [path]


@pytest.mark.parametrize("under_it", [False, True], ids=["nothing", "only a branch under it"])
def test_without_the_branch_nothing_is_restored_and_the_old_registration_goes(
    world: World, under_it: bool
) -> None:
    gone = deleted_worktree(world)
    world.repositories.delete_branch(world.repository, "cdeck/1")
    if under_it:
        world.repositories.make_branch(world.repository, "cdeck/1/deeper")
    branches = world.branches()

    assert world.adapter.restore_worktree(str(world.repository), "cdeck/1", gone.path) is None

    assert world.worktrees() == []
    assert world.branches() == branches


def test_restoring_leaves_the_registrations_of_other_deleted_worktrees(world: World) -> None:
    other = deleted_worktree(world, "cdeck/2")
    gone = deleted_worktree(world)

    made = world.adapter.restore_worktree(str(world.repository), "cdeck/1", gone.path)

    assert made is not None
    assert sorted(world.worktrees()) == sorted([Path(other.path), Path(made.path)])


def test_a_locked_registration_of_a_deleted_worktree_stays_and_refuses(world: World) -> None:
    gone = deleted_worktree(world)
    world.repositories.lock(world.repository, Path(gone.path))
    branches = world.branches()

    with pytest.raises(GitError, match="locked"):
        world.adapter.restore_worktree(str(world.repository), "cdeck/1", gone.path)

    assert world.worktrees() == [Path(gone.path)]
    assert world.branches() == branches
    assert list(world.worktrees_directory.iterdir()) == []


@pytest.mark.parametrize("where", ["main checkout", "another Worktree"])
def test_a_branch_checked_out_elsewhere_is_not_restored(world: World, where: str) -> None:
    first = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    if where == "main checkout":
        world.adapter.discard_worktree(replace(first, base=None))
        world.repositories.check_out(world.repository, "cdeck/1")
    branches, worktrees = world.branches(), world.worktrees()

    # `old_path` is not the one holding the branch.
    with pytest.raises(GitError, match="already"):
        world.adapter.restore_worktree(
            str(world.repository), "cdeck/1", str(world.worktrees_directory / "earlier")
        )

    assert (world.branches(), world.worktrees()) == (branches, worktrees)
    assert [path.is_dir() for path in worktrees] == [True] * len(worktrees)


def test_the_registration_of_a_worktree_that_is_there_is_not_removed(world: World) -> None:
    broken = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    (Path(broken.path) / ".git").unlink()
    (Path(broken.path) / "kept.txt").write_text("kept")

    with pytest.raises(GitError):
        world.adapter.restore_worktree(str(world.repository), "cdeck/1", broken.path)

    assert (Path(broken.path) / "kept.txt").read_text() == "kept"
    assert world.worktrees() == [Path(broken.path)]


def test_unregistering_a_deleted_worktree_frees_its_branch_and_touches_no_other(
    world: World,
) -> None:
    other = deleted_worktree(world, "cdeck/2")
    gone = deleted_worktree(world)
    branches = world.branches()

    world.adapter.unregister_deleted_worktree(str(world.repository), gone.path)

    assert world.worktrees() == [Path(other.path)]
    assert world.branches() == branches
    assert world.adapter.restore_worktree(str(world.repository), "cdeck/1", None) is not None


@pytest.mark.parametrize("kept", ["locked", "there", "no repository"])
def test_a_registration_that_is_not_to_be_removed_is_left_without_an_error(
    world: World, kept: str
) -> None:
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    directory = world.repository
    if kept != "there":
        shutil.rmtree(made.path)
    if kept == "locked":
        world.repositories.lock(world.repository, Path(made.path))
    elif kept == "no repository":
        directory = world.root / "missing"

    world.adapter.unregister_deleted_worktree(str(directory), made.path)

    assert world.worktrees() == [Path(made.path)]


@pytest.mark.parametrize("old", [None, "another"], ids=["no old path", "another old path"])
def test_restoring_removes_the_registration_of_a_gone_worktree_of_its_own_with_the_branch(
    world: World, old: str | None
) -> None:
    other = deleted_worktree(world, "cdeck/2")
    gone = deleted_worktree(world)
    branches = world.branches()
    old_path = None if old is None else str(world.worktrees_directory / old)

    made = world.adapter.restore_worktree(str(world.repository), "cdeck/1", old_path)

    assert made is not None and made.path != gone.path
    assert world.repositories.head_of(Path(made.path)) == branches["cdeck/1"]
    assert sorted(world.worktrees()) == sorted([Path(other.path), Path(made.path)])
    assert world.branches() == branches


def test_restoring_leaves_a_locked_registration_that_holds_the_branch_and_refuses(
    world: World,
) -> None:
    gone = deleted_worktree(world)
    world.repositories.lock(world.repository, Path(gone.path))
    branches = world.branches()

    with pytest.raises(GitError, match="already"):
        world.adapter.restore_worktree(str(world.repository), "cdeck/1", None)

    assert world.worktrees() == [Path(gone.path)]
    assert world.branches() == branches
    assert list(world.worktrees_directory.iterdir()) == []


def test_restoring_leaves_a_gone_registration_outside_the_worktrees_directory(
    world: World,
) -> None:
    # Made by an adapter with a directory of its own, whose name begins like the other's.
    elsewhere = world.worktrees_directory.with_name("worktrees-elsewhere")
    if isinstance(world.repositories, FakeGit):
        own, world.repositories.worktrees_directory = world.worktrees_directory, elsewhere
        gone = deleted_worktree(world)
        world.repositories.worktrees_directory = own
    else:
        gone = deleted_worktree(replace(world, adapter=GitCli(elsewhere)))
    branches = world.branches()

    with pytest.raises(GitError, match="already"):
        world.adapter.restore_worktree(str(world.repository), "cdeck/1", None)

    assert world.worktrees() == [Path(gone.path)]
    assert world.branches() == branches


@pytest.mark.parametrize("old_path", [False, True], ids=["no old path", "old path"])
def test_a_registration_of_its_own_whose_directory_is_there_is_left(
    world: World, old_path: bool
) -> None:
    held = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    (Path(held.path) / ".git").unlink()

    with pytest.raises(GitError, match="already"):
        world.adapter.restore_worktree(
            str(world.repository),
            "cdeck/1",
            str(world.worktrees_directory / "earlier") if old_path else None,
        )

    assert Path(held.path).is_dir()
    assert world.worktrees() == [Path(held.path)]


def test_a_worktree_forgotten_while_the_directory_was_missing_can_be_made_again(
    world: World,
) -> None:
    gone = deleted_worktree(world)
    branches = world.branches()
    missing = world.root / "missing"
    world.adapter.remove_worktree(str(missing), gone.path, discard=False)
    assert world.worktrees() == [Path(gone.path)]  # git was not told

    made = world.adapter.restore_worktree(str(world.repository), "cdeck/1", None)

    assert made is not None
    assert world.worktrees() == [Path(made.path)]
    assert world.branches() == branches


def test_a_discarded_restored_worktree_leaves_its_branch(world: World) -> None:
    gone = deleted_worktree(world)
    branches = world.branches()
    made = world.adapter.restore_worktree(str(world.repository), "cdeck/1", gone.path)
    assert made is not None

    world.adapter.discard_worktree(made)

    assert not Path(made.path).exists()
    assert world.worktrees() == []
    assert world.branches() == branches


# What only the real adapter has to deal with.


def untouched_branch(world: World) -> NewWorktree:
    """A deleted Worktree whose branch is still where it began, as an empty branch is."""
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")
    shutil.rmtree(made.path)
    return made


@pytest.mark.parametrize(
    ("script", "why"), [("exit 1", "post-checkout|status"), ("sleep 30", "did not finish")]
)
def test_a_restoring_that_fails_half_made_leaves_the_branch(
    real: World, script: str, why: str
) -> None:
    gone = untouched_branch(real)
    branches = real.branches()
    post_checkout_hook(real.repository, f"echo post-checkout >&2\n{script}")
    adapter = GitCli(real.worktrees_directory, add_timeout_seconds=0.5)

    with pytest.raises(GitError, match=why):
        adapter.restore_worktree(str(real.repository), "cdeck/1", gone.path)

    assert real.branches() == branches
    assert real.worktrees() == []
    assert list(real.worktrees_directory.iterdir()) == []


def test_a_worktree_is_restored_when_the_whole_worktrees_directory_was_deleted(
    real: World,
) -> None:
    gone = deleted_worktree(real)
    real.worktrees_directory.rmdir()

    made = real.adapter.restore_worktree(str(real.repository), "cdeck/1", gone.path)

    assert made is not None
    assert real.worktrees() == [Path(made.path)]


def test_a_deleted_worktree_pruned_by_the_user_is_restored(real: World) -> None:
    gone = deleted_worktree(real)
    git(real.repository, "worktree", "prune")

    made = real.adapter.restore_worktree(str(real.repository), "cdeck/1", gone.path)

    assert made is not None
    assert real.worktrees() == [Path(made.path)]


@pytest.mark.parametrize("kind", ["bare", "git directory"])
def test_a_directory_without_a_checkout_is_not_in_a_repository(real: World, kind: str) -> None:
    directory = real.repository / ".git"
    if kind == "bare":
        directory = real.root / "bare"
        git(real.root, "init", "--quiet", "--bare", str(directory))

    with pytest.raises(GitError):
        real.adapter.check_repository(str(directory))


def test_a_directory_inside_a_repository_but_not_a_worktree_of_it_is_refused(
    real: World,
) -> None:
    inside = real.repository / "folder"
    inside.mkdir()

    with pytest.raises(GitError):
        real.adapter.directory_in_worktree(str(real.repository), str(inside))


def test_a_folder_that_leads_out_of_the_worktree_is_refused(real: World) -> None:
    real.repositories.commit_folder(real.repository, "app")
    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")
    shutil.rmtree(Path(made.path) / "app")
    (Path(made.path) / "app").symlink_to(real.repository / "app")

    with pytest.raises(GitError):
        real.adapter.directory_in_worktree(str(real.repository / "app"), made.path)


def test_a_repository_without_a_commit_gets_no_worktree(real: World) -> None:
    empty = real.root / "empty"
    empty.mkdir()
    git(empty, "init", "--quiet")

    real.adapter.check_repository(str(empty))
    with pytest.raises(GitError, match="commit"):
        real.adapter.add_worktree(str(empty), "cdeck/1")

    assert_nothing_made(real, empty)


def assert_nothing_made(world: World, repository: Path | None = None) -> None:
    repository = repository or world.repository
    found = world.repositories.branches_of(repository)
    assert [name for name in found if name.startswith("cdeck/")] == []
    assert world.repositories.worktrees_of(repository) == []
    made = world.worktrees_directory
    assert not made.exists() or list(made.iterdir()) == []


def post_checkout_hook(repository: Path, script: str) -> None:
    hook = repository / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\n{script}\n")
    hook.chmod(0o755)


def test_a_worktree_that_fails_half_made_is_removed_with_its_branch(real: World) -> None:
    post_checkout_hook(real.repository, "echo the hook says no >&2\nexit 1")

    with pytest.raises(GitError, match="the hook says no"):
        real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert_nothing_made(real)


def test_a_git_that_does_not_finish_is_ended_and_leaves_nothing(real: World) -> None:
    post_checkout_hook(real.repository, "sleep 30")
    adapter = GitCli(real.worktrees_directory, add_timeout_seconds=0.5)

    with pytest.raises(GitError, match="did not finish"):
        adapter.add_worktree(str(real.repository), "cdeck/1")

    assert_nothing_made(real)


def reference_hook(repository: Path, script: str) -> None:
    """Have git run the script once it has changed a ref."""
    hook = repository / ".git" / "hooks" / "reference-transaction"
    hook.write_text(f'#!/bin/sh\n[ "$1" = committed ] || exit 0\n{script}\n')
    hook.chmod(0o755)


def test_a_branch_made_by_a_git_that_does_not_finish_is_removed_and_no_other(
    real: World,
) -> None:
    real.repositories.make_branch(real.repository, "cdeck/1")  # at HEAD, as the new one is
    before = real.repositories.branches_of(real.repository)
    reference_hook(real.repository, "sleep 30")
    adapter = GitCli(real.worktrees_directory, ref_timeout_seconds=0.5)

    with pytest.raises(GitError, match="did not finish"):
        adapter.add_worktree(str(real.repository), "cdeck/1")

    assert real.repositories.branches_of(real.repository) == before
    assert real.repositories.worktrees_of(real.repository) == []


def test_a_branch_made_as_cdeck_is_interrupted_is_removed(real: World, tmp_path: Path) -> None:
    once = tmp_path / "interrupted"
    reference_hook(
        real.repository,
        f'[ -e "{once}" ] && exit 0\ntouch "{once}"\nkill -INT {os.getpid()}\nsleep 30',
    )

    with pytest.raises(KeyboardInterrupt):
        real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert_nothing_made(real)


@pytest.mark.parametrize(
    ("in_the_way", "name"), [("cdeck", "cdeck-1"), ("cdeck/1/deeper", "cdeck/1-2")]
)
def test_a_branch_in_the_way_of_the_name_is_left(real: World, in_the_way: str, name: str) -> None:
    real.repositories.make_branch(real.repository, in_the_way)
    before = real.repositories.branches_of(real.repository)

    assert real.adapter.add_worktree(str(real.repository), "cdeck/1").branch == name
    assert real.repositories.branches_of(real.repository).items() >= before.items()


def test_a_worktree_removed_by_hand_keeps_its_branch_name_and_registration(real: World) -> None:
    gone = real.adapter.add_worktree(str(real.repository), "cdeck/1")
    shutil.rmtree(gone.path)
    git(real.repository, "update-ref", "-d", "refs/heads/cdeck/1")  # the branch too

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert made.branch == "cdeck/1-2"
    assert made.path != gone.path
    assert sorted(real.worktrees()) == sorted([Path(gone.path), Path(made.path)])


def test_adapters_sharing_a_data_directory_make_worktrees_at_once(real: World) -> None:
    adapters = [GitCli(real.worktrees_directory) for _ in range(4)]

    with ThreadPoolExecutor() as pool:
        made = list(pool.map(lambda a: a.add_worktree(str(real.repository), "cdeck/1"), adapters))

    assert len({w.branch for w in made}) == len({w.path for w in made}) == 4
    for worktree in made:
        assert real.repositories.branch_of(Path(worktree.path)) == worktree.branch


def test_git_variables_cdeck_inherits_change_nothing(
    real: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = real.root / "other"
    real.repositories.make_repository(other)
    before = real.repositories.branches_of(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_COMMON_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / "index"))
    (real.root / "plain").mkdir()

    with pytest.raises(GitError):
        real.adapter.check_repository(str(real.root / "plain"))
    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert real.adapter.directory_in_worktree(str(real.repository), made.path) == made.path
    assert real.repositories.worktrees_of(real.repository) == [Path(made.path)]
    assert real.repositories.branches_of(other) == before
    assert not (other / "index").exists()


def test_git_is_told_to_ask_for_nothing(real: World, tmp_path: Path) -> None:
    seen = tmp_path / "seen"
    post_checkout_hook(
        real.repository,
        f'{{ echo "$GIT_TERMINAL_PROMPT"; if read line; then echo input; fi; }} > "{seen}"',
    )

    real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert seen.read_text() == "0\n"


def test_worktrees_are_made_in_cdecks_data_directory(
    real: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))

    made = GitCli().add_worktree(str(real.repository), "cdeck/1")

    assert Path(made.path).parent == (tmp_path / "xdg" / "cdeck" / "worktrees").resolve()
    assert os.stat(Path(made.path).parent).st_mode & 0o777 == 0o700


# The base of a new branch: the default branch of `origin`, where that can be had.


def add_origin(world: World) -> Path:
    """Give the repository a remote `origin`, whose default branch `trunk` holds a commit the
    repository has yet to fetch.
    """
    origin = world.root / "origin"
    origin.mkdir()
    git(origin, "init", "--quiet", "--initial-branch=trunk")
    git(origin, "commit", "--quiet", "--allow-empty", "-m", "on the remote")
    git(world.repository, "remote", "add", "origin", str(origin))
    return origin


def test_a_new_branch_starts_from_origins_default_branch_as_just_fetched(real: World) -> None:
    origin = add_origin(real)
    git(real.repository, "fetch", "--quiet", "origin")
    real.repositories.commit(origin)  # which only a new fetch brings

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    latest = real.repositories.head_of(origin)
    assert made.base == latest
    assert real.repositories.head_of(Path(made.path)) == latest
    assert real.branches() == {"cdeck/1": latest}


def local_origin_head(repository: Path, branch: str) -> None:
    """Have the repository note locally which branch of `origin` is its default one."""
    ref = f"refs/remotes/origin/{branch}"
    git(repository, "symbolic-ref", "refs/remotes/origin/HEAD", ref)


def origin_that_names_no_default_branch(world: World) -> Path:
    """An `origin` that can be fetched from but has no branch at its HEAD."""
    origin = add_origin(world)
    git(origin, "branch", "other")
    git(origin, "switch", "--quiet", "--detach")
    return origin


def test_origins_default_branch_is_taken_from_the_repository_if_origin_does_not_say(
    real: World,
) -> None:
    origin = origin_that_names_no_default_branch(real)
    git(real.repository, "fetch", "--quiet", "origin")
    local_origin_head(real.repository, "trunk")

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert made.base == git(origin, "rev-parse", "trunk")


@pytest.mark.parametrize(
    "unknown",
    ["no origin", "origin cannot be reached", "no default branch", "default branch not fetched"],
)
def test_without_an_up_to_date_default_branch_of_origin_a_new_branch_starts_from_head(
    real: World, unknown: str
) -> None:
    if unknown == "no default branch":
        origin_that_names_no_default_branch(real)
    elif unknown != "no origin":
        origin = add_origin(real)
        git(real.repository, "fetch", "--quiet", "origin")
        local_origin_head(real.repository, "trunk")
        if unknown == "origin cannot be reached":
            shutil.rmtree(origin)  # what was fetched before is not used either
        else:
            git(real.repository, "update-ref", "-d", "refs/remotes/origin/trunk")
            only = "+refs/heads/none*:refs/remotes/origin/none*"
            git(real.repository, "config", "remote.origin.fetch", only)
    real.repositories.commit(real.repository)
    head = real.repositories.head_of(real.repository)

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert made.base == head
    assert real.branches() == {"cdeck/1": head}


@pytest.mark.parametrize("slow", ["fetch", "asking for the default branch"])
def test_an_origin_that_takes_too_long_is_given_up_on_and_does_not_stop_the_worktree(
    real: World, tmp_path: Path, slow: str
) -> None:
    origin = add_origin(real)
    git(real.repository, "fetch", "--quiet", "origin")
    local_origin_head(real.repository, "trunk")
    real.repositories.commit(origin)
    # Answers the fetch, which comes first, only if it is the next command that is to be slow.
    answered = tmp_path / "answered"
    if slow != "fetch":
        once = f'if [ ! -e "{answered}" ]; then touch "{answered}"; exec git-upload-pack "$@"; fi'
    else:
        once = ""
    upload_pack = tmp_path / "slow-upload-pack"
    upload_pack.write_text(f"#!/bin/sh\n{once}\nsleep 30\n")
    upload_pack.chmod(0o755)
    git(real.repository, "config", "remote.origin.uploadpack", str(upload_pack))
    adapter = GitCli(real.worktrees_directory, network_timeout_seconds=1.0)
    started_at = time.monotonic()

    made = adapter.add_worktree(str(real.repository), "cdeck/1")

    assert time.monotonic() - started_at < 10
    if slow == "fetch":
        assert made.base == real.repositories.head_of(real.repository)
    else:  # what was just fetched is used, under the name noted in the repository
        assert made.base == real.repositories.head_of(origin)


def test_a_directory_called_origin_is_not_taken_for_a_remote(real: World) -> None:
    other = real.repository / "origin"
    real.repositories.make_repository(other)
    git(real.repository, "fetch", "--quiet", str(other))
    git(real.repository, "update-ref", "refs/remotes/origin/main", "FETCH_HEAD")
    head = real.repositories.head_of(real.repository)

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert made.base == head


# The files copied into a new Worktree.


def write(directory: Path, files: dict[str, str]) -> None:
    """Write each file, by its path relative to the directory."""
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def files_of(worktree: str) -> dict[str, str]:
    """The files a Worktree holds, `.git` aside, by their paths relative to it."""
    top = Path(worktree)
    found = (path for path in top.rglob("*") if path.is_file() and path != top / ".git")
    return {str(path.relative_to(top)): path.read_text() for path in found}


def test_the_ignored_files_worktreeinclude_matches_are_copied_and_no_others(real: World) -> None:
    write(
        real.repository,
        {
            ".gitignore": ".env*\n/secrets/\nbuild/\n",
            ".worktreeinclude": ".env*\n!.env.skipped\nsecrets/\nnotes.txt\n",
            # Ignored and matched, wherever they are.
            ".env": "root",
            "apps/web/.env.local": "nested",
            "secrets/deep/key": "in a matched directory",
            # Ignored, not matched.
            "build/output": "built",
            ".env.skipped": "left out again",
            # Matched, not ignored.
            "notes.txt": "untracked",
        },
    )

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert files_of(made.path) == {
        ".env": "root",
        "apps/web/.env.local": "nested",
        "secrets/deep/key": "in a matched directory",
    }


@pytest.mark.parametrize("include", [None, "", "nothing-by-this-name\n"])
def test_nothing_is_copied_unless_worktreeinclude_matches_it(
    real: World, include: str | None
) -> None:
    write(real.repository, {".gitignore": ".env\n", ".env": "secret"})
    if include is not None:
        write(real.repository, {".worktreeinclude": include})

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert files_of(made.path) == {}


def test_a_worktree_made_again_gets_the_matched_files_and_fetches_nothing(real: World) -> None:
    origin = add_origin(real)
    gone = deleted_worktree(real)
    real.repositories.commit(origin)
    fetched = git(real.repository, "rev-parse", "refs/remotes/origin/trunk")
    write(real.repository, {".gitignore": ".env\n", ".worktreeinclude": ".env\n", ".env": "now"})

    made = real.adapter.restore_worktree(str(real.repository), "cdeck/1", gone.path)

    assert made is not None
    assert files_of(made.path) == {".env": "now"}
    assert git(real.repository, "rev-parse", "refs/remotes/origin/trunk") == fetched


def test_the_worktreeinclude_at_the_top_of_the_checkout_holds_for_a_folder_of_it(
    real: World,
) -> None:
    real.repositories.commit_folder(real.repository, "apps/web")
    write(
        real.repository,
        {
            ".gitignore": ".env\nother.env\n",
            ".worktreeinclude": ".env\n",
            "apps/web/.worktreeinclude": "other.env\n",
            "apps/web/other.env": "matched only further down",
            ".env": "above the folder",
        },
    )

    made = real.adapter.add_worktree(str(real.repository / "apps" / "web"), "cdeck/1")

    assert (Path(made.path) / ".env").read_text() == "above the folder"
    assert not (Path(made.path) / "apps" / "web" / "other.env").exists()


def test_a_matched_link_is_copied_as_a_link_and_not_followed(real: World) -> None:
    outside = real.root / "outside"
    write(outside, {"key": "elsewhere"})
    write(real.repository, {".gitignore": "to-*\n", ".worktreeinclude": "to-*\n"})
    targets = {
        "to-directory": outside,
        "to-file": outside / "key",
        "to-nothing": real.root / "nothing",
    }
    for name, target in targets.items():
        (real.repository / name).symlink_to(target)

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    top = Path(made.path)
    found = {p.name: os.readlink(p) for p in top.iterdir() if p.is_symlink()}
    assert found == {name: str(target) for name, target in targets.items()}


def test_a_repository_inside_the_checkout_is_not_copied(real: World) -> None:
    write(real.repository, {".gitignore": "vendor/\n", ".worktreeinclude": "vendor/\n"})
    real.repositories.make_repository(real.repository / "vendor" / "library")
    write(real.repository, {"vendor/note": "a file", "vendor/library/file": "its own"})

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert files_of(made.path) == {"vendor/note": "a file"}


def commit_on_origin(origin: Path, name: str) -> None:
    git(origin, "add", "--force", "--", name)
    git(origin, "commit", "--quiet", "-m", name)


def test_a_file_the_new_worktree_already_has_is_not_overwritten(real: World) -> None:
    origin = add_origin(real)
    write(origin, {".env": "committed"})
    commit_on_origin(origin, ".env")
    write(real.repository, {".gitignore": ".env\n", ".worktreeinclude": ".env\n", ".env": "mine"})

    made = real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert files_of(made.path) == {".env": "committed"}


def test_a_copy_that_a_committed_link_would_lead_out_of_the_worktree_is_refused(
    real: World,
) -> None:
    outside = real.root / "outside"
    outside.mkdir()
    origin = add_origin(real)
    (origin / "config").symlink_to(outside)
    commit_on_origin(origin, "config")
    write(
        real.repository,
        {".gitignore": "config/\n", ".worktreeinclude": "config/\n", "config/key": "secret"},
    )

    with pytest.raises(GitError, match="config/key"):
        real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert list(outside.iterdir()) == []
    assert_nothing_made(real)


@pytest.mark.parametrize("unreadable", ["z.env", ".worktreeinclude"])
def test_a_worktree_whose_files_cannot_be_copied_is_removed_with_its_branch(
    real: World, unreadable: str
) -> None:
    write(
        real.repository,
        {
            ".gitignore": "*.env\n.env\n",
            ".worktreeinclude": "*.env\n.env\n",
            ".env": "secret",
            "z.env": "secret too",
        },
    )
    (real.repository / unreadable).chmod(0)

    with pytest.raises(GitError, match=unreadable):
        real.adapter.add_worktree(str(real.repository), "cdeck/1")

    assert_nothing_made(real)


# Unfinished work and removal


def made(world: World) -> Path:
    return Path(world.adapter.add_worktree(str(world.repository), "cdeck/1").path)


def test_a_clean_worktree_holds_no_unfinished_work(world: World) -> None:
    worktree = made(world)

    assert world.adapter.unfinished_work(str(worktree)) is None


def test_a_worktree_deleted_by_hand_holds_no_unfinished_work(world: World) -> None:
    worktree = made(world)
    shutil.rmtree(worktree)

    assert world.adapter.unfinished_work(str(worktree)) is None


@pytest.mark.parametrize("damage", ["broken", "plain"])
def test_a_worktree_whose_state_cannot_be_checked_holds_unfinished_work(
    world: World, damage: str
) -> None:
    worktree = made(world)
    if damage == "broken":
        (worktree / ".git").unlink()
    else:
        shutil.rmtree(worktree)
        worktree.mkdir()

    why = world.adapter.unfinished_work(str(worktree))

    assert why is not None and "can't be checked" in why


def test_a_worktree_inside_another_checkout_cannot_be_checked(real: World) -> None:
    inside = real.repository / "folder"
    inside.mkdir()

    why = real.adapter.unfinished_work(str(inside))

    assert why is not None and "can't be checked" in why


def test_a_worktree_whose_repository_is_gone_cannot_be_checked(real: World) -> None:
    worktree = made(real)
    shutil.rmtree(real.repository)

    why = real.adapter.unfinished_work(str(worktree))

    assert why is not None and "can't be checked" in why


def commit_file(checkout: Path, name: str, text: str = "committed") -> None:
    (checkout / name).write_text(text)
    git(checkout, "add", "--", name)
    git(checkout, "commit", "--quiet", "-m", f"add {name}")


@pytest.mark.parametrize(
    "change", ["modified", "staged", "deleted", "untracked", "untracked in a folder"]
)
def test_uncommitted_changes_and_untracked_files_are_unfinished_work(
    real: World, change: str
) -> None:
    worktree = made(real)
    commit_file(worktree, "tracked.txt")
    if change == "modified":
        (worktree / "tracked.txt").write_text("changed")
    elif change == "staged":
        (worktree / "staged.txt").write_text("new")
        git(worktree, "add", "--", "staged.txt")
    elif change == "deleted":
        (worktree / "tracked.txt").unlink()
    elif change == "untracked":
        (worktree / "new.txt").write_text("new")
    else:
        (worktree / "deep" / "er").mkdir(parents=True)
        (worktree / "deep" / "er" / "new.txt").write_text("new")

    why = real.adapter.unfinished_work(str(worktree))

    assert why is not None and "uncommitted changes or untracked files" in why


def ignored_files(worktree: Path) -> None:
    """Commit an ignore rule and leave files it matches."""
    commit_file(worktree, ".gitignore", "*.log\nbuild/\n")
    (worktree / "debug.log").write_text("ignored")
    (worktree / "build").mkdir()
    (worktree / "build" / "out").write_text("ignored")


def test_ignored_files_are_not_unfinished_work(real: World) -> None:
    worktree = made(real)
    ignored_files(worktree)

    assert real.adapter.unfinished_work(str(worktree)) is None


def test_commits_on_a_detached_head_that_no_branch_contains_are_unfinished_work(
    real: World,
) -> None:
    worktree = made(real)
    git(worktree, "switch", "--quiet", "--detach")
    real.repositories.commit(worktree)

    why = real.adapter.unfinished_work(str(worktree))

    assert why is not None and "no branch contains" in why


def test_a_detached_head_that_a_local_branch_contains_is_not_unfinished_work(
    real: World,
) -> None:
    worktree = made(real)
    real.repositories.commit(worktree)  # on its branch
    git(worktree, "switch", "--quiet", "--detach")

    assert real.adapter.unfinished_work(str(worktree)) is None


def test_commits_only_a_remote_tracking_branch_or_tag_contains_are_unfinished_work(
    real: World,
) -> None:
    worktree = made(real)
    git(worktree, "switch", "--quiet", "--detach")
    real.repositories.commit(worktree)
    head = real.repositories.head_of(worktree)
    git(real.repository, "update-ref", "refs/remotes/origin/elsewhere", head)
    git(real.repository, "tag", "kept", head)

    why = real.adapter.unfinished_work(str(worktree))

    assert why is not None and "no branch contains" in why


def assert_holds_commits(world: World, worktree: Path, holder: str) -> None:
    """The Worktree, its tree clean, is unfinished for what holds commits there, and a discard
    removes it all the same.
    """
    assert git(worktree, "status", "--porcelain") == ""

    why = world.adapter.unfinished_work(str(worktree))

    assert why == f"it has commits that no branch contains, held by {holder}."
    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=True)
    assert world.worktrees() == []


def stop_to_edit_the_last_commit(worktree: Path, *options: str) -> None:
    editor = "sequence.editor=sed -i 1s/^pick/edit/"
    git(worktree, "-c", editor, "rebase", "--interactive", *options, "HEAD~1")


def test_a_clean_worktree_mid_rebase_with_an_autostash_holds_unfinished_work(real: World) -> None:
    worktree = made(real)
    commit_files(worktree, "committed", {"dirty.txt": "clean"})
    (worktree / "dirty.txt").write_text("uncommitted")
    stop_to_edit_the_last_commit(worktree, "--autostash")

    assert_holds_commits(real, worktree, "the autostash of a rebase or merge")


@pytest.mark.parametrize("operation", ["rebase", "bisect"])
def test_where_an_operation_began_on_no_branch_is_unfinished_work(
    real: World, operation: str
) -> None:
    worktree = made(real)
    for _ in range(3):
        real.repositories.commit(worktree)
    git(worktree, "switch", "--quiet", "--detach")
    commit_files(worktree, "detached", {"detached.txt": "detached"})
    if operation == "rebase":
        stop_to_edit_the_last_commit(worktree, "--force-rebase")
        git(worktree, "reset", "--quiet", "--hard", "cdeck/1")
    else:
        git(worktree, "bisect", "start")
        git(worktree, "switch", "--quiet", "--detach", "cdeck/1")

    assert_holds_commits(real, worktree, "the start of a rebase or bisect in progress")


def unbranched_commit(checkout: Path) -> str:
    return git(checkout, "commit-tree", "-m", "on no branch", "-p", "HEAD", "HEAD^{tree}")


@pytest.mark.parametrize("ref", ["refs/worktree/kept", "refs/rewritten/a/label", "refs/bisect/bad"])
@pytest.mark.parametrize("annotated", [False, True], ids=["commit", "tag"])
def test_a_commit_only_a_ref_of_the_worktree_holds_is_unfinished_work(
    real: World, ref: str, annotated: bool
) -> None:
    worktree = made(real)
    held = unbranched_commit(worktree)
    if annotated:
        git(worktree, "tag", "--annotate", "-m", "a tag", "annotated", held)
        held = git(worktree, "rev-parse", "annotated")
        git(worktree, "tag", "--delete", "annotated")
    git(worktree, "update-ref", ref, held)

    assert_holds_commits(real, worktree, "a ref of the Worktree's own")


def test_commits_that_are_on_branches_or_only_in_orig_head_are_not_unfinished_work(
    real: World,
) -> None:
    worktree = made(real)
    commit_files(worktree, "committed", {"dirty.txt": "clean"})
    (worktree / "dirty.txt").write_text("uncommitted")
    stop_to_edit_the_last_commit(worktree, "--autostash")
    own = Path(git(worktree, "rev-parse", "--absolute-git-dir"))
    stash = (own / "rebase-merge" / "autostash").read_text().strip()
    real.repositories.make_branch(real.repository, "saved")
    git(real.repository, "branch", "--force", "saved", stash)
    for ref in ("refs/worktree/kept", "refs/rewritten/label", "refs/bisect/bad"):
        git(worktree, "update-ref", ref, "cdeck/1")
    git(worktree, "update-ref", "refs/worktree/tree", "HEAD^{tree}")
    git(worktree, "update-ref", "ORIG_HEAD", unbranched_commit(worktree))
    # Those of another checkout are not the Worktree's to lose.
    elsewhere = unbranched_commit(real.repository)
    git(real.repository, "update-ref", "refs/worktree/kept", elsewhere)
    git(real.repository, "update-ref", "refs/bisect/bad", elsewhere)

    assert real.adapter.unfinished_work(str(worktree)) is None
    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)
    assert real.worktrees() == []


@pytest.mark.parametrize(
    "file", ["rebase-merge/autostash", "rebase-merge/orig-head", "refs/worktree/kept"]
)
def test_a_worktree_whose_held_commits_cannot_be_read_holds_unfinished_work(
    real: World, file: str
) -> None:
    worktree = made(real)
    own = Path(git(worktree, "rev-parse", "--absolute-git-dir"))
    (own / file).parent.mkdir(parents=True)
    (own / file).write_text("garbage\n")

    why = real.adapter.unfinished_work(str(worktree))

    assert why is not None and "can't be checked" in why


def test_a_clean_worktree_is_removed_and_its_branch_kept(world: World) -> None:
    worktree = made(world)
    branches = world.branches()

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)

    assert not worktree.exists()
    assert world.worktrees() == []
    assert world.branches() == branches
    assert list(branches) == ["cdeck/1"]


def test_untracked_files_are_unfinished_work_that_only_a_discard_removes(world: World) -> None:
    worktree = made(world)
    (worktree / "new.txt").write_text("new")
    assert "untracked" in (world.adapter.unfinished_work(str(worktree)) or "")

    with pytest.raises(GitError, match="untracked"):
        world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)
    assert (worktree / "new.txt").is_file()
    assert world.worktrees() == [worktree]

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=True)
    assert not worktree.exists()
    assert world.worktrees() == []
    assert list(world.branches()) == ["cdeck/1"]


def test_a_discard_removes_uncommitted_changes_and_ignored_files(real: World) -> None:
    worktree = made(real)
    ignored_files(worktree)
    (worktree / ".gitignore").write_text("changed")

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)

    assert not worktree.exists()
    assert real.worktrees() == []


def test_ignored_files_need_no_discard_and_go_with_the_worktree(real: World) -> None:
    worktree = made(real)
    ignored_files(worktree)

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    assert not worktree.exists()


def test_a_detached_head_is_removed_and_no_branch_with_it(real: World) -> None:
    worktree = made(real)
    git(worktree, "switch", "--quiet", "--detach")
    real.repositories.commit(worktree)

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)

    assert not worktree.exists()
    assert list(real.branches()) == ["cdeck/1"]


@pytest.mark.parametrize("discard", [False, True], ids=["kept", "discarded"])
@pytest.mark.parametrize("deleted", [False, True], ids=["there", "deleted by hand"])
def test_a_locked_worktree_is_never_removed(world: World, discard: bool, deleted: bool) -> None:
    worktree = made(world)
    world.repositories.lock(world.repository, worktree)
    if deleted:
        shutil.rmtree(worktree)

    with pytest.raises(GitError, match="locked"):
        world.adapter.remove_worktree(str(world.repository), str(worktree), discard=discard)

    assert world.worktrees() == [worktree]
    assert worktree.is_dir() is not deleted


def test_of_a_worktree_deleted_by_hand_only_the_registration_is_removed(world: World) -> None:
    worktree = made(world)
    other = Path(world.adapter.add_worktree(str(world.repository), "cdeck/2").path)
    shutil.rmtree(worktree)

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)

    assert world.worktrees() == [other]
    assert sorted(world.branches()) == ["cdeck/1", "cdeck/2"]


def test_a_worktree_deleted_by_hand_and_no_longer_registered_is_already_removed(
    world: World,
) -> None:
    worktree = made(world)
    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)


def repository_gone(world: World) -> Path:
    """A Worktree whose repository was deleted."""
    worktree = made(world)
    if isinstance(world.repositories, FakeGit):
        world.repositories.remove_repository(world.repository)
    shutil.rmtree(world.repository)
    return worktree


def test_a_worktree_the_repository_no_longer_knows_is_deleted_only_on_a_discard(
    world: World,
) -> None:
    worktree = repository_gone(world)

    with pytest.raises(GitError):
        world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)
    assert worktree.is_dir()

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=True)
    assert not worktree.exists()


def test_a_worktree_the_repository_no_longer_knows_and_deleted_by_hand_is_removed(
    world: World,
) -> None:
    worktree = repository_gone(world)
    shutil.rmtree(worktree)

    world.adapter.remove_worktree(str(world.repository), str(worktree), discard=False)


def test_a_worktree_of_a_moved_repository_is_deleted_on_a_discard(real: World) -> None:
    worktree = made(real)
    real.repository.rename(real.root / "moved")

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)

    assert not worktree.exists()


def made_in_a_folder_gone_from_the_main_checkout(world: World) -> tuple[Path, Path]:
    """A Worktree made for a folder of the repository, and that folder, which the main checkout
    no longer has: it has switched to a branch without it.
    """
    world.repositories.make_branch(world.repository, "without")
    world.repositories.commit_folder(world.repository, "folder")
    folder = world.repository / "folder"
    worktree = Path(world.adapter.add_worktree(str(folder), "cdeck/1").path)
    world.repositories.check_out(world.repository, "without")
    shutil.rmtree(folder, ignore_errors=True)  # git does that itself; the fake does not
    assert not folder.exists()
    return folder, worktree


def test_a_locked_worktree_is_not_removed_when_the_projects_folder_is_gone(world: World) -> None:
    folder, worktree = made_in_a_folder_gone_from_the_main_checkout(world)
    (worktree / "new.txt").write_text("new")
    world.repositories.lock(world.repository, worktree)

    with pytest.raises(GitError, match="locked"):
        world.adapter.remove_worktree(str(folder), str(worktree), discard=True)

    assert (worktree / "new.txt").is_file()
    assert world.worktrees() == [worktree]


def test_a_worktree_is_removed_when_the_projects_folder_is_gone(world: World) -> None:
    folder, worktree = made_in_a_folder_gone_from_the_main_checkout(world)

    world.adapter.remove_worktree(str(folder), str(worktree), discard=False)

    assert not worktree.exists()
    assert world.worktrees() == []
    assert "cdeck/1" in world.branches()


def without_git_file(world: World) -> Path:
    """A Worktree that lacks its `.git` file, so that it leads to no repository, with a file."""
    worktree = made(world)
    (worktree / ".git").unlink()
    (worktree / "new.txt").write_text("new")
    return worktree


def assert_not_deleted(
    world: World, directory: Path, worktree: Path, why: str, discard: bool = True
) -> None:
    registered, branches = world.worktrees(), world.branches()

    with pytest.raises(GitError, match=why):
        world.adapter.remove_worktree(str(directory), str(worktree), discard=discard)

    assert (worktree / "new.txt").read_text() == "new"
    assert (world.worktrees(), world.branches()) == (registered, branches)


@pytest.mark.parametrize("folder", ["", "folder"], ids=["top", "a folder"])
def test_a_worktree_without_its_git_file_is_deleted_on_a_discard_and_its_branch_kept(
    world: World, folder: str
) -> None:
    other = Path(world.adapter.add_worktree(str(world.repository), "cdeck/2").path)
    shutil.rmtree(other)  # deleted by hand, and none of the removal's business
    worktree = without_git_file(world)
    branches = world.branches()
    (world.repository / folder).mkdir(exist_ok=True)

    world.adapter.remove_worktree(str(world.repository / folder), str(worktree), discard=True)

    assert not worktree.exists()
    assert world.worktrees() == [other]
    assert world.branches() == branches


def test_a_worktree_without_its_git_file_is_not_deleted_without_a_discard(world: World) -> None:
    worktree = without_git_file(world)

    assert_not_deleted(
        world, world.repository, worktree, "(?i)not a .*(repository|Worktree)", False
    )


def test_a_locked_worktree_without_its_git_file_is_not_deleted(world: World) -> None:
    worktree = without_git_file(world)
    world.repositories.lock(world.repository, worktree)

    assert_not_deleted(world, world.repository, worktree, "locked")


@pytest.mark.parametrize("repository", ["same", "other"])
def test_an_unregistered_worktree_without_its_git_file_has_to_be_deleted_by_hand(
    world: World, repository: str
) -> None:
    worktree = without_git_file(world)
    directory = world.repository
    if repository == "other":
        directory = world.root / "other"
        world.repositories.make_repository(directory)
    elif isinstance(world.repositories, FakeGit):
        del world.repositories.worktrees[worktree]
    else:
        git(world.repository, "worktree", "prune")

    assert_not_deleted(world, directory, worktree, "registered.*deleted by hand")


@pytest.mark.parametrize("name", ["plain", "missing"])
def test_a_worktree_without_its_git_file_whose_repository_cannot_be_asked_is_not_deleted(
    world: World, name: str
) -> None:
    (world.root / "plain").mkdir()
    worktree = without_git_file(world)

    assert_not_deleted(world, world.root / name, worktree, "can't be asked.*deleted by hand")


def test_a_worktree_without_its_git_file_in_a_broken_repository_is_not_deleted(
    real: World,
) -> None:
    worktree = without_git_file(real)
    (real.repository / ".git" / "config").write_text("[broken")

    with pytest.raises(GitError, match="deleted by hand.*config"):
        real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)

    assert (worktree / "new.txt").is_file()


def test_a_worktree_without_its_git_file_that_fails_to_delete_stays_registered(
    real: World,
) -> None:
    worktree = without_git_file(real)
    (worktree / "folder").mkdir()
    (worktree / "folder" / "file").write_text("x")
    (worktree / "folder").chmod(0o500)  # its file can't be deleted

    try:
        with pytest.raises(GitError, match="Could not delete"):
            real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)
        assert real.worktrees() == [worktree]
    finally:
        (worktree / "folder").chmod(0o700)

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)
    assert not worktree.exists()
    assert real.worktrees() == []


def test_a_worktree_whose_repository_can_not_be_asked_is_not_deleted(real: World) -> None:
    folder, worktree = made_in_a_folder_gone_from_the_main_checkout(real)
    (real.repository / ".git" / "config").write_text("[broken")

    with pytest.raises(GitError, match="config"):
        real.adapter.remove_worktree(str(folder), str(worktree), discard=True)

    assert worktree.is_dir()


def test_a_removal_git_refuses_fails_with_its_reason(real: World) -> None:
    worktree = made(real)
    (worktree / "folder").mkdir()
    (worktree / "folder" / "file").write_text("x")
    git(worktree, "add", "--", "folder")
    git(worktree, "commit", "--quiet", "-m", "folder")
    (worktree / "folder").chmod(0o500)  # its file can't be deleted

    try:
        with pytest.raises(GitError, match="(?i)permission denied|failed to delete"):
            real.adapter.remove_worktree(str(real.repository), str(worktree), discard=True)
    finally:
        (worktree / "folder").chmod(0o700)


# Commits that only the registration of a deleted Worktree holds


REMOVALS = ["restore", "remove", "unregister"]


def remove_registration(world: World, removal: str, worktree: Path) -> None:
    """Have the adapter remove the registration of the deleted Worktree, by one of the methods
    that do.
    """
    directory = str(world.repository)
    if removal == "restore":
        assert world.adapter.restore_worktree(directory, "cdeck/1", str(worktree)) is not None
    elif removal == "remove":
        world.adapter.remove_worktree(directory, str(worktree), discard=False)
    else:
        world.adapter.unregister_deleted_worktree(directory, str(worktree))


def detached_commit(world: World) -> tuple[Path, str]:
    """A Worktree with a detached HEAD on a commit no branch contains, and that commit."""
    worktree = made(world)
    git(worktree, "switch", "--quiet", "--detach")
    world.repositories.commit(worktree)
    return worktree, world.repositories.head_of(worktree)


def commit_files(checkout: Path, message: str, files: dict[str, str]) -> None:
    write(checkout, files)
    git(checkout, "add", "--", *files)
    git(checkout, "commit", "--quiet", "-m", message)


def stopped_rebase(
    world: World, backend: str, worktree: Path | None = None
) -> tuple[Path, str, str]:
    """A Worktree of `cdeck/1` stopped on a conflict in a rebase, after one commit was applied,
    with uncommitted changes stashed by it. Returns it, the commit at its HEAD, which no branch
    contains, and that of the autostash.
    """
    worktree = worktree or made(world)
    commit_files(worktree, "applies", {"applies.txt": "applies", "dirty.txt": "clean"})
    commit_files(worktree, "conflicts", {"conflict.txt": "the branch's"})
    commit_files(world.repository, "theirs", {"conflict.txt": "main's"})
    (worktree / "dirty.txt").write_text("uncommitted")
    with pytest.raises(subprocess.CalledProcessError):
        git(worktree, "rebase", f"--{backend}", "--autostash", "main")
    state = Path(git(worktree, "rev-parse", "--absolute-git-dir")) / f"rebase-{backend}"
    stash = (state / "autostash").read_text().strip()
    head = world.repositories.head_of(worktree)
    assert git(world.repository, "for-each-ref", "--contains", head, "refs/heads") == ""
    return worktree, head, stash


def rescue_name(worktree: Path, kind: str = "rescued") -> str:
    return f"cdeck/{worktree.name}-{kind}"


@pytest.mark.parametrize("removal", REMOVALS)
def test_a_detached_commit_of_a_deleted_worktree_is_kept_on_a_new_branch(
    real: World, removal: str, caplog: pytest.LogCaptureFixture
) -> None:
    worktree, head = detached_commit(real)
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    assert real.branches() == before | {rescue_name(worktree): head}
    assert worktree not in real.worktrees()
    [warning] = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert head in warning.getMessage() and rescue_name(worktree) in warning.getMessage()


@pytest.mark.parametrize("removal", REMOVALS)
@pytest.mark.parametrize("backend", ["merge", "apply"])
def test_a_worktree_deleted_mid_rebase_keeps_its_head_and_its_autostash(
    real: World, removal: str, backend: str, caplog: pytest.LogCaptureFixture
) -> None:
    worktree, head, stash = stopped_rebase(real, backend)
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    kept = {rescue_name(worktree): head, rescue_name(worktree, "autostash"): stash}
    assert real.branches() == before | kept
    assert worktree not in real.worktrees()
    assert git(real.repository, "show", f"{stash}:dirty.txt") == "uncommitted"
    for name, commit in kept.items():
        assert (
            f"{commit} of the deleted Worktree {worktree} on the new branch {name}" in caplog.text
        )


@pytest.mark.parametrize("ref_format", ["files", "reftable"])
def test_the_autostash_of_a_merge_in_a_deleted_worktree_is_kept(
    real: World, ref_format: str
) -> None:
    if ref_format == "reftable":
        shutil.rmtree(real.repository)
        real.repository.mkdir()
        try:
            git(real.repository, "init", "--quiet", "--ref-format=reftable", "-b", "main")
        except subprocess.CalledProcessError:
            pytest.skip("this git has no reftable")
        real.repositories.commit(real.repository)
    worktree = made(real)
    commit_files(worktree, "ours", {"conflict.txt": "ours", "dirty.txt": "clean"})
    commit_files(real.repository, "theirs", {"conflict.txt": "theirs"})
    (worktree / "dirty.txt").write_text("uncommitted")
    with pytest.raises(subprocess.CalledProcessError):
        git(worktree, "merge", "--autostash", "main")
    stash = git(worktree, "rev-parse", "MERGE_AUTOSTASH")
    shutil.rmtree(worktree)
    before = real.branches()

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    assert real.branches() == before | {rescue_name(worktree, "autostash"): stash}
    assert real.worktrees() == []


@pytest.mark.parametrize("operation", ["merge", "apply", "bisect"])
def test_a_branch_of_a_worktree_deleted_mid_rebase_or_bisect_is_restored_without_its_path(
    real: World, operation: str
) -> None:
    if operation == "bisect":
        worktree = made(real)
        for _ in range(4):
            real.repositories.commit(worktree)
        git(worktree, "bisect", "start", "HEAD", "HEAD~4")
        kept = {}
    else:
        worktree, head, stash = stopped_rebase(real, operation)
        kept = {rescue_name(worktree): head, rescue_name(worktree, "autostash"): stash}
    shutil.rmtree(worktree)
    before = real.branches()
    listed = git(real.repository, "worktree", "list", "--porcelain")
    assert "detached" in listed
    with pytest.raises(subprocess.CalledProcessError) as refused:  # git still takes it as used
        git(real.repository, "switch", "cdeck/1")
    assert "already" in refused.value.stderr

    restored = real.adapter.restore_worktree(str(real.repository), "cdeck/1", None)

    assert restored is not None
    path = Path(restored.path)
    assert real.repositories.branch_of(path) == "cdeck/1"
    assert real.worktrees() == [path]
    assert real.branches() == before | kept


@pytest.mark.parametrize("operation", ["merge", "apply", "bisect"])
@pytest.mark.parametrize("kept", ["locked", "outside"])
def test_restoring_leaves_a_locked_or_foreign_registration_mid_rebase_or_bisect(
    real: World, kept: str, operation: str
) -> None:
    maker = real
    if kept == "outside":
        maker = replace(real, adapter=GitCli(real.root / "worktrees-elsewhere"))
    if operation == "bisect":
        worktree = made(maker)
        for _ in range(4):
            real.repositories.commit(worktree)
        git(worktree, "bisect", "start", "HEAD", "HEAD~4")
    else:
        worktree = stopped_rebase(maker, operation)[0]
    if kept == "locked":
        real.repositories.lock(real.repository, worktree)
    shutil.rmtree(worktree)
    branches = real.branches()

    with pytest.raises(GitError, match="already"):
        real.adapter.restore_worktree(str(real.repository), "cdeck/1", None)

    assert real.worktrees() == [worktree]
    assert real.branches() == branches


def test_restoring_leaves_a_deleted_worktree_rebasing_another_branch(real: World) -> None:
    other, _, _ = stopped_rebase(real, "merge")
    shutil.rmtree(other)
    real.repositories.make_branch(real.repository, "cdeck/2")
    branches = real.branches()

    made_again = real.adapter.restore_worktree(str(real.repository), "cdeck/2", None)

    assert made_again is not None
    assert sorted(real.worktrees()) == sorted([other, Path(made_again.path)])
    assert real.branches() == branches


@pytest.mark.parametrize("removal", REMOVALS)
@pytest.mark.parametrize("detached", [False, True], ids=["on its branch", "detached"])
def test_a_deleted_worktree_whose_head_is_on_a_branch_gets_no_new_one(
    real: World, removal: str, detached: bool
) -> None:
    worktree = made(real)
    real.repositories.commit(worktree)
    if detached:
        git(worktree, "switch", "--quiet", "--detach")
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    assert real.branches() == before
    assert worktree not in real.worktrees()


@pytest.mark.parametrize("removal", REMOVALS)
def test_a_rescue_branch_never_goes_without_its_prefix(real: World, removal: str) -> None:
    worktree, _ = detached_commit(real)
    git(real.repository, "update-ref", "-d", "refs/heads/cdeck/1")
    real.repositories.make_branch(real.repository, "cdeck")  # no name under it can be had
    shutil.rmtree(worktree)
    before = real.branches()

    with contextlib.suppress(GitError):
        remove_registration(real, removal, worktree)

    assert not [name for name in real.branches().keys() - before.keys() if "rescued" in name]


@pytest.mark.parametrize("removal", REMOVALS)
def test_a_taken_rescue_name_gets_a_number_and_what_had_it_is_left(
    real: World, removal: str
) -> None:
    worktree, head = detached_commit(real)
    name = rescue_name(worktree)
    real.repositories.make_branch(real.repository, name)
    real.repositories.make_branch(real.repository, f"{name}-2")
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    assert real.branches() == before | {f"{name}-3": head}


def refuse_branches_ending(repository: Path, ending: str, script: str = "exit 1") -> None:
    """Have git run the script, which by default has it refuse, before it makes such a branch."""
    hook = repository / ".git" / "hooks" / "reference-transaction"
    hook.write_text(
        f'#!/bin/sh\n[ "$1" = prepared ] || exit 0\ngrep -q -- "{ending}$" || exit 0\n'
        f"echo no new branch >&2\n{script}\n"
    )
    hook.chmod(0o755)


@pytest.mark.parametrize("path", ["old path", "no old path"])
def test_restoring_is_refused_if_a_commit_cannot_be_kept(real: World, path: str) -> None:
    worktree, _, _ = stopped_rebase(real, "merge")
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-rescued")
    branches = real.branches()
    old_path = str(worktree) if path == "old path" else None

    with pytest.raises(GitError, match="Could not keep the commits.*no new branch"):
        real.adapter.restore_worktree(str(real.repository), "cdeck/1", old_path)

    assert real.worktrees() == [worktree]
    assert real.branches() == branches
    assert list(real.worktrees_directory.iterdir()) == []


@pytest.mark.parametrize("discard", [False, True], ids=["kept", "discarded"])
def test_a_removal_fails_if_a_commit_cannot_be_kept(real: World, discard: bool) -> None:
    worktree, _ = detached_commit(real)
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-rescued")
    branches = real.branches()

    with pytest.raises(GitError, match="Could not keep the commits.*no new branch"):
        real.adapter.remove_worktree(str(real.repository), str(worktree), discard=discard)

    assert real.worktrees() == [worktree]
    assert real.branches() == branches


def test_unregistering_leaves_and_logs_a_registration_whose_commit_cannot_be_kept(
    real: World, caplog: pytest.LogCaptureFixture
) -> None:
    worktree, _ = detached_commit(real)
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-rescued")
    branches = real.branches()

    real.adapter.unregister_deleted_worktree(str(real.repository), str(worktree))

    assert real.worktrees() == [worktree]
    assert real.branches() == branches
    assert "Could not remove git's registration" in caplog.text
    assert "no new branch" in caplog.text


def test_a_registration_stays_until_every_commit_it_holds_is_kept(real: World) -> None:
    worktree, head, stash = stopped_rebase(real, "merge")
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-autostash")
    before = real.branches()

    with pytest.raises(GitError, match="no new branch"):
        real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    assert real.worktrees() == [worktree]
    assert real.branches() == before | {rescue_name(worktree): head}

    (real.repository / ".git" / "hooks" / "reference-transaction").unlink()
    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    kept = {rescue_name(worktree): head, rescue_name(worktree, "autostash"): stash}
    assert real.branches() == before | kept
    assert real.worktrees() == []


def test_unregistering_gives_up_quickly_on_a_branch_that_takes_too_long(real: World) -> None:
    worktree, _ = detached_commit(real)
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-rescued", "sleep 30")
    branches = real.branches()
    started = time.monotonic()

    real.adapter.unregister_deleted_worktree(str(real.repository), str(worktree))

    assert time.monotonic() - started < 8  # well short of the limit the other methods have
    assert real.worktrees() == [worktree]
    assert real.branches() == branches


MISSING = "1" * 40  # a commit no repository has

# What to put in a file of git's own directory for a Worktree, None for a directory in its place.
DAMAGE = {
    "HEAD": ("HEAD", "garbage"),
    "missing HEAD commit": ("HEAD", MISSING),
    "autostash": ("rebase-merge/autostash", "garbage"),
    "missing autostash": ("rebase-merge/autostash", MISSING),
    "unreadable autostash": ("rebase-merge/autostash", None),
    "orig-head": ("rebase-merge/orig-head", "garbage"),
    "missing orig-head": ("rebase-merge/orig-head", MISSING),
    "unreadable orig-head": ("rebase-merge/orig-head", None),
    "empty BISECT_START": ("BISECT_START", ""),
    "missing BISECT_START": ("BISECT_START", MISSING),
}


def suggested_command(message: str) -> list[str]:
    """The command the message says removes a registration by hand."""
    found = re.search(r"then run `(git [^`]*)`", message)
    assert found is not None, message
    assert "prune" not in message
    return shlex.split(found[1])


@pytest.mark.parametrize("removal", REMOVALS)
@pytest.mark.parametrize("damage", DAMAGE)
def test_a_registration_whose_commits_cannot_be_determined_is_left_and_says_how_to_remove_it(
    real: World, removal: str, damage: str, caplog: pytest.LogCaptureFixture
) -> None:
    other = Path(real.adapter.add_worktree(str(real.repository), "cdeck/2").path)
    shutil.rmtree(other)
    worktree, _, _ = stopped_rebase(real, "merge")
    own = Path(git(worktree, "rev-parse", "--absolute-git-dir"))
    shutil.rmtree(worktree)
    name, text = DAMAGE[damage]
    damaged = own / name
    if text is None:
        damaged.unlink()
        damaged.mkdir()
    else:
        damaged.write_text(f"{text}\n")
    registered, branches = real.worktrees(), real.branches()

    if removal == "unregister":
        remove_registration(real, removal, worktree)
        [record] = [r for r in caplog.records if "Could not remove git's" in r.getMessage()]
        assert record.exc_info is not None
        message = str(record.exc_info[1])
    else:
        with pytest.raises(GitError) as refused:
            remove_registration(real, removal, worktree)
        message = str(refused.value)

    assert "Could not keep the commits" in message
    assert str(damaged) in message
    if text == MISSING:
        assert MISSING in message
    assert str(own) in message
    assert real.worktrees() == registered
    assert real.branches().items() >= branches.items()

    subprocess.run(suggested_command(message), check=True, capture_output=True)

    assert real.worktrees() == [other]


@pytest.mark.parametrize("removal", ["restore", "remove"])
def test_the_command_to_remove_a_registration_by_hand_works_with_awkward_paths(
    real: World, removal: str
) -> None:
    repository = real.root / "it's a repository"
    real.repository.rename(repository)
    folder = repository / "a folder"
    folder.mkdir()
    world = replace(
        real,
        adapter=GitCli(real.root / "the Worktrees"),
        repository=repository,
        worktrees_directory=real.root / "the Worktrees",
    )
    worktree, head = detached_commit(world)
    shutil.rmtree(worktree)
    refuse_branches_ending(repository, "-rescued")

    with pytest.raises(GitError, match="no new branch") as refused:
        remove_registration(replace(world, repository=folder), removal, worktree)

    assert head in str(refused.value)
    subprocess.run(suggested_command(str(refused.value)), check=True, capture_output=True)
    assert world.worktrees() == []


def test_a_registration_with_relative_paths_has_its_commits_kept(real: World) -> None:
    worktree, head, stash = stopped_rebase(real, "merge")
    own = Path(git(worktree, "rev-parse", "--absolute-git-dir"))
    (own / "gitdir").write_text(os.path.relpath(worktree / ".git", own) + "\n")
    shutil.rmtree(worktree)
    before = real.branches()

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    kept = {rescue_name(worktree): head, rescue_name(worktree, "autostash"): stash}
    assert real.branches() == before | kept
    assert real.worktrees() == []


@pytest.mark.parametrize("removal", ["remove", "unregister"])
def test_a_locked_registration_gets_no_rescue_branch(real: World, removal: str) -> None:
    worktree, _ = detached_commit(real)
    real.repositories.lock(real.repository, worktree)
    shutil.rmtree(worktree)
    branches = real.branches()

    if removal == "remove":
        with pytest.raises(GitError, match="locked"):
            remove_registration(real, removal, worktree)
    else:
        remove_registration(real, removal, worktree)

    assert real.worktrees() == [worktree]
    assert real.branches() == branches


def detached_rebase(world: World, backend: str) -> tuple[Path, str, str]:
    """A Worktree stopped on a conflict in a rebase begun with a detached HEAD, between two
    commits. Returns it, the commit at its HEAD and the one the rebase began at, neither of which
    a branch contains.
    """
    worktree = made(world)
    git(worktree, "switch", "--quiet", "--detach")
    commit_files(worktree, "applies", {"applies.txt": "applies"})
    commit_files(worktree, "conflicts", {"conflict.txt": "the Worktree's"})
    commit_files(worktree, "later", {"later.txt": "later"})
    start = world.repositories.head_of(worktree)
    commit_files(world.repository, "theirs", {"conflict.txt": "main's"})
    with pytest.raises(subprocess.CalledProcessError):
        git(worktree, "rebase", f"--{backend}", "main")
    return worktree, world.repositories.head_of(worktree), start


@pytest.mark.parametrize("removal", REMOVALS)
@pytest.mark.parametrize("backend", ["merge", "apply"])
def test_a_deleted_detached_rebase_keeps_its_head_and_where_it_began(
    real: World, removal: str, backend: str
) -> None:
    worktree, head, start = detached_rebase(real, backend)
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    name = rescue_name(worktree)
    assert real.branches() == before | {name: head, f"{name}-2": start}
    assert worktree not in real.worktrees()


@pytest.mark.parametrize("removal", REMOVALS)
def test_a_deleted_detached_bisect_keeps_where_it_began(real: World, removal: str) -> None:
    worktree = made(real)
    git(worktree, "switch", "--quiet", "--detach")
    for _ in range(4):
        real.repositories.commit(worktree)
    start = real.repositories.head_of(worktree)
    git(worktree, "bisect", "start", "HEAD", "HEAD~4")
    head = real.repositories.head_of(worktree)
    assert head != start
    shutil.rmtree(worktree)
    before = real.branches()

    remove_registration(real, removal, worktree)

    name = rescue_name(worktree)
    assert real.branches() == before | {name: head, f"{name}-2": start}
    assert worktree not in real.worktrees()


@pytest.mark.parametrize("operation", ["merge", "apply", "bisect"])
def test_a_removal_fails_if_where_an_operation_began_cannot_be_kept(
    real: World, operation: str
) -> None:
    if operation == "bisect":
        worktree = made(real)
        git(worktree, "switch", "--quiet", "--detach")
        for _ in range(4):
            real.repositories.commit(worktree)
        start = real.repositories.head_of(worktree)
        git(worktree, "bisect", "start", "HEAD", "HEAD~4")
    else:
        worktree, _, start = detached_rebase(real, operation)
    shutil.rmtree(worktree)
    refuse_branches_ending(real.repository, "-rescued-2")

    with pytest.raises(GitError, match=f"{start}.*no new branch"):
        real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    assert real.worktrees() == [worktree]


def test_a_deleted_worktree_stopped_in_git_am_keeps_its_head(real: World) -> None:
    worktree, _ = detached_commit(real)
    commit_files(real.repository, "theirs", {"conflict.txt": "main's"})
    patch = real.root / "theirs.patch"
    patch.write_text(git(real.repository, "format-patch", "-1", "--stdout", "main") + "\n")
    commit_files(worktree, "ours", {"conflict.txt": "the Worktree's"})
    head = real.repositories.head_of(worktree)
    with pytest.raises(subprocess.CalledProcessError):
        git(worktree, "am", str(patch))
    own = Path(git(worktree, "rev-parse", "--absolute-git-dir"))
    assert (own / "rebase-apply" / "applying").exists()
    (own / "rebase-apply" / "orig-head").write_text("not of a rebase\n")
    shutil.rmtree(worktree)
    before = real.branches()

    real.adapter.remove_worktree(str(real.repository), str(worktree), discard=False)

    assert real.branches() == before | {rescue_name(worktree): head}
    assert real.worktrees() == []


# Merging commits onto the branch a Worktree has checked out


def commit_own(world: World, worktree: Path, label: str) -> None:
    """Commit in the Worktree something no other commit is: git gives commits made alike in one
    second the same id.
    """
    if isinstance(world.repositories, GitRepositories):
        (worktree / f"{label}.txt").write_text(label)
        git(worktree, "add", f"{label}.txt")
        git(worktree, "commit", "--quiet", "-m", label)
    else:
        world.repositories.commit(worktree)


def branch_worktree(world: World, name: str, base: str | None = None) -> tuple[Path, str]:
    """A Worktree on a new branch that has one commit of its own, and that commit."""
    made_ = world.adapter.add_worktree(str(world.repository), name, base)
    commit_own(world, Path(made_.path), name)
    return Path(made_.path), world.repositories.head_of(Path(made_.path))


def head_of_branch(world: World, branch: str) -> str:
    return world.repositories.branches_of(world.repository)[branch]


def test_a_commit_is_contained_by_a_tip_that_is_it_or_follows_it_and_not_by_one_before_it(
    world: World,
) -> None:
    _, first = branch_worktree(world, "first")
    _, second = branch_worktree(world, "second", first)
    _, apart = branch_worktree(world, "apart")
    here = str(world.repository)

    assert world.adapter.commit_contains(here, second, first)
    assert world.adapter.commit_contains(here, first, first)
    assert not world.adapter.commit_contains(here, first, second)
    assert not world.adapter.commit_contains(here, second, apart)


def test_the_repository_has_the_commits_it_holds_and_not_others(world: World) -> None:
    _, first = branch_worktree(world, "first")
    here = str(world.repository)

    assert world.adapter.has_commit(here, first)
    assert not world.adapter.has_commit(here, "1" * 40)


def test_the_default_branch_holds_the_commits_on_it_and_not_those_off_it(real: World) -> None:
    _, merged = branch_worktree(real, "merged")
    _, unmerged = branch_worktree(real, "unmerged")
    here = str(real.repository)
    git(real.repository, "update-ref", "refs/remotes/origin/main", merged)
    git(real.repository, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    assert real.adapter.default_branch_holds(here, merged)
    assert not real.adapter.default_branch_holds(here, unmerged)
    assert not real.adapter.default_branch_holds(here, "0" * 40)


def test_a_branch_merged_by_a_merge_commit_is_in_what_a_new_worktree_starts_at_a_squash_is_not(
    real: World,
) -> None:
    """The check of an Unmerged blocker (ADR-0040): the branch's tip in the history of the default
    base. A squash merge leaves no trace of the tip, so only a Pull request tells there.
    """
    _, merged = branch_worktree(real, "merged")
    _, squashed = branch_worktree(real, "squashed")
    _, open_ = branch_worktree(real, "open")
    here = real.repository
    git(here, "merge", "--quiet", "--no-ff", "-m", "merge", "merged")
    git(here, "merge", "--quiet", "--squash", "squashed")
    git(here, "commit", "--quiet", "-m", "squash")

    base = real.adapter.default_base(str(here))

    assert real.adapter.commit_contains(str(here), base, merged)
    assert not real.adapter.commit_contains(str(here), base, squashed)
    assert not real.adapter.commit_contains(str(here), base, open_)


def test_no_known_default_branch_holds_nothing(real: World) -> None:
    _, commit = branch_worktree(real, "work")

    assert not real.adapter.default_branch_holds(str(real.repository), commit)


def test_a_chain_of_commits_is_merged_by_fast_forwarding_to_the_last(world: World) -> None:
    _, first = branch_worktree(world, "first")
    _, second = branch_worktree(world, "second", first)
    target = Path(world.adapter.add_worktree(str(world.repository), "target").path)
    began = world.repositories.head_of(target)

    merged = world.adapter.merge_commits(str(target), [first, second])

    assert merged == [first, second]
    assert world.repositories.head_of(target) == second != began
    assert head_of_branch(world, "target") == second


def test_the_leaves_of_a_forest_are_merged_in_list_order_onto_what_the_branch_holds(
    world: World,
) -> None:
    _, one = branch_worktree(world, "one")
    _, two = branch_worktree(world, "two")
    target = Path(world.adapter.add_worktree(str(world.repository), "target").path)
    commit_own(world, target, "own")
    own = world.repositories.head_of(target)

    merged = world.adapter.merge_commits(str(target), [one, two])

    assert merged == [one, two]
    for kept in (own, one, two):
        assert world.adapter.branch_contains(str(world.repository), "target", kept)
    assert head_of_branch(world, "one") == one
    assert head_of_branch(world, "two") == two


def test_no_commits_change_nothing(world: World) -> None:
    target = Path(world.adapter.add_worktree(str(world.repository), "target").path)
    began = world.repositories.head_of(target)

    assert world.adapter.merge_commits(str(target), []) == []
    assert world.repositories.head_of(target) == began


def test_commits_the_branch_already_holds_change_nothing(world: World) -> None:
    _, one = branch_worktree(world, "one")
    target = Path(world.adapter.add_worktree(str(world.repository), "target", one).path)
    began = world.repositories.head_of(target)

    assert world.adapter.merge_commits(str(target), [one]) == []
    assert world.repositories.head_of(target) == began


def test_merging_changes_no_branch_but_the_one_checked_out(world: World) -> None:
    _, one = branch_worktree(world, "one")
    _, two = branch_worktree(world, "two")
    target = Path(world.adapter.add_worktree(str(world.repository), "target").path)
    before = world.repositories.branches_of(world.repository)

    world.adapter.merge_commits(str(target), [one, two])

    after = world.repositories.branches_of(world.repository)
    assert {k: v for k, v in after.items() if k != "target"} == {
        k: v for k, v in before.items() if k != "target"
    }
    assert after["target"] != before["target"]


def edit(worktree: Path, text: str) -> str:
    """Commit a change of `shared.txt` in the Worktree, and the commit."""
    (worktree / "shared.txt").write_text(text)
    git(worktree, "add", "shared.txt")
    git(worktree, "commit", "--quiet", "-m", text)
    return git(worktree, "rev-parse", "HEAD")


def test_a_conflict_changes_nothing_and_names_the_commit_and_the_files(real: World) -> None:
    one = Path(real.adapter.add_worktree(str(real.repository), "one").path)
    two = Path(real.adapter.add_worktree(str(real.repository), "two").path)
    clean = Path(real.adapter.add_worktree(str(real.repository), "clean").path)
    first, second = edit(one, "one\n"), edit(two, "two\n")
    commit_own(real, clean, "clean")
    clean_commit = real.repositories.head_of(clean)
    target = Path(real.adapter.add_worktree(str(real.repository), "target").path)
    began = real.repositories.head_of(target)
    before = real.repositories.branches_of(real.repository)

    with pytest.raises(MergeConflict) as raised:
        real.adapter.merge_commits(str(target), [clean_commit, first, second])

    assert raised.value.commit == second
    assert raised.value.paths == ["shared.txt"]
    assert real.repositories.head_of(target) == began
    assert real.repositories.branches_of(real.repository) == before
    assert git(target, "status", "--porcelain") == ""


def test_a_branch_that_cannot_be_put_back_is_a_different_failure_from_a_conflict(
    real: World,
) -> None:
    one = Path(real.adapter.add_worktree(str(real.repository), "one").path)
    two = Path(real.adapter.add_worktree(str(real.repository), "two").path)
    clean = Path(real.adapter.add_worktree(str(real.repository), "clean").path)
    first, second = edit(one, "one\n"), edit(two, "two\n")
    commit_own(real, clean, "clean")
    clean_commit = real.repositories.head_of(clean)
    target = Path(real.adapter.add_worktree(str(real.repository), "target").path)
    began = real.repositories.head_of(target)
    # A hook edits a file the first merge brought in, so that putting the branch back would
    # lose that edit and git refuses to.
    hook = real.repository / ".git" / "hooks" / "post-merge"
    hook.write_text("#!/bin/sh\necho edited >> clean.txt\n")
    hook.chmod(0o755)

    with pytest.raises(BranchNotRestored) as raised:
        real.adapter.merge_commits(str(target), [clean_commit, first, second])

    assert not isinstance(raised.value, MergeConflict)
    assert raised.value.start == began
    assert began in str(raised.value)
    assert "could not be put back" in str(raised.value)


def test_a_fake_conflict_changes_nothing(tmp_path: Path) -> None:
    fake = FakeGit(tmp_path / "worktrees")
    fake.make_repository(tmp_path / "repository")
    world = World(fake, fake.worktrees_directory, tmp_path / "repository", tmp_path, fake)
    _, clean = branch_worktree(world, "clean")
    _, clash = branch_worktree(world, "clash")
    target = Path(fake.add_worktree(str(world.repository), "target").path)
    began = fake.head_of(target)
    fake.conflicts[clash] = ["shared.txt"]

    with pytest.raises(MergeConflict) as raised:
        fake.merge_commits(str(target), [clean, clash])

    assert (raised.value.commit, raised.value.paths) == (clash, ["shared.txt"])
    assert fake.head_of(target) == began
