"""Leaving a Conflict open in a Worktree, finishing it and putting the branch back.

What any adapter does runs against the fake the other tests use too. What depends on the content of
commits runs against real repositories only.
"""

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest
from fake_git import FakeGit
from git_repository import git
from test_git import World, edit, real_world

from cdeck.git import BranchNotRestored, GitError, OpenConflict


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


def fake_world(tmp_path: Path) -> World:
    fake = FakeGit(tmp_path / "data" / "worktrees")
    fake.make_repository(tmp_path / "repository")
    return World(fake, fake.worktrees_directory, tmp_path / "repository", tmp_path, fake)


HEAVY_FIXTURES = {"real"}  # see heavy_tests.py


@pytest.fixture(
    params=[pytest.param(real_world, marks=pytest.mark.heavy), fake_world], ids=["real", "fake"]
)
def world(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    return request.param(tmp_path)


@pytest.fixture
def real(tmp_path: Path) -> World:
    return real_world(tmp_path)


@pytest.fixture
def fake(tmp_path: Path) -> World:
    return fake_world(tmp_path)


def worktree_on(world: World, branch: str) -> Path:
    return Path(world.adapter.add_worktree(str(world.repository), branch).path)


def commit_all(checkout: Path, **files: str | bytes | None) -> str:
    """Commit the files, by path, None for one to delete, and the commit."""
    for name, content in files.items():
        path = checkout / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    git(checkout, "add", "--all", "--force", "--", *files)
    git(checkout, "commit", "--quiet", "-m", "a change")
    return git(checkout, "rev-parse", "HEAD")


def conflicting_branches(world: World) -> tuple[Path, str]:
    """A Worktree on the branch `target`, and a commit that conflicts with it in `shared.txt`."""
    target, other = worktree_on(world, "target"), worktree_on(world, "other")
    if isinstance(world.repositories, FakeGit):
        world.repositories.commit(target)
        world.repositories.commit(other)
        theirs = world.repositories.head_of(other)
        world.repositories.conflicts[theirs] = ["shared.txt"]
        return target, theirs
    edit(target, "ours\n")
    return target, edit(other, "theirs\n")


def left_open(world: World, worktree: Path, commit: str) -> OpenConflict:
    conflict = world.adapter.leave_conflict_open(str(worktree), commit)
    assert conflict is not None
    return conflict


def files_at(checkout: Path, commit: str = "HEAD") -> dict[str, str]:
    """The files of the commit, by path."""
    names = git(checkout, "ls-tree", "-r", "--name-only", commit).splitlines()
    return {name: git(checkout, "show", f"{commit}:{name}") for name in names}


def changed_since(worktree: Path, conflict: OpenConflict) -> set[str]:
    """The files that differ from how git alone left them."""
    git(worktree, "add", "--all")
    return set(git(worktree, "diff", "--cached", "--name-only", conflict.tree).splitlines())


def is_merging(worktree: Path) -> bool:
    return Path(git(worktree, "rev-parse", "--absolute-git-dir"), "MERGE_HEAD").exists()


# What any adapter does.


def test_a_conflict_is_left_open_and_named(world: World) -> None:
    target, theirs = conflicting_branches(world)
    before = world.repositories.branches_of(world.repository)

    conflict = left_open(world, target, theirs)

    assert conflict.commit == theirs
    assert conflict.into == before["target"]
    assert conflict.paths == ["shared.txt"]
    assert world.repositories.branches_of(world.repository) == before
    assert conflict.holds_markers("shared.txt", (target / "shared.txt").read_bytes())
    assert not conflict.holds_markers("shared.txt", b"ours and theirs\n")
    assert world.adapter.unfinished_work(str(target)) is not None


def test_the_record_of_a_conflict_survives_being_stored(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)

    assert OpenConflict(**json.loads(json.dumps(asdict(conflict)))) == conflict


def commit_on_top(world: World, worktree: Path) -> str:
    if isinstance(world.repositories, FakeGit):
        world.repositories.commit(worktree)
        return world.repositories.head_of(worktree)
    return commit_all(worktree, **{"mine.txt": "mine"})


def test_the_merge_that_was_made_is_told_from_a_commit_of_the_users(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)
    directory = str(target)
    assert world.adapter.merge_made(directory, conflict.into, conflict.into, theirs) is None

    made = world.adapter.finish_conflict(directory, conflict, "Merged")

    assert world.adapter.merge_made(directory, made, conflict.into, theirs) == made
    # Commits of the user's on top of it leave it what it was.
    mine = commit_on_top(world, target)
    assert world.adapter.merge_made(directory, mine, conflict.into, theirs) == made
    # A commit of the user's below it, or one that holds neither, is no merge of cdeck's.
    assert world.adapter.merge_made(directory, mine, made, theirs) is None
    assert world.adapter.merge_made(directory, conflict.into, conflict.into, theirs) is None
    assert world.adapter.merge_made(directory, theirs, conflict.into, made) is None


def test_a_merge_is_ended_only_if_it_is_that_of_the_commit(world: World) -> None:
    target, theirs = conflicting_branches(world)
    other = world.repositories.head_of(target)
    world.adapter.abort_merge(str(target), theirs)  # none is open: nothing happens
    left_open(world, target, theirs)

    world.adapter.abort_merge(str(target), other)  # another commit's: left open
    assert world.adapter.unfinished_work(str(target)) is not None

    world.adapter.abort_merge(str(target), theirs)

    assert world.adapter.unfinished_work(str(target)) is None
    assert world.repositories.head_of(target) == other


def test_a_commit_that_merges_cleanly_is_merged(world: World) -> None:
    target, other = worktree_on(world, "target"), worktree_on(world, "other")
    if isinstance(world.repositories, FakeGit):
        world.repositories.commit(target)
        world.repositories.commit(other)
    else:
        commit_all(target, **{"ours.txt": "ours"})
        commit_all(other, **{"theirs.txt": "theirs"})
    ours, theirs = world.repositories.head_of(target), world.repositories.head_of(other)

    assert world.adapter.leave_conflict_open(str(target), theirs) is None

    tip = world.repositories.head_of(target)
    assert tip not in (ours, theirs)
    assert world.adapter.commit_contains(str(world.repository), tip, ours)
    assert world.adapter.commit_contains(str(world.repository), tip, theirs)
    assert world.adapter.unfinished_work(str(target)) is None
    assert world.adapter.leave_conflict_open(str(target), theirs) is None  # holds it already
    assert world.repositories.head_of(target) == tip


def test_a_commit_the_branch_is_behind_is_fast_forwarded_to(world: World) -> None:
    target, other = worktree_on(world, "target"), worktree_on(world, "other")
    world.repositories.commit(other)
    ahead = world.repositories.head_of(other)

    assert world.adapter.leave_conflict_open(str(target), ahead) is None
    assert world.repositories.head_of(target) == ahead


def test_another_merge_is_not_begun_while_one_is_open(world: World) -> None:
    target, theirs = conflicting_branches(world)
    left_open(world, target, theirs)
    (target / "shared.txt").write_text("half resolved\n")

    with pytest.raises(GitError, match="open"):
        world.adapter.leave_conflict_open(str(target), theirs)

    assert (target / "shared.txt").read_text() == "half resolved\n"


def test_a_finished_conflict_joins_the_two_commits_and_leaves_nothing_open(world: World) -> None:
    target, theirs = conflicting_branches(world)
    before = world.repositories.branches_of(world.repository)
    conflict = left_open(world, target, theirs)
    (target / "shared.txt").write_text("both\n")
    (target / "new.txt").write_text("new\n")

    made = world.adapter.finish_conflict(str(target), conflict, "Combine other")

    after = world.repositories.branches_of(world.repository)
    assert after == before | {"target": made}
    assert made not in (before["target"], theirs)
    assert world.adapter.commit_contains(str(world.repository), made, before["target"])
    assert world.adapter.commit_contains(str(world.repository), made, theirs)
    assert world.adapter.unfinished_work(str(target)) is None
    assert (target / "shared.txt").read_text() == "both\n"


def test_a_conflict_is_not_finished_on_a_branch_that_moved(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)
    (target / "shared.txt").write_text("both\n")
    made = world.adapter.finish_conflict(str(target), conflict, "once")

    with pytest.raises(GitError, match=conflict.into):
        world.adapter.finish_conflict(str(target), conflict, "twice")

    assert world.repositories.head_of(target) == made


def test_an_open_conflict_is_put_back(world: World) -> None:
    target, theirs = conflicting_branches(world)
    before = world.repositories.branches_of(world.repository)
    conflict = left_open(world, target, theirs)
    (target / "folder").mkdir()
    (target / "folder" / "new.txt").write_text("new\n")

    world.adapter.put_back(str(target), conflict.into)

    assert world.repositories.branches_of(world.repository) == before
    assert world.adapter.unfinished_work(str(target)) is None
    assert not (target / "folder").exists()
    assert left_open(world, target, theirs) == conflict  # as if for the first time


def test_what_was_changed_besides_the_conflict_is_told_from_the_record(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)
    (target / "shared.txt").write_text("both\n")
    (target / "sub folder").mkdir()
    (target / "sub folder" / "é.txt").write_text("new\n")

    made = world.adapter.finish_conflict(str(target), conflict, "Resolved")

    changed = world.adapter.changed_files(str(target), conflict.tree, made)
    assert changed == ["shared.txt", "sub folder/é.txt"]
    assert world.adapter.changed_files(str(target), made, made) == []


def test_the_branch_checked_out_is_named(world: World) -> None:
    target, theirs = conflicting_branches(world)
    assert world.adapter.checked_out_branch(str(target)) == "target"
    left_open(world, target, theirs)
    assert world.adapter.checked_out_branch(str(target)) == "target"
    with pytest.raises(GitError):
        world.adapter.checked_out_branch(str(world.repository / "nowhere"))


def test_a_detached_head_is_on_no_branch(real: World) -> None:
    target, _ = conflicting_branches(real)
    git(target, "checkout", "--quiet", "--detach")

    assert real.adapter.checked_out_branch(str(target)) is None


def test_a_branch_the_worktree_has_left_is_put_back_and_checked_out(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)
    made = world.adapter.finish_conflict(str(target), conflict, "Combine other")
    world.repositories.switch_branch(target, "elsewhere")

    world.adapter.put_back(str(target), conflict.into, "target")

    assert world.adapter.checked_out_branch(str(target)) == "target"
    assert world.repositories.head_of(target) == conflict.into
    assert world.repositories.branches_of(world.repository)["elsewhere"] == made
    assert world.adapter.unfinished_work(str(target)) is None


def test_a_branch_deleted_under_an_open_merge_is_made_anew_by_a_put_back(real: World) -> None:
    target, theirs = conflicting_branches(real)
    conflict = left_open(real, target, theirs)
    git(target, "update-ref", "-d", "refs/heads/target")

    real.adapter.put_back(str(target), conflict.into, "target")

    assert real.adapter.checked_out_branch(str(target)) == "target"
    assert real.repositories.head_of(target) == conflict.into
    assert real.adapter.unfinished_work(str(target)) is None


def test_a_finished_conflict_is_put_back(world: World) -> None:
    target, theirs = conflicting_branches(world)
    before = world.repositories.branches_of(world.repository)
    conflict = left_open(world, target, theirs)
    (target / "shared.txt").write_text("both\n")
    (target / "new.txt").write_text("new\n")
    world.adapter.finish_conflict(str(target), conflict, "Combine other")

    world.adapter.put_back(str(target), conflict.into)

    assert world.repositories.branches_of(world.repository) == before
    assert world.adapter.unfinished_work(str(target)) is None
    assert not (target / "new.txt").exists()


def test_putting_a_clean_worktree_back_where_it_is_changes_nothing(world: World) -> None:
    target, _ = conflicting_branches(world)
    before = world.repositories.branches_of(world.repository)

    world.adapter.put_back(str(target), before["target"])

    assert world.repositories.branches_of(world.repository) == before
    assert world.adapter.unfinished_work(str(target)) is None


def test_ignored_files_are_left_in_place_throughout(world: World) -> None:
    if isinstance(world.repositories, FakeGit):
        target, theirs = conflicting_branches(world)
        (target / ".gitignore").write_text("kept.env\n")
    else:
        commit_all(world.repository, **{".gitignore": "kept.env\n"})
        target, theirs = conflicting_branches(world)
    (target / "kept.env").write_text("secret")

    conflict = left_open(world, target, theirs)
    assert (target / "kept.env").read_text() == "secret"
    world.adapter.finish_conflict(str(target), conflict, "Combine other")
    assert (target / "kept.env").read_text() == "secret"
    world.adapter.put_back(str(target), conflict.into)
    assert (target / "kept.env").read_text() == "secret"


def test_a_put_back_to_a_commit_that_is_not_there_fails_naming_it(world: World) -> None:
    target, theirs = conflicting_branches(world)
    conflict = left_open(world, target, theirs)
    missing = "1" * 40

    with pytest.raises(BranchNotRestored, match=missing) as raised:
        world.adapter.put_back(str(target), missing)

    assert raised.value.start == missing
    assert world.repositories.head_of(target) == conflict.into
    assert (target / "shared.txt").exists()


def test_a_directory_that_is_no_worktree_is_refused(world: World) -> None:
    inside = world.repository / "folder"
    inside.mkdir()
    head = world.repositories.head_of(world.repository)
    (world.repository / "untracked.txt").write_text("kept")

    with pytest.raises(GitError):
        world.adapter.leave_conflict_open(str(inside), head)
    with pytest.raises(GitError):
        world.adapter.finish_conflict(str(inside), OpenConflict(head, head, [], head, {}), "no")
    with pytest.raises(BranchNotRestored):
        world.adapter.put_back(str(inside), head)

    assert (world.repository / "untracked.txt").read_text() == "kept"


# What a test can have the fake do.


def test_the_fake_fails_to_merge_or_put_back_where_a_test_says_so(fake: World) -> None:
    target, theirs = conflicting_branches(fake)
    git_ = fake.repositories
    assert isinstance(git_, FakeGit)
    git_.merge_failure = "no"
    with pytest.raises(GitError, match="no"):
        git_.leave_conflict_open(str(target), theirs)
    git_.merge_failure = None
    conflict = left_open(fake, target, theirs)

    git_.put_back_fails = True
    with pytest.raises(BranchNotRestored, match=conflict.into):
        git_.put_back(str(target), conflict.into)
    assert (target / "shared.txt").exists()


# What git does with each kind of Conflict.


def same_lines(real: World) -> tuple[Path, str, set[str]]:
    target, theirs = conflicting_branches(real)
    return target, theirs, {"shared.txt"}


def deleted_by_them(real: World) -> tuple[Path, str, set[str]]:
    commit_all(real.repository, **{"gone.txt": "base\n"})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"gone.txt": "edited\n"})
    return target, commit_all(other, **{"gone.txt": None}), {"gone.txt"}


