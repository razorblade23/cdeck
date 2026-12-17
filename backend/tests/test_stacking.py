"""Where a Child Run's branch starts when it builds on several Child Runs, on real git
repositories (ADR-0037): the first blocker's commit, the others merged in, and the base after.
"""

import subprocess
from pathlib import Path

import pytest
from git_repository import git
from test_git import World, edit, real_world

from cdeck.workflows import stacking
from cdeck.workflows.stacking import BlockerTip, StackingFailed

pytestmark = pytest.mark.heavy


@pytest.fixture
def world(tmp_path: Path) -> World:
    return real_world(tmp_path)


def blocker(world: World, name: str, base: str | None = None) -> tuple[BlockerTip, Path]:
    """A branch that has one commit of its own, as the work of a Completed Child Run."""
    made = world.adapter.add_worktree(str(world.repository), name, base)
    path = Path(made.path)
    tip = _own_file(path, name)
    return BlockerTip(name, tip, f"T-{name}"), path


def _own_file(path: Path, name: str) -> str:
    (path / f"{name}.txt").write_text(name)
    git(path, "add", f"{name}.txt")
    git(path, "commit", "--quiet", "-m", name)
    return git(path, "rev-parse", "HEAD")


def child_on(world: World, first: BlockerTip) -> tuple[Path, str]:
    """A Worktree for the Child Run, at the first blocker's commit, and where that is."""
    start = stacking.start_commit(world.adapter, str(world.repository), first)
    made = world.adapter.add_worktree(str(world.repository), "child", start)
    return Path(made.path), start


def settle(world: World, path: Path, base: str | None, *blockers: BlockerTip) -> str | None:
    return stacking.settle(
        world.adapter, str(world.repository), str(path), "child", base, list(blockers)
    )


def test_a_diamond_is_merged_and_the_base_is_the_commit_after_the_merge(world: World) -> None:
    top, _ = blocker(world, "top")
    left, _ = blocker(world, "left", top.commit)
    right, _ = blocker(world, "right", top.commit)
    path, start = child_on(world, left)

    base = settle(world, path, start, left, right)

    assert base == world.repositories.head_of(path) != start
    for held in (top, left, right):
        assert held.commit and world.adapter.commit_contains(str(path), base or "", held.commit)
    assert git(path, "status", "--porcelain") == ""
    # Once it is settled, a later step finds nothing to do and the base stays.
    assert settle(world, path, base, left, right) is None


def test_a_blocker_the_first_one_holds_is_not_merged(world: World) -> None:
    top, _ = blocker(world, "top")
    left, _ = blocker(world, "left", top.commit)
    path, start = child_on(world, left)

    assert settle(world, path, start, left, top) is None
    assert world.repositories.head_of(path) == start


def test_a_blocker_the_default_branch_holds_is_merged_in_though_its_branch_is_gone(
    world: World,
) -> None:
    first, _ = blocker(world, "first")
    second, _ = blocker(world, "second")
    git(world.repository, "update-ref", "refs/remotes/origin/main", second.commit or "")
    git(world.repository, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    path, start = child_on(world, first)

    gone = BlockerTip("deleted", second.commit, second.name)
    base = settle(world, path, start, first, gone)

    assert base is not None and base != start
    assert world.repositories.head_of(path) == base
    assert world.adapter.commit_contains(str(world.repository), base, second.commit or "")


def clashing(world: World) -> tuple[BlockerTip, BlockerTip]:
    one = world.adapter.add_worktree(str(world.repository), "one")
    two = world.adapter.add_worktree(str(world.repository), "two")
    return (
        BlockerTip("one", edit(Path(one.path), "one\n"), "T-1"),
        BlockerTip("two", edit(Path(two.path), "two\n"), "T-2"),
    )


def test_a_conflict_names_both_branches_and_the_files_and_leaves_the_worktree_clean(
    world: World,
) -> None:
    one, two = clashing(world)
    path, start = child_on(world, one)

    with pytest.raises(StackingFailed) as raised:
        settle(world, path, start, one, two)

    assert raised.value.reason == "blockers_conflict"
    for named in ("two", "child", "shared.txt"):
        assert named in raised.value.message
    assert world.repositories.head_of(path) == start
    assert git(path, "status", "--porcelain") == ""


def test_after_a_merge_by_hand_the_base_is_where_the_worktree_stands_and_nothing_more_is_merged(
    world: World,
) -> None:
    one, two = clashing(world)
    path, start = child_on(world, one)
    with pytest.raises(StackingFailed):
        settle(world, path, start, one, two)
    # The user resolves it in a Session on the Task.
    with pytest.raises(subprocess.CalledProcessError):
        git(path, "merge", "--no-edit", two.commit or "")
    (path / "shared.txt").write_text("both\n")
    git(path, "add", "shared.txt")
    git(path, "commit", "--quiet", "--no-edit")
    by_hand = world.repositories.head_of(path)

    base = settle(world, path, start, one, two)

    assert base == by_hand
    assert world.repositories.head_of(path) == by_hand
    assert settle(world, path, base, one, two) is None


def test_unfinished_work_fails_it_before_anything_is_merged(world: World) -> None:
    top, _ = blocker(world, "top")
    left, _ = blocker(world, "left", top.commit)
    right, _ = blocker(world, "right", top.commit)
    path, start = child_on(world, left)
    (path / "notes.txt").write_text("not yet committed")

    with pytest.raises(StackingFailed) as raised:
        settle(world, path, start, left, right)

    assert raised.value.reason == "worktree_dirty"
    assert world.repositories.head_of(path) == start


def test_a_blocker_whose_branch_lost_its_commit_is_unavailable(world: World) -> None:
    first, _ = blocker(world, "first")
    second, _ = blocker(world, "second")
    gone = BlockerTip("second", first.commit, "T-second")  # `second` never held this commit
    path, start = child_on(world, first)

    with pytest.raises(StackingFailed) as raised:
        settle(world, path, start, first, gone)

    assert raised.value.reason == "base_unavailable"
    assert second.commit != gone.commit


def test_a_worktree_that_was_there_before_gets_the_first_blocker_too(world: World) -> None:
    first, _ = blocker(world, "first")
    made = world.adapter.add_worktree(str(world.repository), "child", None)
    path = Path(made.path)
    own = _own_file(path, "own")

    base = settle(world, path, None, first)

    head = world.repositories.head_of(path)
    assert base == head != own
    assert first.commit and world.adapter.commit_contains(str(path), head, first.commit)
    assert world.adapter.commit_contains(str(path), head, own)
    assert settle(world, path, base, first) is None


def test_a_worktree_that_already_holds_every_blocker_gets_its_tip_as_the_base(
    world: World,
) -> None:
    first, _ = blocker(world, "first")
    path, start = child_on(world, first)
    own = _own_file(path, "own")

    assert settle(world, path, None, first) == own != start


def test_a_dirty_worktree_that_was_there_before_is_refused(world: World) -> None:
    first, _ = blocker(world, "first")
    made = world.adapter.add_worktree(str(world.repository), "child", None)
    path = Path(made.path)
    (path / "notes.txt").write_text("not yet committed")

    with pytest.raises(StackingFailed) as raised:
        settle(world, path, None, first)

    assert raised.value.reason == "worktree_dirty"
