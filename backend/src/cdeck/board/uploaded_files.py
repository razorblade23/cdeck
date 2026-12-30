"""The rules for uploaded files: how large one can be and what it is named. One sent to a Session
is pasted as an image, which lasts as long as the Session, or as a file of the Task's. One attached
to a Task or to one of its Notes is always a file of the Task's, and the body or the Note names
its path.
"""

import contextlib
import hashlib
import os
import re

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import Note, Task, utcnow
from cdeck.board.notes import ensure_length, get_note_of
from cdeck.board.task_lookup import get_same_task, get_task, identity_of
from cdeck.db import database_file, lock_out_other_changes
from cdeck.session_host import SessionHost, SessionHostError

MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_STEM_CHARACTERS = 100  # of a file's name, its extension apart
MAX_EXTENSION_CHARACTERS = 20  # its dot included; a longer one is part of the stem
_UNSAFE_CHARACTER = re.compile(r"[^A-Za-z0-9._-]")
_FILE_LINE = re.compile(r"Attached file: `[^`]+`")  # as `_with_file` writes it
# For each type of image, the extensions that match it, the one cdeck gives first.
_PNG = (".png",)
_JPEG = (".jpg", ".jpeg")
_WEBP = (".webp",)
_EXTENSIONS = (*_PNG, *_JPEG, *_WEBP)


def scope_of(engine: Engine) -> str:
    """What the names of all this database's owners begin with. The files of every database are in
    one directory, where a cdeck with another one must leave them alone.
    """
    database = database_file(engine) or ""
    return hashlib.sha256(os.fsencode(database)).hexdigest()[:16]


def owner_of(task: Task, scope: str) -> str:
    """What names the Task's files. Unlike its id, no later Task has it."""
    return f"{scope}-{task.id}-{task.created_at:%Y%m%d%H%M%S%f}"


def paste_upload(
    host: SessionHost, task_id: int, owner: str, uploaded_name: str, content: bytes
) -> None:
    """Paste an uploaded file into the Task's live Session, refusing one that is too large. A PNG,
    JPEG or WebP is pasted as an image; which it is follows from the content alone. Anything else
    is saved for the Task, whose `owner_of` is `owner`.
    """
    ensure_size(len(content))
    extensions = _extensions_of(content)
    try:
        if extensions is None:
            host.paste_file(task_id, owner, _file_name(uploaded_name), content)
        else:
            host.paste_image(task_id, _image_name(uploaded_name, extensions), content)
    except SessionHostError as error:
        kind = "file" if extensions is None else "image"
        raise UpstreamFailure("paste_failed", f"Could not paste the {kind}: {error}") from error


def attach_to_task(
    engine: Engine,
    host: SessionHost,
    task_id: int,
    uploaded_name: str,
    content: bytes,
    note_id: int | None = None,
) -> None:
    """Save an uploaded file of any type for the Task, and name its path at the end of the Task's
    body, or with `note_id` at the end of that Note of the Task's. The Task needs no live Session.
    Refused for a Task in Done, and, without a Note, for one that is Linked.
    """
    ensure_size(len(content))
    with Session(engine) as db:
        task = get_task(db, task_id)
        _ensure_takes_files(db, task, note_id)
        owner, identity = owner_of(task, scope_of(engine)), identity_of(task)
    # With no transaction open, as writing a large file can take a while.
    try:
        path = host.save_file(owner, _file_name(uploaded_name), content)
    except SessionHostError as error:
        raise UpstreamFailure("file_not_saved", str(error)) from error
    try:
        with Session(engine) as db:
            lock_out_other_changes(db)  # the text must not change before this one is saved
            task = get_same_task(db, task_id, identity)
            # It may have been linked or finished meanwhile, or the Note deleted.
            note = _ensure_takes_files(db, task, note_id)
            if note is None:
                task.body = _with_file(task.body, path)
                task.updated_at = utcnow()
                db.add(task)
            else:
                text = _with_file(note.text, path)
                ensure_length(text)
                note.text = text  # not an edit of yours, so `edited_at` stays
                db.add(note)
            db.commit()
    except Exception:
        # Nothing would name the file. One that can't be removed goes with the Task's others.
        with contextlib.suppress(SessionHostError):
            host.discard_file(path)
        raise


def _ensure_takes_files(db: Session, task: Task, note_id: int | None) -> Note | None:
    """Refuse a Task, or the Note named, that takes no file. Gives the Note, if one is named."""
    note = None if note_id is None else get_note_of(db, task.id, note_id)
    # A Note is only in cdeck, so a Linked Task's takes files too.
    if note is None and task.issue_number is not None:
        raise RuleViolation(
            "task_linked",
            f"Issue #{task.issue_number} supplies this Task's body, so no file can be added to it.",
            issue_number=task.issue_number,
        )
    if task.column == "done":
        raise RuleViolation(
            "task_done", "This Task is in Done, where files aren't kept. Move it out of Done first."
        )
    return note


def _with_file(body: str | None, path: str) -> str:
    """The body, or a Note's text, with a paragraph of its own at the end for the file."""
    line = f"Attached file: `{path}`"
    if body is None or not body.strip():
        return line
    return body.rstrip("\r\n") + "\n\n" + line


def with_files_added_since(current: str | None, begun_from: str, new: str | None) -> str | None:
    """The new body of an edit that began from `begun_from`, with each line naming a file that was
    added to the `current` body since. One that the edit began with, and `new` no longer has, was
    removed by it and stays removed.
    """
    known = {*begun_from.splitlines(), *(new or "").splitlines()}
    for line in (current or "").splitlines():
        if line not in known and _FILE_LINE.fullmatch(line):
            new = _with_file(new, line.removeprefix("Attached file: `").removesuffix("`"))
    return new


def ensure_size(size: int) -> None:
    """Refuse a file of this many bytes if that is too many."""
    if size > MAX_FILE_BYTES:
        limit = MAX_FILE_BYTES // (1024 * 1024)
        raise InvalidInput("file_too_large", f"Files can be at most {limit} MB.")


def _extensions_of(content: bytes) -> tuple[str, ...] | None:
    """The extensions of the type of image the content begins as; None if it is not one that is
    pasted as an image.
    """
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return _PNG
    if content.startswith(b"\xff\xd8\xff"):
        return _JPEG
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return _WEBP
    return None


def _image_name(uploaded: str, extensions: tuple[str, ...]) -> str:
    """The name for the file of an image uploaded under this one: of ASCII letters, digits, `.`,
    `-` and `_` only, every other character having become `-`, and ending in an extension that
    matches the image's type.
    """
    stem, extension = os.path.splitext(_UNSAFE_CHARACTER.sub("-", uploaded))
    if extension.lower() not in extensions:
        # Another image type's extension is replaced; anything else is part of the name.
        if extension.lower() not in _EXTENSIONS:
            stem += extension
        extension = extensions[0]
    # No hidden file, nor a name that stands for a directory.
    stem = stem.lstrip(".")[:MAX_STEM_CHARACTERS] or "image"
    return stem + extension


def _file_name(uploaded: str) -> str:
    """The name for an ordinary file uploaded under this one: of the same characters as an
    image's, and keeping its extension.
    """
    # No hidden file, nor a name that stands for a directory.
    stem, extension = os.path.splitext(_UNSAFE_CHARACTER.sub("-", uploaded).lstrip("."))
    if len(extension) > MAX_EXTENSION_CHARACTERS:
        stem, extension = stem + extension, ""
    return (stem[:MAX_STEM_CHARACTERS] or "file") + extension
