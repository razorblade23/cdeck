"""The records a Combine step keeps of itself (ADR-0038, ADR-0029): `Step.combining` and the
`Attempt.merging` of an Attempt at its Conflict.

Both are JSON in the database. This module is the only place that knows their keys: it reads them
into frozen dataclasses (`Combining`, `CombineMerge`) and writes them back, with the same keys and
value types as ever, so that what was stored before still loads and nothing is migrated. A key that
older records lack has the default that reading it with `.get()` gave. Everything else reads and
writes through `combining_of`, `set_combining`, `merge_of` and `set_merge`.

The entries inside (`entry`, `combined`, `left_out`, `resolved`, a `resolution`) stay dicts: their
shape belongs to `resolving` and `combining`. This module imports nothing of the workflows but the
models, so that every Combine module can build on it.
"""

from dataclasses import asdict, dataclass, field
from typing import Any

from cdeck.git import OpenConflict
from cdeck.workflows.models import MERGE_STEP_TYPE, RESOLVE_STEP_TYPE, Attempt, Step

COMBINE_TYPE = "combine"
BLOCKERS_TYPE = "blockers"

# The steps that merge: a Combine step and a Task's blockers step.
MERGING_STEP_TYPES = (COMBINE_TYPE, BLOCKERS_TYPE)
# The Step types that are no merging step and yet resolve a Conflict with the default branch in
# rounds (ADR-0068): a Merge step, and the one Step of the Run you ask to resolve it.
ROUNDS_STEP_TYPES = (MERGE_STEP_TYPE, RESOLVE_STEP_TYPE)


@dataclass(frozen=True)
class Combining:
    """Where a Combine step (or a Child Run's blockers step) has got to, as it is saved after each
    merge: the branch and its Worktree, where the step `start`ed and the `floor` of the user's
    commits above it, where cdeck `left_at` the branch, and what is `merges` left to do. Update
    with `dataclasses.replace`.
    """

    branch: str
    worktree: str
    start: str  # the commit the branch was at before the step
    left_at: str | None  # where cdeck left the branch; None where that could not be read
    merges: list[dict[str, Any]]  # each: `commit`, `child_branch`, `entry`
    combined: list[dict[str, Any]]
    left_out: list[dict[str, Any]]
    waits: bool  # waits for a place under the cap, to start an Attempt
    open: bool  # a merge is open in the Worktree, for an Agent to resolve
    resolved: list[dict[str, Any]]  # the Resolutions the branch holds
    seen: list[str]  # the merge commits that a Gate has shown
    floor: str | None = None  # the last commit of the user's on the branch since the step began
    asked: bool = False  # an Attempt asked, and the branch is as just before its merge
    unmerging: bool = False  # cdeck is undoing the merge of an Attempt that asked
    doing: str | None = None  # the commit being merged, from asking git to recording the result
    rebuild: str | None = None  # an Accept is putting back what the Agent resolved, at this commit
    # `open`, with no Agent at work that may move the branch: it is to be at `left_at`.
    pinned: bool = False
    clean: str | None = None  # a commit of the default branch whose merge met no Conflict after all
    # A tree of the Worktree's files as cdeck left them, while a Verify round waits for a place
    # and so nothing of cdeck's runs there. What differs from it is the user's.
    left_files: str | None = None

    @classmethod
    def from_stored(cls, stored: dict[str, Any] | None) -> "Combining | None":
        if stored is None:
            return None
        return cls(
            branch=stored["branch"],
            worktree=stored["worktree"],
            start=stored["start"],
            left_at=stored["left_at"],
            merges=stored["merges"],
            combined=stored["combined"],
            left_out=stored["left_out"],
            waits=stored["waits"],
            open=stored["open"],
            resolved=stored["resolved"],
            seen=stored["seen"],
            floor=stored.get("floor"),
            asked=stored.get("asked", False),
            unmerging=stored.get("unmerging", False),
            doing=stored.get("doing"),
            rebuild=stored.get("rebuild"),
            pinned=stored.get("pinned", False),
            clean=stored.get("clean"),
            left_files=stored.get("left_files"),
        )

    def to_stored(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "worktree": self.worktree,
            "start": self.start,
            "floor": self.floor,
            "left_at": self.left_at,
            "asked": self.asked,
            "unmerging": self.unmerging,
            "waits": self.waits,
            "open": self.open,
            "doing": self.doing,
            "rebuild": self.rebuild,
            "merges": list(self.merges),
            "combined": list(self.combined),
            "left_out": list(self.left_out),
            "resolved": list(self.resolved),
            "seen": list(self.seen),
            **({"pinned": True} if self.pinned else {}),
            **({"clean": self.clean} if self.clean is not None else {}),
            **({"left_files": self.left_files} if self.left_files is not None else {}),
        }

    @property
    def put_back_target(self) -> str:
        """The commit the branch is put back at: the last commit of the user's on it since the step
        began, if there is one, so that nothing of theirs is lost, else where the step began.
        """
        return self.floor or self.start


