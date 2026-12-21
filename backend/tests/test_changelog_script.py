import importlib.util
from pathlib import Path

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