def deleted_by_us(real: World) -> tuple[Path, str, set[str]]:
    commit_all(real.repository, **{"gone.txt": "base\n"})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"gone.txt": None})
    return target, commit_all(other, **{"gone.txt": "edited\n"}), {"gone.txt"}


def renamed(real: World) -> tuple[Path, str, set[str]]:
    lines = [f"line {n}\n" for n in range(20)]
    commit_all(real.repository, **{"old.txt": "".join(lines)})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"old.txt": "".join(["ours\n", *lines[1:]])})
    theirs = commit_all(
        other, **{"old.txt": None, "renamed.txt": "".join(["theirs\n", *lines[1:]])}
    )
    return target, theirs, {"renamed.txt"}


def binary(real: World) -> tuple[Path, str, set[str]]:
    commit_all(real.repository, **{"image.bin": b"\0base"})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"image.bin": b"\0ours"})
    return target, commit_all(other, **{"image.bin": b"\0theirs"}), {"image.bin"}


KINDS = [same_lines, deleted_by_them, deleted_by_us, renamed, binary]
Setup = Callable[[World], tuple[Path, str, set[str]]]


@pytest.mark.parametrize("set_up", KINDS)
def test_each_kind_of_conflict_is_left_open_finished_and_put_back(
    real: World, set_up: Setup
) -> None:
    commit_all(real.repository, **{".gitignore": "*.ignored\n", "quiet.txt": "quiet\n"})
    target, theirs, paths = set_up(real)
    # Theirs changes, adds and deletes files without a Conflict.
    extra = worktree_on(real, "extra")
    git(extra, "reset", "--quiet", "--hard", theirs)
    theirs = commit_all(extra, **{"clean.txt": "from theirs", "quiet.txt": None})
    (target / "local.ignored").write_text("mine")
    ours = files_at(target)
    status = git(target, "status", "--porcelain")

    conflict = left_open(real, target, theirs)

    assert set(conflict.paths) == paths
    assert is_merging(target)
    assert changed_since(target, conflict) == set()

    resolved = {path: f"resolved {path}" for path in paths}
    for path, text in resolved.items():
        (target / path).write_text(text)
    (target / "agent.txt").write_text("new")
    assert changed_since(target, conflict) == paths | {"agent.txt"}

    made = real.adapter.finish_conflict(str(target), conflict, "Combine it\n\nWith a body")

    assert git(target, "show", "-s", "--format=%P", made) == f"{conflict.into} {theirs}"
    assert git(target, "show", "-s", "--format=%B", made) == "Combine it\n\nWith a body"
    held = files_at(target)
    assert held.items() >= (resolved | {"clean.txt": "from theirs", "agent.txt": "new"}).items()
    assert not held.keys() & {"quiet.txt", "old.txt", "local.ignored"}
    assert git(target, "status", "--porcelain") == ""
    assert not is_merging(target)

    real.adapter.put_back(str(target), conflict.into)
    assert (files_at(target), git(target, "status", "--porcelain")) == (ours, status)

    assert left_open(real, target, theirs) == conflict
    (target / "agent.txt").write_text("new")
    real.adapter.put_back(str(target), conflict.into)

    assert not is_merging(target)
    assert real.repositories.head_of(target) == conflict.into
    assert (files_at(target), git(target, "status", "--porcelain")) == (ours, status)
    assert {p.name for p in target.iterdir()} == {*ours, ".git", "local.ignored"}
    assert (target / "local.ignored").read_text() == "mine"


