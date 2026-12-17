"""The trial merge of a Task's branch with other branches, against real repositories."""

import os
import shutil
import stat
from pathlib import Path

import pytest
from git_repository import GitRepositories, git

from cdeck.git import BranchConflicts, GitCli, GitError, GitTooOld

pytestmark = pytest.mark.heavy


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


class World:
    """A repository with an `origin` and a file `shared.txt` in it, and branches from `main`."""

    def __init__(self, tmp_path: Path) -> None:
        self.adapter = GitCli(tmp_path / "worktrees")
        self.repository = tmp_path / "repository"
        GitRepositories().make_repository(self.repository)
        (self.repository / "shared.txt").write_text("1\n2\n3\n4\n5\n6\n7\n8\n9\n")
        git(self.repository, "add", "--", "shared.txt")
        git(self.repository, "commit", "--quiet", "-m", "base")
        origin = tmp_path / "origin.git"
        origin.mkdir()
        git(origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
        git(self.repository, "remote", "add", "origin", str(origin))
        git(self.repository, "push", "--quiet", "origin", "main:trunk")
        git(self.repository, "fetch", "--quiet", "origin")
        git(self.repository, "remote", "set-head", "origin", "trunk")
        self.worktrees: dict[str, Path] = {}

    def branch(self, name: str, **files: str) -> Path:
        """A branch with its own Worktree and a commit changing the files, by name."""
        made = self.adapter.add_worktree(str(self.repository), name)
        worktree = Path(made.path)
        self.worktrees[name] = worktree
        for file, text in files.items():
            self.change(name, file, text)
        return worktree

    def change(self, name: str, file: str, text: str) -> None:
        worktree = self.worktrees[name]
        (worktree / file).parent.mkdir(parents=True, exist_ok=True)
        (worktree / file).write_text(text)
        git(worktree, "add", "--", file)
        git(worktree, "commit", "--quiet", "-m", f"change {file}")

    def check(self, branch: str, *others: str) -> BranchConflicts:
        return self.adapter.conflicting_files(str(self.repository), branch, others)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


TOP = "1\nmine\n3\n4\n5\n6\n7\n8\n9\n"
BOTTOM = "1\n2\n3\n4\n5\n6\n7\n8\nmine\n"


def test_branches_changing_the_same_lines_conflict_in_that_file(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP, "only-one.txt": "x"})
    world.branch("two", **{"shared.txt": TOP.replace("mine", "yours"), "only-two.txt": "y"})

    assert world.check("one", "two") == BranchConflicts({"two": ["shared.txt"]}, [])


def test_the_same_file_changed_in_different_places_merges_cleanly(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP})
    world.branch("two", **{"shared.txt": BOTTOM})

    assert world.check("one", "two") == BranchConflicts({}, [])


def test_a_file_only_one_branch_changes_is_not_a_conflict(world: World) -> None:
    world.branch("one", **{"a.txt": "x"})
    world.branch("two", **{"b.txt": "y"})

    assert world.check("one", "two") == BranchConflicts({}, [])


def test_each_clashing_branch_is_named_with_its_files(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP, "a.txt": "1"})
    world.branch("two", **{"shared.txt": "other\n", "a.txt": "2"})
    world.branch("three", **{"b.txt": "3"})
    world.branch("four", **{"a.txt": "4"})

    found = world.check("one", "two", "three", "four")

    assert found == BranchConflicts({"two": ["a.txt", "shared.txt"], "four": ["a.txt"]}, [])


def test_paths_with_unusual_characters_survive(world: World) -> None:
    name = 'odd dir/na\nme "q" é.txt'
    world.branch("one", **{name: "one\n"})
    world.branch("two", **{name: "two\n"})

    assert world.check("one", "two").files == {"two": [name]}


def test_a_branch_that_holds_the_other_or_is_held_by_it_is_skipped(world: World) -> None:
    world.branch("base", **{"shared.txt": TOP})
    worktree = world.branch("stacked")
    git(worktree, "merge", "--quiet", "--ff-only", "base")
    world.change("stacked", "shared.txt", TOP + "more\n")
    world.branch("clash", **{"shared.txt": "other\n"})
    git(world.worktrees["clash"], "merge", "--quiet", "--no-edit", "-X", "ours", "base")

    assert world.check("stacked", "base") == BranchConflicts({}, [])
    assert world.check("base", "stacked") == BranchConflicts({}, [])
    assert world.check("clash", "base") == BranchConflicts({}, [])