@dataclass(frozen=True)
class Kept:
    """What an Attempt that failed only because other refs changed keeps for Accept: the step's
    record as it is to be then (`at`), the `note` on what had changed, and either the `resolution`
    the Attempt made or the `questions` it asked.
    """

    at: Combining
    note: str
    resolution: dict[str, Any] | None = None
    questions: str | None = None

    @classmethod
    def from_stored(cls, stored: dict[str, Any]) -> "Kept":
        at = Combining.from_stored(stored["at"])
        assert at is not None
        return cls(at, stored["note"], stored.get("resolution"), stored.get("questions"))

    def to_stored(self) -> dict[str, Any]:
        kept: dict[str, Any] = {"at": self.at.to_stored()}
        if self.resolution is not None:
            kept["resolution"] = self.resolution
        if self.questions is not None:
            kept["questions"] = self.questions
        return {**kept, "note": self.note}


@dataclass(frozen=True)
class CombineMerge:
    """The merge an Attempt of a Combine step is for: `child_branch` merged onto `branch`, the
    Conflict it met, and the Child Tasks (`onto`, `merged`) on each side. Once the Attempt has
    resolved it, the `resolution`; where it failed only because other refs changed, what it
    `kept`. An Attempt begun before cdeck noted the Child Tasks has none.
    """

    branch: str
    child_branch: str
    entry: dict[str, Any]
    conflict: OpenConflict
    onto: list[dict[str, Any]] = field(default_factory=list)
    merged: list[dict[str, Any]] = field(default_factory=list)
    resolution: dict[str, Any] | None = None
    kept: Kept | None = None

    @classmethod
    def from_stored(cls, stored: dict[str, Any] | None) -> "CombineMerge | None":
        """None for no record, and for one of an Attempt of a Merge step, which has no merge."""
        if stored is None or "child_branch" not in stored:
            return None
        return cls(
            branch=stored["branch"],
            child_branch=stored["child_branch"],
            entry=stored["entry"],
            conflict=OpenConflict(**stored["conflict"]),
            onto=stored.get("onto", []),
            merged=stored.get("merged", []),
            resolution=stored.get("resolution"),
            kept=Kept.from_stored(stored["kept"]) if "kept" in stored else None,
        )

    def to_stored(self) -> dict[str, Any]:
        stored: dict[str, Any] = {
            "branch": self.branch,
            "child_branch": self.child_branch,
            "entry": self.entry,
            "conflict": asdict(self.conflict),
            "onto": list(self.onto),
            "merged": list(self.merged),
        }
        if self.resolution is not None:
            stored["resolution"] = self.resolution
        if self.kept is not None:
            stored["kept"] = self.kept.to_stored()
        return stored


def fix_merging(round: int, checks: Any) -> dict[str, Any]:
    """The `merging` of an Attempt of a Merge step that fixes failed checks (ADR-0048). It has no
    merge, so `merge_of` gives None for it, and nothing reads what it holds.
    """
    return {"fix": {"round": round, "checks": checks}}


def is_fix_attempt(attempt: Attempt) -> bool:
    """Whether the Attempt is one that fixes failed checks (`fix_merging`)."""
    return "fix" in (attempt.merging or {})


def stored_merging(merging: "CombineMerge | dict[str, Any] | None") -> dict[str, Any] | None:
    """What a new Attempt stores as its `merging`: that of a Combine step, or of a Merge step."""
    return merging.to_stored() if isinstance(merging, CombineMerge) else merging


def combining_of(step: Step) -> Combining | None:
    return Combining.from_stored(step.combining)


def set_combining(step: Step, combining: Combining | None) -> None:
    step.combining = None if combining is None else combining.to_stored()


def merge_of(attempt: Attempt) -> CombineMerge | None:
    return CombineMerge.from_stored(attempt.merging)


def set_merge(attempt: Attempt, merge: CombineMerge | None) -> None:
    attempt.merging = None if merge is None else merge.to_stored()


def resolution_of(attempt: Attempt) -> dict[str, Any] | None:
    """The Resolution the Attempt made of its Conflict, if it did."""
    merge = merge_of(attempt)
    return merge.resolution if merge is not None else None
