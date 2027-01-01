"""How a Note is named where it is printed: by its number, Category, author and time."""

from typing import Any

from cdeck import note_author


def heading(note: dict[str, Any], *, time_of_edit: bool = False) -> str:
    """`Note 241, brief, an Agent, <time>`; a plain Note has no Category. With `time_of_edit` an
    edited one says when, and else only that it was.
    """
    parts = [f"Note {note['id']}"]
    if note["category"]:
        parts.append(note["category"])
    parts += [note_author.words(note["author"]), str(note["created_at"])]
    if note["edited_at"]:
        parts.append(f"edited {note['edited_at']}" if time_of_edit else "edited")
    return ", ".join(parts)


def superseded_by(note: dict[str, Any]) -> str | None:
    """`superseded by Note 245`, by a Note of this or another Task, or `superseded by T-99`; None
    for a current Note.

    The Task of a Note on another one is named, as whoever reads this needs it to open that Note.
    The text a Run holds says `Note 245` alone (`workflows.task_text.held_note`).
    """
    mark = note["superseded"]
    if mark is None:
        return None
    if mark["note_id"] is None:
        return f"superseded by T-{mark['task_number']}"
    where = "" if mark["task_number"] == note["task_number"] else f" of T-{mark['task_number']}"
    return f"superseded by Note {mark['note_id']}{where}"