def test_a_branch_that_is_gone_is_skipped(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP})

    assert world.check("one", "never-there") == BranchConflicts({}, [])


def test_the_branch_itself_being_gone_is_an_error(world: World) -> None:
    with pytest.raises(GitError, match="gone"):
        world.check("never-there", "main")


def test_a_branch_that_cannot_be_compared_is_named_and_the_rest_are_checked(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP})
    world.branch("two", **{"shared.txt": "other\n"})
    git(world.repository, "checkout", "--quiet", "--orphan", "unrelated")
    git(world.repository, "commit", "--quiet", "--allow-empty", "-m", "unrelated")
    git(world.repository, "checkout", "--quiet", "main")

    assert world.check("one", "unrelated", "two") == BranchConflicts(
        {"two": ["shared.txt"]}, ["unrelated"]
    )


LINES = "".join(f"line {n}\n" for n in range(1, 41))


def _with_old_file(world: World) -> None:
    """`old.py`, of 40 lines, on the default branch."""
    (world.repository / "old.py").write_text(LINES)
    git(world.repository, "add", "--", "old.py")
    git(world.repository, "commit", "--quiet", "-m", "old.py")
    git(world.repository, "push", "--quiet", "origin", "main:trunk")
    git(world.repository, "fetch", "--quiet", "origin")


def _edited(line: str) -> str:
    return LINES.replace("line 20\n", line + "\n")


def _rename(world: World, branch: str, old: str, new: str, text: str | None = None) -> None:
    worktree = world.worktrees[branch]
    git(worktree, "mv", old, new)
    if text is not None:
        (worktree / new).write_text(text)
        git(worktree, "add", "--", new)
    git(worktree, "commit", "--quiet", "-m", f"rename {old}")


def test_a_renamed_and_edited_file_conflicts_with_an_edit_of_its_old_name(world: World) -> None:
    _with_old_file(world)
    world.branch("renamer")
    _rename(world, "renamer", "old.py", "new.py", _edited("renamer"))
    world.branch("editor", **{"old.py": _edited("editor")})

    assert world.check("renamer", "editor") == BranchConflicts({"editor": ["new.py"]}, [])
    assert world.check("editor", "renamer") == BranchConflicts({"renamer": ["new.py"]}, [])


def test_two_branches_renaming_a_file_to_different_names_conflict(world: World) -> None:
    _with_old_file(world)
    world.branch("one")
    _rename(world, "one", "old.py", "one.py")
    world.branch("two")
    _rename(world, "two", "old.py", "two.py")

    found = world.check("one", "two")

    assert list(found.files) == ["two"]
    assert found.files["two"]


def test_a_file_deleted_in_one_branch_and_edited_in_the_other_conflicts(world: World) -> None:
    _with_old_file(world)
    world.branch("deleter")
    git(world.worktrees["deleter"], "rm", "--quiet", "old.py")
    git(world.worktrees["deleter"], "commit", "--quiet", "-m", "delete")
    world.branch("editor", **{"old.py": _edited("editor")})

    assert world.check("deleter", "editor") == BranchConflicts({"editor": ["old.py"]}, [])
    assert world.check("editor", "deleter") == BranchConflicts({"deleter": ["old.py"]}, [])


def test_a_file_only_one_branch_changed_is_not_named_though_the_other_is_behind(
    world: World,
) -> None:
    _with_old_file(world)
    world.branch("stale")  # made before the default branch moved on
    world.branch("editor", **{"old.py": _edited("editor")})
    world.branch("other", **{"other.py": "x\n"})

    assert world.check("editor", "stale", "other") == BranchConflicts({}, [])


def _snapshot(world: World) -> dict[str, object]:
    places = [world.repository, *world.worktrees.values()]
    state: dict[str, object] = {"refs": git(world.repository, "for-each-ref")}
    for place in places:
        state[f"status {place}"] = git(place, "status", "--porcelain")
        state[f"head {place}"] = git(place, "rev-parse", "HEAD")
        index = Path(git(place, "rev-parse", "--absolute-git-dir")) / "index"
        state[f"index {place}"] = index.read_bytes()
        state[f"files {place}"] = sorted(
            str(p.relative_to(place)) for p in place.rglob("*") if ".git" not in p.parts
        )
    return state


