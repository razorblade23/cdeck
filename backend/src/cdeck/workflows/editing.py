"""Changing Workflow files from the web (ADR-0022). What a file means is `files`' to say.

A file is looked up among those the directory lists, so that no path is ever built from an id
that was not checked.
"""

import contextlib
import hashlib
import os
import secrets
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.workflows import (
    files,
    name_splice,
    projects_splice,
    step_reads,
    step_sentences,
    trigger_switch,
    widening,
)
from cdeck.workflows.validation_context import ValidationContext

NOT_TEXT = "The file isn't UTF-8 text, so it can't be edited here."

# Held from looking at what a file holds until it has been changed, so that of two requests
# made at once the second sees what the first did.
_writing = threading.Lock()

# A copy of the file of the same name in `docs/workflows/`, kept the same by a test.
_TEMPLATES = Path(__file__).parent / "templates"
# The line of a template that names its Projects, which are not yours.
_TEMPLATE_PROJECTS = "\nprojects: [cdeck]\n"


@dataclass(frozen=True)
class Description:
    """What the check says of each Step of a text, by Step id."""

    sentences: dict[str, str]
    reads: dict[str, list[str]]
    used_by: dict[str, list[str]]


@dataclass(frozen=True)
class FileContent:
    """One Workflow file as an editor is given it."""

    id: str
    file_name: str
    name: str | None  # the `name:` the file has on disk, where it reads as a string
    version: str  # of the bytes on disk
    text: str | None  # with `\n` newlines; None where the file isn't UTF-8
    error: str | None  # what the listing says is wrong with the file
    unsaveable_reason: str | None  # why it can't be saved from the web, if it can't


def read(
    file_id: str,
    context: ValidationContext,
) -> FileContent:
    """The file with this id as it is now."""
    path = _listed(file_id)
    data = _bytes(path)
    text = _text_of(data)
    return FileContent(
        id=file_id,
        file_name=path.name,
        name=None if text is None else files.name_in(files.load(text)[0]),
        version=_version(data),
        text=text,
        error=files.read_path(path, context).error,
        unsaveable_reason=files.name_problem_of(file_id) or (NOT_TEXT if text is None else None),
    )


def validate(
    file_id: str,
    text: str,
    context: ValidationContext,
) -> files.WorkflowFile:
    """What the listing would make of the file were it saved with this text."""
    return files.check(file_id, _with_plain_newlines(text), context)


def describe(text: str) -> Description:
    """A plain sentence for each Step of the text, by Step id, and which Steps read which, whether
    or not it is valid.
    """
    document, problem = files.load(_with_plain_newlines(text))
    if problem is not None:
        return Description({}, {}, {})
    reading, used_by = step_reads.reads(document)
    return Description(step_sentences.sentences(document), reading, used_by)


