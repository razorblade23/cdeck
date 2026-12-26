"""What cdeck compares before and after an Agent step that changes files (ADR-0013): branches and
tags other than the Task's own branch, and Agent configuration nested below the top of the
step's directory. A snapshot is taken as the step starts and another when it has ended.
"""

import hashlib
import os
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

# What a step may never write at the top of its directory and is failed for writing deeper down.
CONFIGURATION_FILES = (".mcp.json",)
CONFIGURATION_DIRECTORIES = (".claude", ".codex", ".agents")


# The branches cdeck makes: for a Task's Worktree (`branch_name` in `board/worktrees.py`; a hyphen
# follows the number where git adds one or can't have the slash), and to keep a commit of a deleted
# Worktree (`RESCUE_PREFIX` in `git.py`), named after its directory. One made for another Task while
# a step runs is not the step's doing, so a new one is not a change.
WORKTREE_BRANCH = re.compile(r"refs/heads/(T-\d+([/-]|$)|cdeck/(T-)?\d+(-|$))")

HEADS = "refs/heads/"


class RefChange(TypedDict):
    ref: str  # as git names it, `refs/heads/...` or `refs/tags/...`
    old: str | None  # None: it did not exist
    new: str | None  # None: it is gone


def ref_changes(
    before: dict[str, str],
    after: dict[str, str],
    own_branch: str | None,
    tolerates: Callable[[str, str], bool] | None = None,
) -> list[RefChange]:
    """The refs that differ, by name, leaving out the Task's own branch, which a step is there to
    change. `tolerates(branch, old)` says whether a branch (by its short name) that moved from
    `old` to another commit is another Task's parallel work, which is no change (ADR-0035); it is
    asked only of a branch that exists both before and after.
    """
    own = f"{HEADS}{own_branch}" if own_branch else None
    return [
        {"ref": ref, "old": before.get(ref), "new": after.get(ref)}
        for ref in sorted(before.keys() | after.keys())
        if ref != own
        and before.get(ref) != after.get(ref)
        and not (ref not in before and WORKTREE_BRANCH.match(ref))
        and not (
            tolerates is not None
            and ref.startswith(HEADS)
            and ref in before
            and ref in after
            and tolerates(ref.removeprefix(HEADS), before[ref])
        )
    ]


def nested_configuration(
    top: Path, ignored: Collection[str] | None = None, tracked: Collection[str] = ()
) -> dict[str, str]:
    """A hash of each Agent configuration file below the top of the directory, by its path from
    there: `.mcp.json` and everything in a `.claude`, `.codex` or `.agents` folder, but none at the
    top itself (the sandbox keeps a step from writing there) and none inside `.git`.

    Given `ignored`, as git lists it (a folder's path ends in `/`), it does not walk into an
    ignored folder, unless the folder is named for configuration or holds a path in `tracked`.
    """
    skipped = _skipped_folders(ignored or (), tracked)
    found: dict[str, str] = {}
    for folder, names, files in os.walk(top):
        relative = Path(folder).relative_to(top)
        names[:] = [
            name for name in names if name != ".git" and not _is_skipped(relative / name, skipped)
        ]
        if not relative.parts or relative.parts[0] in CONFIGURATION_DIRECTORIES:
            continue  # the top, and the top's own configuration folders
        for name in files:
            path = (relative / name).as_posix()
            if is_configuration(path):
                found[path] = _hash(Path(folder) / name)
    return found


def is_configuration(path: str) -> bool:
    """Whether the path, from the top of a directory, is nested Agent configuration."""
    parts = Path(path).parts
    if len(parts) < 2 or parts[0] in CONFIGURATION_DIRECTORIES:
        return False
    return parts[-1] in CONFIGURATION_FILES or any(
        part in CONFIGURATION_DIRECTORIES for part in parts[:-1]
    )


def is_protected(path: str) -> bool:
    """Whether no Agent step may write the path, from the top of a directory: Agent configuration,
    at the top or nested (a Conflict in it is for the user to resolve, ADR-0038).
    """
    parts = Path(path).parts
    return bool(parts) and (
        parts[0] in CONFIGURATION_DIRECTORIES
        or parts == CONFIGURATION_FILES
        or is_configuration(path)
    )


def without_ignored(
    configuration: dict[str, str], ignored: Collection[str], tracked: Collection[str] = ()
) -> dict[str, str]:
    """The hashes left once what is in an ignored folder (as `nested_configuration` takes it) is
    left out.
    """
    skipped = _skipped_folders(ignored, tracked)
    return {
        path: hash_
        for path, hash_ in configuration.items()
        if not any(_is_skipped(parent, skipped) for parent in Path(path).parents)
    }


def _skipped_folders(ignored: Collection[str], tracked: Collection[str]) -> set[str]:
    """The ignored folders (as git lists them, without the `/`) that may be left out: not one
    that holds a tracked path, which stays checked though git ignores it now.
    """
    holding = {parent.as_posix() for path in tracked for parent in Path(path).parents}
    return {path.rstrip("/") for path in ignored if path.endswith("/")} - holding


def _is_skipped(folder: Path, skipped: set[str]) -> bool:
    """Being ignored never exempts a folder named for configuration, only one that holds it."""
    return folder.name not in CONFIGURATION_DIRECTORIES and folder.as_posix() in skipped


def configuration_changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """The paths that are new, changed or gone."""
    return sorted(
        path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
    )


@dataclass
class Findings:
    """What the checks after a step found."""

    refs: list[RefChange]
    configuration: list[str]
    unchecked: str | None = None  # why the checks could not be made, if they could not

    def reason(self) -> str | None:
        """The code of why the Step fails for what was found, or None if nothing was. Nested
        configuration outranks refs, so that only a Step that failed for refs alone is one the
        user may Accept.
        """
        if self.unchecked is not None:
            return "checks_unavailable"
        if self.configuration:
            return "nested_configuration_changed"
        return "refs_changed" if self.refs else None

    def note(self) -> str:
        """What was found, in words, for the reason the Step shows."""
        parts = []
        if self.unchecked is not None:
            parts.append(self.unchecked)
        if self.configuration:
            parts.append("Agent configuration changed: " + ", ".join(self.configuration) + ".")
        if self.refs:
            parts.append("; ".join(describe_ref_change(c) for c in self.refs) + ".")
        return " ".join(parts)


def describe_ref_change(change: RefChange) -> str:
    """One ref's change in words, with the commits shortened."""
    old, new = change["old"], change["new"]
    if old is None:
        return f"{change['ref']} was created at {_short(new)}"
    if new is None:
        return f"{change['ref']} was deleted (it was at {_short(old)})"
    return f"{change['ref']} moved from {_short(old)} to {_short(new)}"


def _short(commit: str | None) -> str:
    return (commit or "")[:8]


def _hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "unreadable"
