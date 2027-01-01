"""The checks made after a step that changes files: branches, tags and nested Agent configuration
(ADR-0013), as pure comparisons over snapshots.
"""

from pathlib import Path

from cdeck.workflows import checks


def test_a_moved_and_a_deleted_ref_are_each_reported_with_old_and_new() -> None:
    before = {"refs/heads/main": "a1", "refs/tags/v1": "t1", "refs/heads/old": "o1"}
    after = {"refs/heads/main": "a2", "refs/tags/v1": "t3", "refs/tags/v2": "t2"}

    found = checks.ref_changes(before, after, own_branch=None)

    assert found == [
        {"ref": "refs/heads/main", "old": "a1", "new": "a2"},
        {"ref": "refs/heads/old", "old": "o1", "new": None},
        {"ref": "refs/tags/v1", "old": "t1", "new": "t3"},
    ]


def test_the_tasks_own_branch_may_move() -> None:
    before = {"refs/heads/cdeck/1-x": "a1", "refs/heads/main": "m"}
    after = {"refs/heads/cdeck/1-x": "a2", "refs/heads/main": "m"}

    assert checks.ref_changes(before, after, own_branch="cdeck/1-x") == []


def test_a_new_ref_is_not_a_change_whatever_its_name() -> None:
    before = {"refs/heads/main": "m"}
    after = before | {"refs/heads/cdeck/7-fix-it": "a", "refs/heads/x": "b", "refs/tags/v1": "c"}

    assert checks.ref_changes(before, after, own_branch=None) == []


def test_only_branches_are_asked_whether_their_change_passes() -> None:
    before = {"refs/heads/a": "a1", "refs/heads/b/c": "b1", "refs/tags/v1": "t1"}
    after = {"refs/heads/a": "a2"}
    asked = []

    def passes(branch: str, old: str, new: str | None) -> bool:
        asked.append((branch, old, new))
        return branch == "a"

    found = checks.ref_changes(before, after, None, passes)

    assert asked == [("a", "a1", "a2"), ("b/c", "b1", None)]
    assert [c["ref"] for c in found] == ["refs/heads/b/c", "refs/tags/v1"]


def test_a_tag_of_the_same_name_as_the_own_branch_is_still_watched() -> None:
    before = {"refs/tags/cdeck/1-x": "a1"}
    after = {"refs/tags/cdeck/1-x": "a2"}

    assert len(checks.ref_changes(before, after, own_branch="cdeck/1-x")) == 1


def write(top: Path, name: str, text: str = "x") -> None:
    (top / name).parent.mkdir(parents=True, exist_ok=True)
    (top / name).write_text(text)


def test_nested_configuration_is_found_below_the_top_only(tmp_path: Path) -> None:
    write(tmp_path, ".claude/settings.json")
    write(tmp_path, ".mcp.json")
    write(tmp_path, "pkg/.mcp.json")
    write(tmp_path, "pkg/sub/.claude/commands/x.md")
    write(tmp_path, "pkg/readme.md")
    write(tmp_path, ".git/.claude/x")

    assert sorted(checks.nested_configuration(tmp_path)) == [
        "pkg/.mcp.json",
        "pkg/sub/.claude/commands/x.md",
    ]


def test_new_and_changed_and_removed_nested_configuration_are_reported(tmp_path: Path) -> None:
    write(tmp_path, "a/.mcp.json", "one")
    write(tmp_path, "b/.mcp.json", "one")
    write(tmp_path, "c/.claude/x.md", "one")
    before = checks.nested_configuration(tmp_path)
    write(tmp_path, "a/.mcp.json", "two")
    write(tmp_path, "d/.claude/new.md", "new")
    (tmp_path / "c/.claude/x.md").unlink()

    assert checks.configuration_changes(before, checks.nested_configuration(tmp_path)) == [
        "a/.mcp.json",
        "c/.claude/x.md",
        "d/.claude/new.md",
    ]


def test_nothing_changed_reports_nothing(tmp_path: Path) -> None:
    write(tmp_path, "a/.mcp.json")
    snapshot = checks.nested_configuration(tmp_path)

    assert checks.configuration_changes(snapshot, checks.nested_configuration(tmp_path)) == []


def test_ignored_folders_are_not_walked_and_what_is_in_them_is_left_out(tmp_path: Path) -> None:
    write(tmp_path, ".venv/lib/.agents/x")
    write(tmp_path, "other/.mcp.json")
    write(tmp_path, "pkg/.claude/kept.json")

    found = checks.nested_configuration(tmp_path, [".venv/"])

    assert sorted(found) == ["other/.mcp.json", "pkg/.claude/kept.json"]


def test_being_ignored_never_exempts_a_folder_named_for_configuration(tmp_path: Path) -> None:
    write(tmp_path, "packages/app/.claude/settings.json")
    write(tmp_path, "packages/app/.codex/config.toml")
    write(tmp_path, ".venv/lib/.agents/x")

    ignored = ["packages/app/.claude/", "packages/app/.codex/", ".venv/", "packages/app/.mcp.json"]
    write(tmp_path, "packages/app/.mcp.json")

    assert sorted(checks.nested_configuration(tmp_path, ignored)) == [
        "packages/app/.claude/settings.json",
        "packages/app/.codex/config.toml",
        "packages/app/.mcp.json",
    ]


def test_an_ignored_folder_that_holds_tracked_configuration_is_still_walked(tmp_path: Path) -> None:
    write(tmp_path, "vendor/sub/.claude/settings.json")
    write(tmp_path, "vendor/other/.agents/x")
    write(tmp_path, "build/.agents/x")

    found = checks.nested_configuration(
        tmp_path, ["vendor/", "build/"], ["vendor/sub/.claude/settings.json"]
    )

    assert sorted(found) == ["vendor/other/.agents/x", "vendor/sub/.claude/settings.json"]


def test_a_start_snapshot_is_left_with_what_is_ignored_the_same_way(tmp_path: Path) -> None:
    before = {
        ".venv/lib/.agents/x": "h",
        "pkg/.claude/y": "h",
        "vendor/sub/.claude/s": "h",
        "a/.mcp.json": "h",
    }

    left = checks.without_ignored(
        before, [".venv/", "pkg/.claude/", "vendor/"], ["vendor/sub/.claude/s"]
    )

    assert sorted(left) == ["a/.mcp.json", "pkg/.claude/y", "vendor/sub/.claude/s"]


def test_what_is_nested_configuration() -> None:
    assert checks.is_configuration("a/.mcp.json")
    assert checks.is_configuration("a/.claude/x/y")
    assert not checks.is_configuration(".mcp.json")
    assert not checks.is_configuration(".claude/x")
    assert not checks.is_configuration("a/b.json")