def test_a_conflict_can_be_finished_by_deleting_the_file(real: World) -> None:
    target, theirs = conflicting_branches(real)
    conflict = left_open(real, target, theirs)
    (target / "shared.txt").unlink()

    real.adapter.finish_conflict(str(target), conflict, "Drop it")

    assert "shared.txt" not in files_at(target)


def nothing(worktree: Path) -> None:
    pass


def add_everything(worktree: Path) -> None:
    git(worktree, "add", "--all", "--force")


def empty_the_index(worktree: Path) -> None:
    git(worktree, "rm", "-r", "--quiet", "--cached", "--force", ".")


def end_the_merge(worktree: Path) -> None:
    git(worktree, "reset", "--quiet")


def hide_changes(worktree: Path) -> None:
    git(worktree, "add", "shared.txt")
    git(worktree, "update-index", "--skip-worktree", "shared.txt")
    git(worktree, "update-index", "--assume-unchanged", "tracked.ignored")
    (worktree / "shared.txt").write_text("resolved\n")


@pytest.mark.parametrize(
    "meddle", [nothing, add_everything, empty_the_index, end_the_merge, hide_changes]
)
def test_the_index_has_no_say_in_the_history_or_the_put_back(
    real: World, meddle: Callable[[Path], None]
) -> None:
    # A tracked file stays tracked, whatever the rules say of it.
    commit_all(real.repository, **{".gitignore": "*.ignored\n", "tracked.ignored": "base"})
    target, theirs = conflicting_branches(real)
    (target / "local.ignored").write_text("mine")
    conflict = left_open(real, target, theirs)
    (target / "shared.txt").write_text("resolved\n")
    (target / "tracked.ignored").write_text("changed")

    meddle(target)
    real.adapter.finish_conflict(str(target), conflict, "Combine other")

    assert files_at(target) == {
        ".gitignore": "*.ignored",
        "shared.txt": "resolved",
        "tracked.ignored": "changed",
    }
    assert git(target, "status", "--porcelain") == ""
    assert "S shared.txt" not in git(target, "ls-files", "-t")

    real.adapter.put_back(str(target), conflict.into)
    left_open(real, target, theirs)
    (target / "tracked.ignored").write_text("changed")
    meddle(target)
    real.adapter.put_back(str(target), conflict.into)

    assert (target / "shared.txt").read_text() == "ours\n"
    assert (target / "tracked.ignored").read_text() == "base"
    assert (target / "local.ignored").read_text() == "mine"
    assert git(target, "status", "--porcelain") == ""


