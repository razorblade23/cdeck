"""The recorded Sessions of the public docs' pictures (website/media/recordings) hold nothing
personal, and the program that made them so (website/media/scrub.py) does what it says.
"""

import importlib.util
import json
from pathlib import Path

import pytest

MEDIA = Path(__file__).parents[2] / "website/media"
RECORDINGS = sorted((MEDIA / "recordings").glob("*.json"))

spec = importlib.util.spec_from_file_location("scrub", MEDIA / "scrub.py")
assert spec is not None and spec.loader is not None
scrub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scrub)

WORKTREE = "/tmp/x/cdeck-preview.Ab12Cd/data/cdeck/worktrees/5-times-0a1b"


def raw(*rows):
    screen = {str(number): row for number, row in enumerate(rows)}
    return {"columns": 80, "rows": 5, "events": [[0, "screen", screen, None]]}


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda path: path.stem)
def test_a_recording_holds_nothing_personal(path):
    text = path.read_text(encoding="utf-8")
    recording = json.loads(text)
    seen = set(scrub.screens(recording)) if "events" in recording else {text}
    assert scrub.problems(text, seen, set()) == set()


def test_the_recordings_are_small():
    assert RECORDINGS
    assert sum(path.stat().st_size for path in RECORDINGS) < 1_000_000


def test_a_path_of_the_throwaway_becomes_one_in_a_home_at_the_same_width():
    [line] = scrub.convert(raw(f"in {WORKTREE} now"))["lines"]
    assert line.startswith("in ~/.local/share/cdeck/worktrees/5-times-0a1b  ")
    assert line.endswith(" now")
    assert len(line) == len(f"in {WORKTREE} now")


def test_the_plan_of_the_account_goes_whatever_its_colours():
    made = scrub.convert(raw("Sonnet \x1b[2m·\x1b[0m \x1b[2mClaude\x1b[0m \x1b[2mMax\x1b[0m"))
    assert "Max" not in made["lines"][0]


def test_a_line_keeps_the_colour_tmux_wrote_on_the_line_above():
    made = scrub.convert(raw("\x1b[31mred", "still red\x1b[39m, no more"))
    assert made["lines"][1] == "\x1b[31mstill red\x1b[0m, no more"


@pytest.mark.parametrize(
    "rows",
    [
        ("mail someone@example.com",),
        ("\x1b[1mWelcome\x1b[0m back",),
        ("a long line that ends in /ho", "me/someone/project"),
        ("key sk-ant-REDACTED",),
        ("on Some\x1b[1mhost",),
    ],
)
def test_what_is_personal_is_found_however_it_is_drawn(rows):
    recording = scrub.convert(raw(*rows))
    assert scrub.problems(scrub.written(recording), set(scrub.screens(recording)), {"somehost"})
