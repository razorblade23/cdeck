"""What `cdeck task export` writes: one Markdown file for each Task, and how it is written to a
folder without ever touching a file cdeck did not write.
"""

import os
import re
import tempfile
from pathlib import Path
from typing import Any

from cdeck import note_author

MARKER_PREFIX = "# written by cdeck task export: "
_MARKER = re.compile(r"^# written by cdeck task export: T-([0-9]+)$")
_MARKER_LOOKS = 6  # the marker is among the first lines of a file, inside its front matter
_SLUG_LIMIT = 60


def file_name(task: dict[str, Any]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", task["title"].lower()).strip("-")[:_SLUG_LIMIT].strip("-")
    return f"T-{task['number']}-{slug or 'task'}.md"


def _printable(char: str) -> bool:
    code = ord(char)
    return (
        0x20 <= code <= 0x7E
        or 0xA0 <= code <= 0xD7FF
        or 0xE000 <= code <= 0xFFFD
        or 0x10000 <= code <= 0x10FFFF
    )


def quoted(text: str) -> str:
    """`text` as a YAML double-quoted string, whatever it holds: quotes, colons, newlines, and
    the characters YAML will not carry raw.
    """
    out = ['"']
    for char in text:
        if char == '"':
            out.append('\\"')
        elif char == "\\":
            out.append("\\\\")
        elif char == "\n":
            out.append("\\n")
        elif char == "\t":
            out.append("\\t")
        elif char == "\r":
            out.append("\\r")
        elif _printable(char) and char not in "\u2028\u2029":
            out.append(char)
        elif ord(char) <= 0xFFFF:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(f"\\U{ord(char):08x}")
    out.append('"')
    return "".join(out)


def _labels(task: dict[str, Any]) -> list[str]:
    lines = []
    for label in task["labels"]:
        lines.append(f"  - name: {quoted(label['name'])}")
        lines.append(f"    set_by: {quoted(label['origin'])}")
    return lines or ["  []"]


def render(task: dict[str, Any], notes: list[dict[str, Any]]) -> str:
    def number_or_null(value: int | None) -> str:
        return "null" if value is None else str(value)

    labels = _labels(task)
    front = [
        "---",
        f"{MARKER_PREFIX}T-{task['number']}",
        f"number: {task['number']}",
        f"title: {quoted(task['title'])}",
        f"column: {quoted(task['column'])}",
    ]
    front += ["labels: []"] if labels == ["  []"] else ["labels:", *labels]
    if task.get("kind") is None:
        front.append("assessment: null")
    else:
        front += [
            "assessment:",
            f"  kind: {quoted(task['kind'])}",
            f"  effort: {quoted(task['effort'])}",
            f"  areas: [{', '.join(quoted(a) for a in task['areas'])}]",
        ]
    front.append(f"track: {quoted(task['track']) if task.get('track') else 'null'}")
    front.append(f"parent: {number_or_null(task['parent_number'])}")
    blockers = [str(b["number"]) for b in task["blocked_by"]]
    front.append(f"blocked_by: [{', '.join(blockers)}]")
    if task["issue_number"] is None:
        front.append("issue: null")
    else:
        front += ["issue:", f"  number: {task['issue_number']}"]
        front.append(f"  url: {quoted(task['issue_url']) if task['issue_url'] else 'null'}")
    front.append(_created_line(task))
    front.append(
        f"finished_at: {quoted(_time(task['finished_at'])) if task['finished_at'] else 'null'}"
    )
    front.append("---")
    title = " ".join(task["title"].split())
    parts = ["\n".join(front), f"# T-{task['number']} {title}"]
    body = (task["body"] or "").strip()
    if body:
        parts.append(body)
    if notes:
        parts.append("## Notes")
        for note in notes:
            who = note_author.words(note["author"])
            when = f"{_time(note['created_at'])}"
            if note["edited_at"]:
                when += f", edited {_time(note['edited_at'])}"
            parts.append(f"### {who}, {when}\n\n{note['text'].strip()}")
    return "\n\n".join(parts) + "\n"


def _time(value: str) -> str:
    return str(value)


def _created_line(task: dict[str, Any]) -> str:
    return f"created_at: {quoted(_time(task['created_at']))}"


def _is_export_of(path: Path, task: dict[str, Any]) -> bool:
    """Whether `path` is a regular file, not a symbolic link, that cdeck wrote for this Task: its
    marker has the number, and it was created when the Task was. A number is unique only within
    a Project, so the number alone does not tell two Projects' Tasks apart.
    """
    try:
        if not path.is_file() or path.is_symlink():
            return False
        with path.open(encoding="utf-8") as handle:
            head = [handle.readline().rstrip("\n") for _ in range(_MARKER_LOOKS)]
            marker = next((m for line in head if (m := _MARKER.match(line))), None)
            if marker is None or int(marker[1]) != task["number"]:
                return False
            created = _created_line(task)
            if created in head:
                return True
            for line in handle:  # the rest of the front matter
                if line.rstrip("\n") in (created, "---"):
                    return line.rstrip("\n") == created
    except (OSError, UnicodeDecodeError):
        return False
    return False


def write_task(folder: Path, task: dict[str, Any], text: str) -> tuple[str, str | None]:
    """Writes the Task's file. Returns ("written", None), or ("left alone", why) for a file in
    the way that cdeck did not write. An earlier export of the Task under another name, which
    is this Task's by `_is_export_of`, is replaced.
    """
    name = file_name(task)
    target = folder / name
    if os.path.lexists(target) and not _is_export_of(target, task):
        return "left alone", (
            f"{name} exists and was not written by cdeck, so it is left alone. "
            "Move it away or choose another folder."
        )
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".cdeck-export-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)  # replaces a link itself, never what it points to
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    prefix = f"T-{task['number']}-"
    for other in folder.iterdir():
        if (
            other.name != name
            and other.name.startswith(prefix)
            and other.name.endswith(".md")
            and _is_export_of(other, task)
        ):
            other.unlink()
    return "written", None
