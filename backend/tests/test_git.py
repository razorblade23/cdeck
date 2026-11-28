"""The git adapter, against temporary repositories.

Those that say what any adapter does run against the fake the other tests use too, so that it
behaves as the real one does.
"""

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest
from fake_git import FakeGit
from git_repository import GitRepositories, git

from cdeck.git import Git, GitCli, GitError


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the user's git config from the adapter, as the tests can't have it say anything."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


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


@pytest.fixture(params=["real", "fake"])
def world(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    if request.param == "real":
        return real_world(tmp_path)
    fake = FakeGit(tmp_path / "data" / "worktrees")
    fake.make_repository(tmp_path / "repository")
    return World(fake, fake.worktrees_directory, tmp_path / "repository", tmp_path, fake)


@pytest.fixture
def real(tmp_path: Path) -> World:
    return real_world(tmp_path)


def test_a_checkout_and_a_folder_in_it_are_in_a_repository(world: World) -> None:
    (world.repository / "folder").mkdir()

    world.adapter.check_repository(str(world.repository))
    world.adapter.check_repository(str(world.repository / "folder"))


def test_the_checkouts_and_folders_of_a_repository_are_in_the_same_one(world: World) -> None:
    (world.repository / "folder").mkdir()
    made = world.adapter.add_worktree(str(world.repository), "cdeck/1")

    for other in (world.repository / "folder", Path(made.path)):
        assert world.adapter.same_repository(str(world.repository), str(other)) is True
        assert world.adapter.same_repository(str(other), str(world.repository)) is True


@pytest.mark.parametrize("name", ["elsewhere", "plain", "missing"])
def test_nothing_else_is_in_the_same_repository(world: World, name: str) -> None:
    other = world.root / name
    if name == "elsewhere":
        world.repositories.make_repository(other)
    elif name == "plain":
        other.mkdir()

    assert world.adapter.same_repository(str(world.repository), str(other)) is False
    assert world.adapter.same_repository(str(other), str(world.repository)) is False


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


# What only the real adapter has to deal with.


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


@pytest.mark.parametrize("in_the_way", ["cdeck", "cdeck/1/deeper"])
def test_a_branch_in_the_way_of_the_name_is_left(real: World, in_the_way: str) -> None:
    real.repositories.make_branch(real.repository, in_the_way)
    before = real.repositories.branches_of(real.repository)

    if in_the_way == "cdeck":  # no name under it can be had
        with pytest.raises(GitError):
            real.adapter.add_worktree(str(real.repository), "cdeck/1")
        assert real.repositories.worktrees_of(real.repository) == []
        assert real.repositories.branches_of(real.repository) == before
    else:
        assert real.adapter.add_worktree(str(real.repository), "cdeck/1").branch == "cdeck/1-2"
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
