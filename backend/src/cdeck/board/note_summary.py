"""What a Session is told of its Task's Notes in its starting prompt (ADR-0084): how many there are
of each Category and a line for each current one, never their full text.

It is the same for every Project, and it is kept short enough that no number or size of Notes makes
a launch fail. A Note's first line may be anybody's words, so it is quoted, stripped of control
characters and cut.
"""

import json
import unicodedata
from collections import Counter
from collections.abc import Sequence

from cdeck import note_author
from cdeck.board import note_marks, task_numbers
from cdeck.board.models import Note
from cdeck.note_category import CATEGORIES, PLAIN

MAX_SUMMARY_BYTES = 8 * 1024  # that all of it takes of the prompt
MAX_FIRST_LINE = 120  # characters of a Note's first line


def summarize(
    notes: Sequence[Note], task_number: int, room: int, without_note_id: int | None = None
) -> str | None:
    """The summary of these Notes, all those of the Task with this number, oldest first, in at
    most `room` bytes of UTF-8. None if there is nothing to say or not even its opening fits.
    `without_note_id` is the Continuation Note that the prompt holds in full, which is left out.

    If not every current Note fits, the newest are listed and the others counted.
    """
    notes = [note for note in notes if note.id != without_note_id]
    if not notes:
        return None
    current = [note for note in notes if not note_marks.is_superseded(note)]
    room = min(room, MAX_SUMMARY_BYTES)
    name = task_numbers.name(task_number)
    left_out = without_note_id is not None
    intro = _intro(current, len(notes) - len(current), name, left_out)
    lines = [_line(note) for note in current]
    whole = "\n".join([intro, *lines])
    if _size(whole) <= room:
        return whole
    # Room for the line saying how many are missing is kept back, here at its longest.
    room -= _size(intro) + _size(f"\n{_more(len(lines), name)}")
    if room < 0:
        return None
    listed = 0
    for line in reversed(lines):
        if (room := room - _size(f"\n{line}")) < 0:
            break
        listed += 1
    more = _more(len(lines) - listed, name)
    return "\n".join([intro, *lines[len(lines) - listed :], more])


def _size(text: str) -> int:
    return len(text.encode())


def _intro(current: list[Note], superseded: int, name: str, left_out: bool) -> str:
    counts = Counter(note.category or PLAIN for note in current)
    each = ", ".join(f"{counts[c]} {c}" for c in (*CATEGORIES, PLAIN) if counts[c])
    beside = " besides the Continuation Note below" if left_out else ""
    found = f"{len(current)} current ({each})" if current else "none current"
    text = f"Notes on this Task{beside}: {found}, {superseded} superseded."
    if not current:
        return f"{text} `cdeck task show {name}` lists them."
    return (
        f"{text} Their text is not here: read one with `cdeck task show {name} --note <number>`, "
        "with the number after `Note`. In quotes is the first line of each, as its author wrote it."
    )


def _line(note: Note) -> str:
    author = note_author.words(note.author, you="the user")
    first = json.dumps(_first_line(note.text), ensure_ascii=False)
    category = note.category or PLAIN
    return f"- Note {note.id}, {category}, {author}, {len(note.text)} characters: {first}"


def _first_line(text: str) -> str:
    """The first line that says anything, without control characters, cut if long."""
    for line in text.splitlines():
        # `C` is every kind of control and format character, and lone surrogates.
        kept = "".join(c for c in " ".join(line.split()) if unicodedata.category(c)[0] != "C")
        if kept := kept.strip():
            if len(kept) > MAX_FIRST_LINE:
                return f"{kept[:MAX_FIRST_LINE].rstrip()}..."
            return kept
    return ""


def _more(count: int, name: str) -> str:
    noun = "Note is" if count == 1 else "Notes are"
    return (
        f"{count} older current {noun} not listed here: `cdeck task show {name}` prints them all."
    )