# A file about git, which quotes a Conflict. The last lines are where the Conflict is.
LOOKALIKE = """\
<<<<<<< HEAD
quoted
=======
quoted too
>>>>>>> topic
Heading
=======
"""


def test_markers_of_the_merge_are_told_from_text_that_was_there(real: World) -> None:
    commit_all(real.repository, **{"manual.txt": LOOKALIKE + "last\n"})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"manual.txt": LOOKALIKE + "ours\n"})
    theirs = commit_all(other, **{"manual.txt": LOOKALIKE + "theirs\n"})

    conflict = left_open(real, target, theirs)

    left = (target / "manual.txt").read_text()
    written = left.removeprefix(LOOKALIKE)
    assert written == f"<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> {theirs}\n"
    assert conflict.holds_markers("manual.txt", left.encode())
    assert not conflict.holds_markers("manual.txt", (LOOKALIKE + "ours\ntheirs\n").encode())
    for marker in ("<<<<<<< HEAD\n", "=======\n", f">>>>>>> {theirs}\n"):
        resolved = LOOKALIKE + "ours\n" + marker + "theirs\n"
        assert conflict.holds_markers("manual.txt", resolved.encode()), marker
    assert not conflict.holds_markers("another.txt", left.encode())


def test_markers_once_committed_by_us_are_text_that_was_there(real: World) -> None:
    target, theirs = conflicting_branches(real)
    left_open(real, target, theirs)
    old = (target / "shared.txt").read_text()
    real.adapter.put_back(str(target), real.repositories.head_of(target))
    commit_all(target, **{"shared.txt": old})  # as someone who gave up on this very merge might

    conflict = left_open(real, target, theirs)

    assert conflict.holds_markers("shared.txt", (target / "shared.txt").read_bytes())
    assert not conflict.holds_markers("shared.txt", old.encode())


