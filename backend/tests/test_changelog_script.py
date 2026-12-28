import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "changelog.py"
_spec = importlib.util.spec_from_file_location("changelog_script", _PATH)
assert _spec and _spec.loader
changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changelog)

URL = "https://github.com/o/r/pull/7"


def test_inserts_into_empty_unreleased():
    text = "# Changelog\n\n## Unreleased\n\n## 0.1.0 - 2026-12-21\n\n- Old.\n"
    got = changelog.add_entry(text, "Add a thing", 7, URL)
    assert got == (
        "# Changelog\n\n## Unreleased\n\n"
        f"- Add a thing ([#7]({URL}))\n\n"
        "## 0.1.0 - 2026-12-21\n\n- Old.\n"
    )


def test_newest_first():
    text = "## Unreleased\n\n- Older ([#5](u))\n\n## 0.1.0\n"
    got = changelog.add_entry(text, "Newer", 7, URL)
    assert got == f"## Unreleased\n\n- Newer ([#7]({URL}))\n- Older ([#5](u))\n\n## 0.1.0\n"


def test_unreleased_last_in_file():
    got = changelog.add_entry("## Unreleased\n", "Thing", 7, URL)
    assert got == f"## Unreleased\n\n- Thing ([#7]({URL}))\n"


def test_strips_task_prefix_and_suffix_and_newlines():
    got = changelog.add_entry("## Unreleased\n", "T-915: Flatten\nbreakdown (T-718) ", 7, URL)
    assert f"- Flatten breakdown ([#7]({URL}))" in got


def test_idempotent():
    once = changelog.add_entry("## Unreleased\n", "Thing", 7, URL)
    assert changelog.add_entry(once, "Thing", 7, URL) == once


def test_creates_missing_unreleased_before_first_heading():
    text = "# Changelog\n\nIntro.\n\n## 0.1.0\n\n- Old.\n"
    got = changelog.add_entry(text, "Thing", 7, URL)
    assert (
        got == f"# Changelog\n\nIntro.\n\n## Unreleased\n\n- Thing ([#7]({URL}))\n\n"
        "## 0.1.0\n\n- Old.\n"
    )


def test_creates_unreleased_at_end_without_headings():
    got = changelog.add_entry("Intro.\n", "Thing", 7, URL)
    assert got == f"Intro.\n\n## Unreleased\n\n- Thing ([#7]({URL}))\n"


def test_release_renames_unreleased_and_starts_an_empty_one():
    text = "Intro.\n\n## Unreleased\n\n- New.\n\n## 0.1.0 - 2026-12-21\n\n- Old.\n"
    got = changelog.release(text, "0.2.0", "2026-12-28")
    assert got == (
        "Intro.\n\n## Unreleased\n\n## 0.2.0 - 2026-12-28\n\n- New.\n\n"
        "## 0.1.0 - 2026-12-21\n\n- Old.\n"
    )


def test_an_entry_after_a_release_goes_under_the_new_unreleased():
    text = changelog.release("## Unreleased\n\n- New.\n", "0.2.0", "2026-12-28")
    got = changelog.add_entry(text, "Later", 7, URL)
    assert got == (f"## Unreleased\n\n- Later ([#7]({URL}))\n\n## 0.2.0 - 2026-12-28\n\n- New.\n")


@pytest.mark.parametrize(
    "text",
    [
        "## Unreleased\n",
        "## Unreleased\n\n## 0.1.0 - 2026-12-21\n\n- Old.\n",
        "## 0.1.0 - 2026-12-21\n\n- Old.\n",
        "## Unreleased\n\n- New.\n\n## 0.2.0 - 2026-12-27\n\n- Old.\n",
    ],
)
def test_release_refuses_when_there_is_nothing_to_release_or_the_version_exists(text):
    with pytest.raises(ValueError):
        changelog.release(text, "0.2.0", "2026-12-28")


def test_the_commands_the_workflow_runs(tmp_path, monkeypatch):
    file = tmp_path / "CHANGELOG.md"
    file.write_text("## Unreleased\n", encoding="utf-8")

    def run(*args: str) -> None:
        monkeypatch.setattr("sys.argv", ["changelog.py", "--file", str(file), *args])
        changelog.main()

    run("add", "--title", "Thing", "--number", "7", "--url", URL)
    run("release", "--version", "0.2.0", "--date", "2026-12-28")
    released = f"## Unreleased\n\n## 0.2.0 - 2026-12-28\n\n- Thing ([#7]({URL}))\n"
    assert file.read_text(encoding="utf-8") == released
    with pytest.raises(SystemExit, match="Nothing is unreleased"):
        run("release", "--version", "0.3.0", "--date", "2026-12-29")
    assert file.read_text(encoding="utf-8") == released