def save(
    file_id: str,
    text: str,
    version: str,
    *,
    overwrite: bool,
    save_anyway: bool,
    confirm_widening: bool,
    context: ValidationContext,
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
            raise _file_changed()
        if _text_of(current) is None and not overwrite:
            raise InvalidInput("not_text", NOT_TEXT)
        error = validate(file_id, text, context).error
        if error is not None and not save_anyway:
            raise InvalidInput("invalid_workflow", "The Workflow is not valid.", error=error)
        if not confirm_widening:
            # Only a valid file says what is already allowed.
            on_disk = _text_of(current)
            before = None if on_disk is None else files.check(file_id, on_disk, context).document
            _refuse_widening(
                before, _with_plain_newlines(text), "The save widens a Grant or a Trigger."
            )
        if b"\r\n" in current:
            text = _with_plain_newlines(text).replace("\n", "\r\n")
        _write(path, text.encode("utf-8"))
        return read(file_id, context)


def create(
    file_id: str,
    projects: Sequence[str],
    *,
    template: str | None,
    confirm_widening: bool,
    context: ValidationContext,
    text: str | None = None,
    save_anyway: bool = False,
) -> FileContent:
    """Make a new file with a Workflow for these Projects: the minimal valid one, or that of the
    `template` named, or the `text` given, which is invalid only where told to `save_anyway`.
    Refused where it has a Grant or a Trigger, unless told to `confirm_widening`.
    """
    with _writing:
        path = _new_path(file_id, files.EXTENSIONS[0])
        given = text is not None
        if text is not None:
            text = _with_plain_newlines(text)
        else:
            text = _minimal(projects) if template is None else _from_template(template, projects)
        error = validate(file_id, text, context).error
        if error is not None and not (save_anyway and given):
            raise InvalidInput("invalid_workflow", error, error=error)
        if not confirm_widening:
            _refuse_widening(None, text, "The new file has a Grant or a Trigger.")
        _make(path, text.encode("utf-8"))
        return read(file_id, context)


def rename(
    file_id: str,
    new_id: str,
    version: str,
    context: ValidationContext,
) -> FileContent:
    """Give the file, which was read at `version`, a new name with the same extension, and so
    the Workflow a new id. A `name:` that was the old id becomes the new one; any other is kept.
    A symlink is renamed itself, its target left where it is and as written.
    """
    with _writing:
        path = _listed(file_id)
        current = _bytes(path)
        if _version(current) != version:
            raise _file_changed()
        new_path = _new_path(new_id, path.suffix)
        changed = None if path.is_symlink() else _with_name_carried_over(current, file_id, new_id)
        if changed is None:
            with _reporting_failure():
                # Not `rename`, which would write over a file made meanwhile outside cdeck.
                _link(path, new_path)
                path.unlink()
        else:
            # The new file is made in full before the old one goes, so that a failure loses
            # nothing.
            with _reporting_failure():
                mode = path.stat().st_mode & 0o7777
            _make(new_path, changed, mode)
            with _reporting_failure():
                path.unlink()
        return read(new_id, context)


def duplicate(
    file_id: str,
    new_id: str,
    context: ValidationContext,
    *,
    project: str | None = None,
    version: str | None = None,
    confirm_widening: bool = False,
) -> FileContent:
    """Copy the file as a new one with the same extension, its Trigger switched off so that the
    two don't clash, and its `name:`, if it has one, the new id so that the two are told apart.
    All else is as written; a `name:` that can't be changed in place is kept. With a `version`,
    refused where the file no longer has it.

    With a `project`, the copy's `projects:` holds only that one. Where the file on disk is not
    a valid Workflow naming it, everything the copy has counts as added, and is refused unless
    told to `confirm_widening`.
    """
    with _writing:
        path = _listed(file_id)
        data = _bytes(path)
        if version is not None and _version(data) != version:
            raise _file_changed()
        new_path = _new_path(new_id, path.suffix)
        if project is not None and project not in context.project_names:
            raise InvalidInput("unknown_project", f"There is no Project {project!r}.")
        # Decoded with its newlines as they are, which the copy keeps.
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise InvalidInput(
                "not_text", "The file isn't UTF-8 text, so it can't be duplicated."
            ) from error
        if (copy := trigger_switch.switched_off(text)) is None:
            raise InvalidInput(
                "trigger_not_switched_off",
                "The copy's Trigger can't be switched off without rewriting the file. Give the "
                "Trigger `enabled: false` in the file first.",
            )
        copy = name_splice.renamed(copy, None, new_id)
        if project is not None:
            try:
                copy = projects_splice.narrowed(copy, project)
            except projects_splice.NotNarrowed as error:
                raise InvalidInput("projects_not_changed", str(error)) from error
            if not confirm_widening:
                # Only a valid file says what a Project is already allowed.
                original = files.check(file_id, _with_plain_newlines(text), context).document
                if original is None or project not in original["projects"]:
                    _refuse_widening(
                        None,
                        _with_plain_newlines(copy),
                        "The copy gives a Grant or a Trigger to a new Project.",
                    )
        with _reporting_failure():
            mode = path.stat().st_mode & 0o7777
        _make(new_path, copy.encode("utf-8"), mode)
        return read(new_id, context)


def delete(file_id: str, version: str) -> None:
    """Remove the file, which was read at `version`. Of a symlink, only the link is removed."""
    with _writing:
        path = _listed(file_id)
        _check_unchanged(path, version)
        with _reporting_failure():
            path.unlink()


def _refuse_widening(before: Mapping[str, Any] | None, text: str, message: str) -> None:
    if changes := widening.widenings(before, text):
        raise RuleViolation("unconfirmed_widening", message, changes=changes)


def _with_name_carried_over(data: bytes, old_id: str, new_id: str) -> bytes | None:
    """The file's bytes with a `name:` that was the old id made the new one, or None where there
    is no such name to change.
    """
    try:
        text = data.decode("utf-8")  # with its newlines as they are, which are kept
    except UnicodeDecodeError:
        return None
    changed = name_splice.renamed(text, old_id, new_id)
    return None if changed == text else changed.encode("utf-8")


def _check_unchanged(path: Path, version: str) -> None:
    if _version(_bytes(path)) != version:
        raise _file_changed()


def _file_changed() -> RuleViolation:
    return RuleViolation("file_changed", "The file has changed on disk since it was read.")


def _write(path: Path, data: bytes) -> None:
    """Put the data in the file all at once, keeping its permissions. A symlink stays one, and
    its target is written.
    """
    with _reporting_failure():
        target = path.resolve(strict=True)
        # Beside the target, as only a file of the same file system can replace it at once.
        with _temporary(target.parent, data, target.stat().st_mode & 0o7777) as temporary:
            os.replace(temporary, target)


def _make(path: Path, data: bytes, mode: int | None = None) -> None:
    """Put a new file with the data at `path` all at once, never over what is there. Without a
    `mode` it gets the permissions any new file would.
    """
    with _reporting_failure():
        path.parent.mkdir(parents=True, exist_ok=True)
        with _temporary(path.parent, data, mode) as temporary:
            _link(temporary, path)


def _link(source: Path, path: Path) -> None:
    """Give the file at `source` (a symlink itself, not its target) the further name `path`,
    which, unlike a renaming, fails where something has that name.
    """
    try:
        os.link(source, path, follow_symlinks=False)
    except FileExistsError as error:
        raise _taken(path) from error


@contextlib.contextmanager
def _temporary(directory: Path, data: bytes, mode: int | None) -> Iterator[Path]:
    """A file in `directory` holding the data, named so that it is never listed, and gone
    afterwards unless it was moved.
    """
    temporary = directory / f".{secrets.token_hex(8)}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if mode is not None:
            temporary.chmod(mode)
        yield temporary
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)