def test_markers_of_a_renamed_file_and_of_one_with_windows_line_ends_are_known(
    real: World,
) -> None:
    target, theirs, _ = renamed(real)
    commit_all(target, **{"dos.txt": "ours\r\n"})
    extra = worktree_on(real, "extra")
    git(extra, "reset", "--quiet", "--hard", theirs)
    theirs = commit_all(extra, **{"dos.txt": "theirs\r\n"})

    conflict = left_open(real, target, theirs)

    assert set(conflict.paths) == {"renamed.txt", "dos.txt"}
    for path in conflict.paths:
        left = (target / path).read_bytes()
        assert conflict.holds_markers(path, left)
        opening = next(line for line in left.splitlines(True) if line.startswith(b"<<<<<<<"))
        assert conflict.holds_markers(path, opening + b"resolved\n")
        assert not conflict.holds_markers(path, b"resolved\n")


def test_the_users_settings_do_not_change_what_a_conflict_leaves(real: World) -> None:
    for name, value in {
        "merge.conflictStyle": "diff3",
        "rerere.enabled": "true",
        "rerere.autoUpdate": "true",
    }.items():
        git(real.repository, "config", name, value)
    target, theirs = conflicting_branches(real)
    # A resolution git remembers, which it would write over the markers.
    with pytest.raises(Exception, match="merge"):
        git(target, "merge", theirs)
    (target / "shared.txt").write_text("remembered\n")
    git(target, "commit", "--quiet", "--all", "-m", "by hand")
    git(target, "reset", "--quiet", "--hard", "HEAD~1")

    left_open(real, target, theirs)

    assert (target / "shared.txt").read_text() == (
        f"<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> {theirs}\n"
    )


