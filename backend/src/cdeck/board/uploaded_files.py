"""The rules for files uploaded into a Session: how large one can be, what its file is named,
and whether it is pasted as an image, which lasts as long as the Session, or as a file of the
Task's.
"""

import hashlib
import os
import re

from sqlalchemy import Engine

from cdeck.board.errors import InvalidInput, UpstreamFailure
from cdeck.board.models import Task
from cdeck.db import database_file
from cdeck.session_host import SessionHost, SessionHostError

MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_STEM_CHARACTERS = 100  # of a file's name, its extension apart
MAX_EXTENSION_CHARACTERS = 20  # its dot included; a longer one is part of the stem
_UNSAFE_CHARACTER = re.compile(r"[^A-Za-z0-9._-]")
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