@contextlib.contextmanager
def _reporting_failure() -> Iterator[None]:
    try:
        yield
    except OSError as error:
        raise RuleViolation("write_failed", f"The file can't be written: {error}") from error


def _new_path(file_id: str, extension: str) -> Path:
    """Where a file with this id would be made, refusing a name that isn't allowed or is taken by
    either extension, so that nothing is overwritten or shadowed.
    """
    if files.name_problem_of(file_id) is not None:
        raise InvalidInput("unusable_name", f"That name isn't allowed: {files.NAME_RULE}")
    directory = files.workflows_directory()
    for taken in files.EXTENSIONS:
        # `lexists`, as a symlink to nothing holds its name too.
        if os.path.lexists(directory / f"{file_id}{taken}"):
            raise _taken(directory / f"{file_id}{taken}")
    return directory / f"{file_id}{extension}"


def _taken(path: Path) -> RuleViolation:
    return RuleViolation("name_taken", f"There is already a file {path.name}.")


def _minimal(projects: Sequence[str]) -> str:
    """The text of the smallest Workflow that does no harm, for these Projects."""
    return (
        f"version: 1\n{_projects_line(projects)}"
        "steps:\n  - id: notify\n    type: notify\n    message: Done.\n"
    )


def _from_template(template: str, projects: Sequence[str]) -> str:
    """The template's text as written, but for the Projects it names."""
    text = (_TEMPLATES / f"{template}.yaml").read_text(encoding="utf-8")
    return text.replace(_TEMPLATE_PROJECTS, f"\n{_projects_line(projects)}")


def _projects_line(projects: Sequence[str]) -> str:
    # Written by PyYAML, which quotes whatever would not be read back as the same text.
    names = yaml.safe_dump(
        list(projects), default_flow_style=True, allow_unicode=True, width=float("inf")
    )
    return f"projects: {names}"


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
        raise no_such_file(file_id)
    return path


def no_such_file(file_id: str) -> NotFound:
    """The refusal for an id that is not listed, which a file hidden from an Agent gets too."""
    return NotFound("no_workflow_file", f"There is no Workflow file {file_id!r}.")


def _bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise RuleViolation("unreadable_file", f"The file can't be read: {error}") from error


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