def test_a_path_git_would_quote_is_named_as_it_is(real: World) -> None:
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"odd ž\n.txt": "ours\n"})
    theirs = commit_all(other, **{"odd ž\n.txt": "theirs\n"})

    conflict = left_open(real, target, theirs)

    assert conflict.paths == ["odd ž\n.txt"]
    assert conflict.holds_markers(conflict.paths[0], (target / conflict.paths[0]).read_bytes())


def test_a_merge_git_refuses_to_begin_changes_nothing(real: World) -> None:
    target, theirs = conflicting_branches(real)
    (target / "shared.txt").write_text("not committed\n")
    began = real.repositories.head_of(target)

    with pytest.raises(GitError):
        real.adapter.leave_conflict_open(str(target), theirs)

    assert real.repositories.head_of(target) == began
    assert (target / "shared.txt").read_text() == "not committed\n"
    assert not is_merging(target)


def test_a_put_back_removes_a_repository_made_in_the_worktree(real: World) -> None:
    target, _ = conflicting_branches(real)
    real.repositories.make_repository(target / "nested")

    real.adapter.put_back(str(target), real.repositories.head_of(target))

    assert not (target / "nested").exists()


def test_a_put_back_that_git_refuses_is_the_branch_not_restored(real: World) -> None:
    target, theirs = conflicting_branches(real)
    conflict = left_open(real, target, theirs)
    lock = Path(git(target, "rev-parse", "--absolute-git-dir"), "index.lock")
    lock.touch()

    with pytest.raises(BranchNotRestored, match=conflict.into) as raised:
        real.adapter.put_back(str(target), conflict.into)
    assert raised.value.start == conflict.into

    lock.unlink()
    real.adapter.put_back(str(target), conflict.into)
    assert git(target, "status", "--porcelain") == ""


