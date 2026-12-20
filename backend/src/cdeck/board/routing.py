"""Routing (ADR-0061): an Assessment and a Project's Tracks give the Track.

A Project's Tracks are an ordered list of rules, and the first rule that matches a Task's
Assessment is its Track. The list always begins with the fixed rule `Kind is human -> human` and
ends in a catch-all, and only the catch-all's Workflow can change. This module also checks such a
list and finds the rules that can never match. It reads no database and no files: the caller
passes in the Kinds and Areas that exist.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any

from cdeck.board.errors import InvalidInput
from cdeck.board.tracks import MAX_NAME, NAME, RESERVED_NAMES

EFFORTS = ("trivial", "small", "large")  # the Effort order, smallest first
HUMAN = "human"  # the Kind, the Track and the Workflow of the fixed rule
CATCH_ALL_NAME = "default"


@dataclass(frozen=True)
class Assessment:
    kind: str
    effort: str
    areas: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TrackRule:
    """One Track of a Project. A part left as None matches anything; `areas` matches a Task that
    has any one of them. `workflow` is a Workflow file id, or `human`.
    """

    name: str
    workflow: str
    kinds: frozenset[str] | None = None
    efforts: frozenset[str] | None = None
    areas: frozenset[str] | None = None

    @property
    def is_catch_all(self) -> bool:
        return self.kinds is None and self.efforts is None and self.areas is None

    def matches(self, assessment: Assessment) -> bool:
        return (
            (self.kinds is None or assessment.kind in self.kinds)
            and (self.efforts is None or assessment.effort in self.efforts)
            and (self.areas is None or not self.areas.isdisjoint(assessment.areas))
        )


@dataclass(frozen=True)
class Routed:
    """The Track a Task has, and the place (index) of the rule that matched."""

    track: TrackRule
    place: int


@dataclass(frozen=True)
class NeverMatches:
    """The rule at `place` can never match: the rule at `caught_by`, above it, matches all it
    would. A warning, for the API to pass on.
    """

    place: int
    caught_by: int


FIXED_FIRST = TrackRule(name=HUMAN, workflow=HUMAN, kinds=frozenset({HUMAN}))


def new_project_tracks() -> list[TrackRule]:
    """A new Project's Tracks: the fixed rule, and a catch-all that sends the rest to `human`."""
    return [FIXED_FIRST, TrackRule(name=CATCH_ALL_NAME, workflow=HUMAN)]


def rules_to_json(tracks: list[TrackRule]) -> list[dict[str, Any]]:
    """The list as a Project keeps it: a part left out is null."""
    return [
        {
            "name": rule.name,
            "workflow": rule.workflow,
            "kinds": None if rule.kinds is None else sorted(rule.kinds),
            "efforts": None if rule.efforts is None else sorted(rule.efforts, key=EFFORTS.index),
            "areas": None if rule.areas is None else sorted(rule.areas),
        }
        for rule in tracks
    ]


def rules_from_json(items: list[dict[str, Any]]) -> list[TrackRule]:
    """The list a Project keeps, as rules."""

    def part(value: Any) -> frozenset[str] | None:
        return None if value is None else frozenset(value)

    return [
        TrackRule(
            name=item["name"],
            workflow=item.get("workflow") or "",
            kinds=part(item.get("kinds")),
            efforts=part(item.get("efforts")),
            areas=part(item.get("areas")),
        )
        for item in items
    ]


def route(assessment: Assessment, tracks: list[TrackRule]) -> Routed:
    """The first Track in list order that matches. A valid list ends in a catch-all, so one does.
    Raises ValueError for a list with none that matches.
    """
    for place, rule in enumerate(tracks):
        if rule.matches(assessment):
            return Routed(rule, place)
    raise ValueError("No Track matches the Assessment: the list has no catch-all.")


def validate_tracks(
    tracks: list[TrackRule], kinds: Collection[str], areas: Collection[str]
) -> None:
    """Raises InvalidInput, with the reason, for a list that can't be a Project's Tracks. `kinds`
    and `areas` are those that exist.
    """
    if len(tracks) < 2 or tracks[0] != FIXED_FIRST:
        raise InvalidInput(
            "tracks_first_rule",
            "The first Track is fixed: Kind is human, then the human Track. It can't be "
            "removed, moved or changed.",
        )
    last = tracks[-1]
    if last.name != CATCH_ALL_NAME or not last.is_catch_all or not _workflow(last):
        raise InvalidInput(
            "tracks_catch_all",
            f"The last Track is the catch-all, called {CATCH_ALL_NAME}, with no Kind, Effort "
            "or Area. It can't be removed, moved or given a condition, and only its Workflow "
            "can change.",
        )
    seen: set[str] = set()
    for rule in tracks[1:-1]:
        _check_name(rule.name, seen)
        _check_rule(rule, set(kinds), set(areas))


def never_matches(tracks: list[TrackRule]) -> list[NeverMatches]:
    """Each rule that a rule above it already catches, with the place of that rule: every
    Assessment it would match matches the one above, part by part. The fixed rule and the
    catch-all are never reported. For a list that is valid, or not.
    """
    found = []
    for place in range(1, len(tracks) - 1):
        for above in range(place):
            if _contains(tracks[above], tracks[place]):
                found.append(NeverMatches(place, above))
                break
    return found


def _contains(above: TrackRule, rule: TrackRule) -> bool:
    return all(
        _part_contains(a, b)
        for a, b in (
            (above.kinds, rule.kinds),
            (above.efforts, rule.efforts),
            (above.areas, rule.areas),
        )
    )


def _part_contains(above: frozenset[str] | None, part: frozenset[str] | None) -> bool:
    """Whether every value the part lets through the part above lets through too."""
    return above is None or (part is not None and part <= above)


def _workflow(rule: TrackRule) -> bool:
    return bool(rule.workflow.strip())


def _check_name(name: str, seen: set[str]) -> None:
    if not NAME.fullmatch(name) or len(name) > MAX_NAME or name in RESERVED_NAMES:
        reserved = " or ".join(sorted(RESERVED_NAMES))
        raise InvalidInput(
            "track_name_invalid",
            f"A Track's name has lowercase letters, digits and hyphens, starts with a letter "
            f"and has at most {MAX_NAME} characters, and isn't {reserved}.",
        )
    if name in (HUMAN, CATCH_ALL_NAME) or name in seen:
        raise InvalidInput("track_name_taken", f"There is a Track called {name} already.")
    seen.add(name)


def _check_rule(rule: TrackRule, kinds: set[str], areas: set[str]) -> None:
    if not _workflow(rule):
        raise InvalidInput("track_workflow_missing", f"Pick a Workflow for the {rule.name} Track.")
    if rule.is_catch_all:
        raise InvalidInput(
            "track_no_condition",
            f"The {rule.name} Track has no Kind, Effort or Area, so it would catch every Task "
            "and the Tracks below it never run. Only the last Track is the catch-all.",
        )
    for label, part, known in (
        ("Kind", rule.kinds, kinds),
        ("Effort", rule.efforts, set(EFFORTS)),
        ("Area", rule.areas, areas),
    ):
        if part is None:
            continue
        if not part:
            raise InvalidInput(
                "track_part_empty", f"The {rule.name} Track names no {label}: leave it out."
            )
        unknown = sorted(_unknown(part, known))
        if unknown:
            raise InvalidInput(
                "track_value_unknown",
                f"The {rule.name} Track names a {label} that doesn't exist: {', '.join(unknown)}.",
            )


def _unknown(part: Iterable[str], known: set[str]) -> set[str]:
    return set(part) - known
