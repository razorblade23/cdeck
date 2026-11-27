"""The rules for images pasted into a Session: which are accepted, and what their files are
named.
"""

import os
import re

from cdeck.board.errors import InvalidInput, UpstreamFailure
from cdeck.session_host import SessionHost, SessionHostError

MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_STEM_CHARACTERS = 100  # of a file's name, its extension apart
_UNSAFE_CHARACTER = re.compile(r"[^A-Za-z0-9._-]")
# For each accepted type of image, the extensions that match it, the one cdeck gives first.
_PNG = (".png",)
_JPEG = (".jpg", ".jpeg")
_WEBP = (".webp",)
_EXTENSIONS = (*_PNG, *_JPEG, *_WEBP)


def paste_image(host: SessionHost, task_id: int, uploaded_name: str, content: bytes) -> None:
    """Paste an image into the Task's live Session, refusing what is too large or not a PNG, JPEG
    or WebP. Which of those it is follows from the content alone.
    """
    ensure_size(len(content))
    extensions = _extensions_of(content)
    if extensions is None:
        raise InvalidInput("image_type", "Only PNG, JPEG and WebP images can be pasted.")
    try:
        host.paste_image(task_id, _file_name(uploaded_name, extensions), content)
    except SessionHostError as error:
        raise UpstreamFailure("paste_failed", f"Could not paste the image: {error}") from error


def ensure_size(size: int) -> None:
    """Refuse an image of this many bytes if that is too many."""
    if size > MAX_IMAGE_BYTES:
        limit = MAX_IMAGE_BYTES // (1024 * 1024)
        raise InvalidInput("image_too_large", f"Images can be at most {limit} MB.")


def _extensions_of(content: bytes) -> tuple[str, ...] | None:
    """The extensions of the type of image the content begins as; None if that is not an
    accepted type.
    """
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return _PNG
    if content.startswith(b"\xff\xd8\xff"):
        return _JPEG
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return _WEBP
    return None


def _file_name(uploaded: str, extensions: tuple[str, ...]) -> str:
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