def test_a_trial_merge_touches_no_branch_index_or_checkout(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP})
    world.branch("two", **{"shared.txt": "other\n"})
    (world.worktrees["one"] / "uncommitted.txt").write_text("not committed")
    before = _snapshot(world)

    assert world.check("one", "two").files == {"two": ["shared.txt"]}

    assert _snapshot(world) == before


def _wrap_git(tmp_path: Path, script: str) -> Path:
    """A `git` ahead on the PATH that runs `script` first, where `$real` is the real one."""
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    wrapper = bin_directory / "git"
    wrapper.write_text(f'#!/bin/sh\nreal="{shutil.which("git")}"\n{script}\nexec "$real" "$@"\n')
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    return bin_directory


def test_a_git_older_than_2_38_is_told_from_its_version(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.branch("one", **{"shared.txt": TOP})
    world.branch("two", **{"shared.txt": "other\n"})
    log = tmp_path / "calls.log"
    script = (
        f'echo "$@" >> "{log}"\nif [ "$1" = version ]; then echo "git version 2.37.9"; exit 0; fi'
    )
    monkeypatch.setenv("PATH", f"{_wrap_git(tmp_path, script)}{os.pathsep}{os.environ['PATH']}")

    with pytest.raises(GitTooOld):
        world.check("one", "two")

    assert "merge-tree" not in log.read_text()


def test_the_default_branch_is_asked_of_the_remote_once_for_any_number_of_branches(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.branch("one", **{"shared.txt": TOP})
    for name in ("two", "three", "four"):
        world.branch(name, **{"shared.txt": name + "\n"})
    log = tmp_path / "calls.log"
    script = f'case "$1" in ls-remote) echo ls-remote >> "{log}";; esac'
    monkeypatch.setenv("PATH", f"{_wrap_git(tmp_path, script)}{os.pathsep}{os.environ['PATH']}")

    found = world.check("one", "two", "three", "four")

    assert sorted(found.files) == ["four", "three", "two"]
    assert log.read_text().splitlines() == ["ls-remote"]


def test_a_branch_is_checked_for_conflicts_with_the_default_branch(world: World) -> None:
    world.branch("one", **{"shared.txt": TOP, "a.txt": "1"})
    other = world.branch("two", **{"shared.txt": "other\n"})
    git(other, "push", "--quiet", "origin", "HEAD:trunk")

    assert world.adapter.default_branch_conflicts(str(world.worktrees["one"]), "one") == [
        "shared.txt"
    ]


def test_a_branch_changing_other_lines_than_the_default_branch_does_not_conflict(
    world: World,
) -> None:
    world.branch("one", **{"shared.txt": TOP})
    other = world.branch("two", **{"shared.txt": BOTTOM})
    git(other, "push", "--quiet", "origin", "HEAD:trunk")

    assert world.adapter.default_branch_conflicts(str(world.worktrees["one"]), "one") == []


def test_a_default_branch_that_moved_on_the_remote_is_fetched_before_the_check(
    world: World, tmp_path: Path
) -> None:
    world.branch("one", **{"shared.txt": TOP})
    # Another clone pushes to the remote; this repository has not fetched it.
    elsewhere = tmp_path / "elsewhere"
    git(tmp_path, "clone", "--quiet", str(tmp_path / "origin.git"), str(elsewhere))
    (elsewhere / "shared.txt").write_text("other\n")
    git(elsewhere, "add", "--", "shared.txt")
    git(elsewhere, "commit", "--quiet", "-m", "elsewhere")
    git(elsewhere, "push", "--quiet", "origin", "HEAD:trunk")

    assert world.adapter.default_branch_conflicts(str(world.worktrees["one"]), "one") == [
        "shared.txt"
    ]


def test_the_head_of_a_branch_is_its_commit(world: World) -> None:
    worktree = world.branch("one", **{"a.txt": "1"})

    assert world.adapter.branch_head(str(worktree), "one") == git(worktree, "rev-parse", "HEAD")


def test_the_head_of_a_branch_that_is_gone_is_an_error(world: World) -> None:
    worktree = world.branch("one")

    with pytest.raises(GitError):
        world.adapter.branch_head(str(worktree), "nothing")
