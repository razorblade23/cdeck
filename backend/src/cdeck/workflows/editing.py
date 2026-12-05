"""Changing Workflow files from the web (ADR-0022). What a file means is `files`' to say.

A file is looked up among those the directory lists, so that no path is ever built from an id
that was not checked.
"""

import contextlib
import hashlib
import os
import tempfile
import threading
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.workflows import files, widening
from cdeck.workflows.read_paths import ReadPathPolicy

NOT_TEXT = "The file isn't UTF-8 text, so it can't be edited here."

# Held from looking at what a file holds until it has been changed, so that of two requests
# made at once the second sees what the first did.
_writing = threading.Lock()


@dataclass(frozen=True)
class FileContent:
    """One Workflow file as an editor is given it."""

    id: str
    file_name: str
    version: str  # of the bytes on disk
    text: str | None  # with `\n` newlines; None where the file isn't UTF-8
    error: str | None  # what the listing says is wrong with the file
    unsaveable_reason: str | None  # why it can't be saved from the web, if it can't


def read(file_id: str, project_names: Collection[str], read_paths: ReadPathPolicy) -> FileContent:
    """The file with this id as it is now."""
    path = _listed(file_id)
    data = _bytes(path)
    text = _text_of(data)
    return FileContent(
        id=file_id,
        file_name=path.name,
        version=_version(data),
        text=text,
        error=files.read_path(path, project_names, read_paths).error,
        unsaveable_reason=files.name_problem_of(file_id) or (NOT_TEXT if text is None else None),
    )


def validate(
    file_id: str, text: str, project_names: Collection[str], read_paths: ReadPathPolicy
) -> files.WorkflowFile:
    """What the listing would make of the file were it saved with this text."""
    return files.check(file_id, _with_plain_newlines(text), project_names, read_paths)


def save(
    file_id: str,
    text: str,
    version: str,
    *,
    overwrite: bool,
    save_anyway: bool,
    confirm_widening: bool,
    project_names: Collection[str],
    read_paths: ReadPathPolicy,
) -> FileContent:
    """Write the text to the file with this id, which was read at `version`.

    Refused where the file has changed since, unless told to `overwrite` it, and where the text
    is not a valid Workflow, unless told to `save_anyway`. Refused too where it widens a Grant
    or a Trigger of the file on disk, unless told to `confirm_widening`. A file that uses CRLF
    keeps it.
    """
    with _writing:
        path = _listed(file_id)
        if (problem := files.name_problem_of(file_id)) is not None:
            raise InvalidInput("unusable_name", problem)
        current = _bytes(path)
        if _version(current) != version and not overwrite:
            raise RuleViolation("file_changed", "The file has changed on disk since it was read.")
        if _text_of(current) is None and not overwrite:
            raise InvalidInput("not_text", NOT_TEXT)
        error = validate(file_id, text, project_names, read_paths).error
        if error is not None and not save_anyway:
            raise InvalidInput("invalid_workflow", "The Workflow is not valid.", error=error)
        if not confirm_widening:
            # Only a valid file says what is already allowed.
            on_disk = _text_of(current)
            before = (
                None
                if on_disk is None
                else files.check(file_id, on_disk, project_names, read_paths).document
            )
            if changes := widening.widenings(before, _with_plain_newlines(text)):
                raise RuleViolation(
                    "unconfirmed_widening",
                    "The save widens a Grant or a Trigger.",
                    changes=changes,
                )
        if b"\r\n" in current:
            text = _with_plain_newlines(text).replace("\n", "\r\n")
        _write(path, text.encode("utf-8"))
        return read(file_id, project_names, read_paths)


def _write(path: Path, data: bytes) -> None:
    """Put the data in the file all at once, keeping its permissions. A symlink stays one, and
    its target is written.
    """
    try:
        target = path.resolve(strict=True)
        # Beside the target, as only a file of the same file system can replace it at once, and
        # named so that it is never listed.
        descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=".", suffix=".tmp")
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            temporary.chmod(target.stat().st_mode & 0o7777)
            os.replace(temporary, target)
        finally:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
    except OSError as error:
        raise RuleViolation("write_failed", f"The file can't be written: {error}") from error


def _text_of(data: bytes) -> str | None:
    """The file's text as the listing reads it, or None where it isn't UTF-8."""
    try:
        return _with_plain_newlines(data.decode("utf-8"))
    except UnicodeDecodeError:
        return None


def _with_plain_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _listed(file_id: str) -> Path:
    path = files.listed_paths().get(file_id)
    if path is None:
        raise NotFound("no_workflow_file", f"There is no Workflow file {file_id!r}.")
    return path


def _bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise RuleViolation("unreadable_file", f"The file can't be read: {error}") from error


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
