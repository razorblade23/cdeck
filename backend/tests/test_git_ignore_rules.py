"""What git ignores and the files that say so, against real repositories."""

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


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    top = tmp_path / "repository"
    GitRepositories().make_repository(top)
    return top


def write(top: Path, name: str, text: str = "x") -> None:
    (top / name).parent.mkdir(parents=True, exist_ok=True)
    (top / name).write_text(text)


def test_ignored_folders_are_listed_whole_and_tracked_files_never(repository: Path) -> None:
    write(repository, ".gitignore", ".venv/\n*.json\n")
    write(repository, "backend/.venv/lib/.agents/x")
    write(repository, "pkg/.claude/tracked.json")
    write(repository, "pkg/.claude/loose.json")
    git(repository, "add", "-f", "pkg/.claude/tracked.json")

    ignored = GitCli().ignored_paths(str(repository))

    assert "backend/.venv/" in ignored
    assert "pkg/.claude/loose.json" in ignored
    assert "pkg/.claude/tracked.json" not in ignored


def test_the_rules_are_each_gitignore_and_the_exclude_file_and_follow_their_text(
    repository: Path,
) -> None:
    write(repository, ".gitignore", ".venv/\n")
    write(repository, "pkg/.gitignore", "build/\n")
    write(repository, ".venv/.gitignore", "*\n")  # made by uv; inside an ignored folder
    adapter = GitCli()

    before = adapter.ignore_rules(str(repository))
    write(repository, "pkg/.gitignore", "build/\nfoo/\n")
    changed = adapter.ignore_rules(str(repository))
    write(repository, ".git/info/exclude", "bar/\n")
    excluded = adapter.ignore_rules(str(repository))

    assert {".gitignore", "pkg/.gitignore"} <= set(before)
    assert ".venv/.gitignore" not in before
    assert changed["pkg/.gitignore"] != before["pkg/.gitignore"]
    assert changed[".gitignore"] == before[".gitignore"]
    assert excluded["info/exclude"] != changed["info/exclude"]


def test_a_directory_that_is_not_in_a_repository_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(GitError):
        GitCli().ignore_rules(str(tmp_path))


def test_a_gitignore_that_ignores_itself_still_counts(repository: Path) -> None:
    adapter = GitCli()
    before = adapter.ignore_rules(str(repository))

    write(repository, "d/.gitignore", "*\n")
    write(repository, "d/.claude/settings.json")

    assert adapter.ignore_rules(str(repository))["d/.gitignore"]
    assert adapter.ignore_rules(str(repository)) != before


def test_only_a_gitignore_in_a_folder_its_ancestors_do_not_ignore_counts(
    repository: Path,
) -> None:
    write(repository, ".gitignore", ".*\n!/.gitignore\n")
    write(repository, "sub/.gitignore", ".claude/\n")
    write(repository, ".venv/.gitignore", "*\n")
    write(repository, "node/.hidden/.gitignore", "*\n")

    rules = GitCli().ignore_rules(str(repository))

    assert "sub/.gitignore" in rules  # ignored itself by `.*`, but `sub/` is not
    assert ".venv/.gitignore" not in rules
    assert "node/.hidden/.gitignore" not in rules


def test_a_gitignore_that_cannot_be_read_is_hashed_as_unreadable(repository: Path) -> None:
    write(repository, ".gitignore", "x\n")
    (repository / "a").mkdir()
    (repository / "a/.gitignore").symlink_to(repository / "nowhere")  # leads nowhere
    (repository / "b").mkdir()
    (repository / "b/.gitignore").symlink_to(repository / "a")  # leads to a folder

    rules = GitCli().ignore_rules(str(repository))

    assert rules["a/.gitignore"] == "unreadable"
    assert rules["b/.gitignore"] == "unreadable"
    assert rules[".gitignore"] != "unreadable"


def test_a_folder_that_was_not_ignored_once_it_was_untracked_is_listed_whole(
    repository: Path,
) -> None:
    write(repository, ".gitignore", "vendor/\n")
    write(repository, "vendor/sub/.claude/settings.json")
    git(repository, "add", "-f", "vendor/sub/.claude/settings.json")
    adapter = GitCli()
    assert "vendor/" not in adapter.ignored_paths(str(repository))

    git(repository, "rm", "--cached", "-q", "vendor/sub/.claude/settings.json")

    assert "vendor/" in adapter.ignored_paths(str(repository))
    assert "vendor/sub/.claude/settings.json" not in adapter.tracked_files(str(repository))
