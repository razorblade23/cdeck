"""The lines by which a Task's body and a Note's text name their attached files."""

import re

_FILE_LINE = re.compile(r"Attached file: `([^`]+)`")  # as `with_file` writes it


def with_file(body: str | None, path: str) -> str:
    """The body, or a Note's text, with a paragraph of its own at the end for the file."""
    line = f"Attached file: `{path}`"
    if body is None or not body.strip():
        return line
    return body.rstrip("\r\n") + "\n\n" + line


def with_files_added_since(current: str | None, begun_from: str, new: str | None) -> str | None:
    """The new body, or Note's text, of an edit that began from `begun_from`, with each line naming
    a file that was added to the `current` one since. One that the edit began with, and `new` no
    longer has, was removed by it and stays removed.
    """
    known = {*begun_from.splitlines(), *(new or "").splitlines()}
    for line in (current or "").splitlines():
        if line not in known and (added := _FILE_LINE.fullmatch(line)):
            new = with_file(new, added[1])
    return new
