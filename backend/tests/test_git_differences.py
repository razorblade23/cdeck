"""Reading how files differ between two commits, as the Gate after a Resolution shows them."""

from pathlib import Path

import pytest
from fake_git import FakeGit
from git_repository import git
from test_git import World
from test_git_open_conflicts import (
    commit_all,
    conflicting_branches,
    left_open,
    no_user_config,  # noqa: F401  (an autouse fixture)
    real,  # noqa: F401  (a fixture)
    worktree_on,
    world,  # noqa: F401  (a fixture)
)

from cdeck.git import FileDifference, GitError


def one(world: World, worktree: Path, old: str, new: str, path: str) -> FileDifference:  # noqa: F811
    [found] = world.adapter.differences(str(worktree), old, new, [path])
    assert found.path == path
    return found


def lines(difference: FileDifference) -> list[str]:
    """The lines added and removed."""
    return [line for line in difference.text.split("\n") if line.startswith(("+", "-"))]


# What any adapter does.


def test_each_file_is_told_in_the_order_asked(world: World) -> None:  # noqa: F811
    target, theirs = conflicting_branches(world)
    if isinstance(world.repositories, FakeGit):
        world.repositories.hold_files(theirs, {"shared.txt": b"theirs\n"})
    conflict = left_open(world, target, theirs)
    (target / "shared.txt").write_text("both\n")
    (target / "new.txt").write_text("new\n")
    made = world.adapter.finish_conflict(str(target), conflict, "Combine other")

    new, shared, gone = world.adapter.differences(
        str(target), theirs, made, ["new.txt", "shared.txt", "never.txt"]
    )

    assert (new.path, new.change, new.binary, lines(new)) == ("new.txt", "added", False, ["+new"])
    assert (shared.change, lines(shared)) == ("changed", ["-theirs", "+both"])
    assert (gone.change, gone.text) == ("absent", "")
    assert one(world, target, made, made, "shared.txt").change == "same"
    assert one(world, target, made, theirs, "new.txt").change == "deleted"


def test_differences_that_cannot_be_read_raise(world: World, tmp_path: Path) -> None:  # noqa: F811
    target, theirs = conflicting_branches(world)

    with pytest.raises(GitError):
        world.adapter.differences(str(tmp_path / "nowhere"), theirs, theirs, ["shared.txt"])


# What depends on the content of commits.


@pytest.mark.heavy
def test_work_dropped_whole_from_one_side_shows_against_that_side(real: World) -> None:  # noqa: F811
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    base = [f"line {n}" for n in range(30)]
    commit_all(target, **{"shared.txt": "\n".join(base) + "\n"})
    git(other, "reset", "--quiet", "--hard", "target")
    ours = commit_all(target, **{"shared.txt": "\n".join(["ours", *base]) + "\n"})
    # The child also adds a line far from the conflict, which git merged by itself.
    theirs = commit_all(other, **{"shared.txt": "\n".join(["theirs", *base, "kept?"]) + "\n"})
    conflict = left_open(real, target, theirs)
    assert "kept?" in (target / "shared.txt").read_text()
    # The whole file as it was on the target: the child's work is dropped.
    (target / "shared.txt").write_text("\n".join(["ours", *base]) + "\n")
    made = real.adapter.finish_conflict(str(target), conflict, "Combine other")

    assert git(target, "show", "--format=", made) == ""  # git's combined view says nothing of it
    assert one(real, target, ours, made, "shared.txt").change == "same"
    dropped = one(real, target, theirs, made, "shared.txt")
    assert lines(dropped) == ["-theirs", "+ours", "-kept?"]


@pytest.mark.heavy
def test_deleted_binary_linked_and_mode_changed_files_are_told_apart(real: World) -> None:  # noqa: F811
    target = worktree_on(real, "target")
    old = commit_all(
        target,
        **{
            "gone.txt": "one\n",
            "picture.png": b"\x00\x01",
            "link": "text\n",
            "tool.sh": "run\n",
            "old name.txt": "a\nb\nc\n",
        },
    )
    (target / "link").unlink()
    (target / "link").symlink_to("tool.sh")
    (target / "tool.sh").chmod(0o755)
    git(target, "mv", "old name.txt", "new é.txt")
    new = commit_all(target, **{"gone.txt": None, "picture.png": b"\x00\x02", "other.png": b"\x00"})
    git(target, "add", "--all")
    git(target, "commit", "--quiet", "--amend", "--no-edit")
    new = git(target, "rev-parse", "HEAD")

    def found(path: str) -> FileDifference:
        return one(real, target, old, new, path)

    assert (found("gone.txt").change, lines(found("gone.txt"))) == ("deleted", ["-one"])
    assert found("picture.png") == FileDifference("picture.png", "changed", True, "")
    assert found("other.png") == FileDifference("other.png", "added", True, "")
    assert (found("link").change, lines(found("link"))) == ("changed", ["-text", "+tool.sh"])
    assert found("tool.sh").text == "old mode 100644\nnew mode 100755"
    assert found("old name.txt").change == "deleted"
    assert (found("new é.txt").change, lines(found("new é.txt"))) == ("added", ["+a", "+b", "+c"])


@pytest.mark.heavy
def test_content_that_looks_like_a_heading_is_kept_and_odd_bytes_are_replaced(
    real: World,  # noqa: F811
) -> None:
    target = worktree_on(real, "target")
    old = commit_all(target, **{"a[1]*.txt": "-- gone\nBinary files x\n", "a1.txt": "not asked\n"})
    new = commit_all(
        target, **{"a[1]*.txt": b"++ here\nindex \xe9\ndeleted file mode 1\n", "a1.txt": "no\n"}
    )

    found = one(real, target, old, new, "a[1]*.txt")

    assert (found.change, found.binary) == ("changed", False)
    assert lines(found) == [
        "--- gone",
        "-Binary files x",
        "+++ here",
        "+index �",
        "+deleted file mode 1",
    ]
    found.text.encode()  # which the API has to do


@pytest.mark.heavy
def test_no_setting_of_yours_changes_what_is_written(real: World, tmp_path: Path) -> None:  # noqa: F811
    target = worktree_on(real, "target")
    old = commit_all(target, **{"a.txt": "one\n", ".gitattributes": "*.txt diff=odd\n"})
    new = commit_all(target, **{"a.txt": "two\n"})
    plain = one(real, target, old, new, "a.txt")
    for key, value in {
        "diff.external": "false",
        "diff.odd.textconv": "false",
        "diff.noprefix": "true",
        "color.ui": "always",
        "color.diff": "always",
    }.items():
        git(target, "config", key, value)

    assert one(real, target, old, new, "a.txt") == plain
    assert plain.text == "@@ -1 +1 @@\n-one\n+two"