def lines_from(first: str) -> str:
    return "".join([f"{first}\n", *(f"line {n}\n" for n in range(20))])


@pytest.mark.parametrize("they_add_it_too", [False, True])
def test_markers_are_known_in_a_file_both_sides_renamed_or_one_renamed_and_one_added(
    real: World, they_add_it_too: bool
) -> None:
    commit_all(real.repository, **{"old.txt": lines_from("base")})
    target, other = worktree_on(real, "target"), worktree_on(real, "other")
    commit_all(target, **{"old.txt": None, "ours.txt": lines_from("ours")})
    if they_add_it_too:
        theirs = commit_all(other, **{"old.txt": lines_from("theirs"), "ours.txt": "added\n"})
    else:
        theirs = commit_all(other, **{"old.txt": None, "theirs.txt": lines_from("theirs")})

    conflict = left_open(real, target, theirs)

    marked = [p for p in conflict.paths if (target / p).exists()]
    assert "ours.txt" in marked
    for path in marked:
        lines = (target / path).read_text().splitlines()
        markers = [line for line in lines if line.startswith(("<<<<<<<", "=======", ">>>>>>>"))]
        assert len(markers) >= 3
        for marker in markers:
            assert conflict.holds_markers(path, f"resolved\n{marker}\n".encode()), marker


def test_a_put_back_removes_what_the_open_merge_added_though_it_is_ignored(real: World) -> None:
    commit_all(real.repository, **{".gitignore": "*.ignored\n", "dropped.ignored": "base"})
    target, theirs = conflicting_branches(real)
    commit_all(target, **{"dropped.ignored": None})
    extra = worktree_on(real, "extra")
    git(extra, "reset", "--quiet", "--hard", theirs)
    theirs = commit_all(extra, **{"deep/added.ignored": "theirs", "odd[1]*.ignored": "theirs"})
    # Theirs has this one too, but not from this merge: it is the user's own by now.
    (target / "dropped.ignored").write_text("mine")
    (target / "odd1.ignored").write_text("mine")
    conflict = left_open(real, target, theirs)
    assert (target / "deep" / "added.ignored").exists()

    real.adapter.put_back(str(target), conflict.into)

    assert not (target / "deep").exists()
    assert not (target / "odd[1]*.ignored").exists()
    assert (target / "dropped.ignored").read_text() == "mine"
    assert (target / "odd1.ignored").read_text() == "mine"


def test_a_sparse_checkout_stays_sparse_and_loses_nothing(real: World) -> None:
    commit_all(real.repository, **{"outside/file.txt": "kept"})
    target, theirs = conflicting_branches(real)
    git(target, "sparse-checkout", "set", "--no-cone", "/*", "!/outside/")
    conflict = left_open(real, target, theirs)
    (target / "shared.txt").write_text("both\n")

    real.adapter.finish_conflict(str(target), conflict, "Combine other")

    assert files_at(target) == {"shared.txt": "both", "outside/file.txt": "kept"}
    assert real.adapter.unfinished_work(str(target)) is None
    real.adapter.put_back(str(target), conflict.into)
    assert real.adapter.unfinished_work(str(target)) is None
    assert not (target / "outside").exists()
