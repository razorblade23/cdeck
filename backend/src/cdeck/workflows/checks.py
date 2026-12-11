"""What cdeck compares before and after an Agent step that changes files (ADR-0013): branches and
tags other than the Task's own branch, and Agent configuration nested below the top of the
step's directory. A snapshot is taken as the step starts and another when it has ended.
"""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

# What a step may never write at the top of its directory and is failed for writing deeper down.
CONFIGURATION_FILES = (".mcp.json",)
CONFIGURATION_DIRECTORIES = (".claude", ".codex", ".agents")


# The branch cdeck makes for a Task's Worktree (`branch_name` in `board/worktrees.py`). One made
# for another Task while a step runs is not the step's doing, so a new one is not a change.
WORKTREE_BRANCH = re.compile(r"refs/heads/cdeck/\d+-")


class RefChange(TypedDict):
    ref: str  # as git names it, `refs/heads/...` or `refs/tags/...`
    old: str | None  # None: it did not exist
    new: str | None  # None: it is gone


def ref_changes(
    before: dict[str, str], after: dict[str, str], own_branch: str | None
) -> list[RefChange]:
    """The refs that differ, by name, leaving out the Task's own branch, which a step is there to
    change.
    """
    own = f"refs/heads/{own_branch}" if own_branch else None
    return [
        {"ref": ref, "old": before.get(ref), "new": after.get(ref)}
        for ref in sorted(before.keys() | after.keys())
        if ref != own
        and before.get(ref) != after.get(ref)
        and not (ref not in before and WORKTREE_BRANCH.match(ref))
    ]


def nested_configuration(top: Path) -> dict[str, str]:
    """A hash of each Agent configuration file below the top of the directory, by its path from
    there: `.mcp.json` and everything in a `.claude`, `.codex` or `.agents` folder, but none at the
    top itself (the sandbox keeps a step from writing there) and none inside `.git`.
    """
    found: dict[str, str] = {}
    for folder, names, files in os.walk(top):
        names[:] = [name for name in names if name != ".git"]
        relative = Path(folder).relative_to(top)
        if not relative.parts or relative.parts[0] in CONFIGURATION_DIRECTORIES:
            continue  # the top, and the top's own configuration folders
        in_configuration_folder = any(part in CONFIGURATION_DIRECTORIES for part in relative.parts)
        for name in files:
            if in_configuration_folder or name in CONFIGURATION_FILES:
                found[(relative / name).as_posix()] = _hash(Path(folder) / name)
    return found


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
