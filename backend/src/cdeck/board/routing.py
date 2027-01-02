"""Routing (ADR-0061): an Assessment and a Project's Tracks give the Track.

A Project's Tracks are an ordered list of rules, and the first rule that matches a Task's
Assessment is its Track. The list always begins with the fixed rule `Kind is human -> human` and
ends in a catch-all, whose name and conditions can't change. This module also checks such a
list and finds the rules that can never match. It reads no database and no files: the caller
passes in the Kinds and Areas that exist.
"""

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from typing import Any

from cdeck.board.errors import InvalidInput
from cdeck.board.priority import DEFAULT, Priority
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
class RulePart:
    """One dimension a rule can name values of: its field on TrackRule and in the JSON, its label
    in a message, the Assessment's field it is matched against, how it matches, how its values
    sort, and the values that exist if they are fixed. `shared` is a part matching a Task that has
    any one of the values (an Assessment holds several); otherwise the Assessment holds one, and
    it must be among them.
    """

    name: str
    label: str
    assessed: str
    shared: bool = False
    sort_key: Callable[[str], Any] | None = None
    fixed: tuple[str, ...] | None = None

    def lets_through(self, values: frozenset[str], assessment: "Assessment") -> bool:
        held = getattr(assessment, self.assessed)
        return not values.isdisjoint(held) if self.shared else held in values


# The parts of a rule, in the order they are shown and checked.
PARTS = (
    RulePart("kinds", "Kind", "kind"),
    RulePart("efforts", "Effort", "effort", sort_key=EFFORTS.index, fixed=EFFORTS),
    RulePart("areas", "Area", "areas", shared=True),
)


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
    # Whether a Run approved by a Take on that sets the first Assessment goes on to begin this
    # Track's Workflow (ADR-0082). Never for `human`, which runs none. It is no condition.
    start_when_taken_on: bool = False
    # Whether a Run on a Task of this Track may merge without you, where the Project lets Runs do
    # so (ADR-0088). Never for `human`. It is no condition.
    merge_without_you: bool = False
    # The Priority of the Track's Tasks (ADR-0087), None where the list gives none, which is
    # Normal. Never given for the fixed first rule. It is no condition either.
    priority: str | None = None

    @property
    def is_catch_all(self) -> bool:
        return all(getattr(self, part.name) is None for part in PARTS)

    def matches(self, assessment: Assessment) -> bool:
        return all(
            (values := getattr(self, part.name)) is None or part.lets_through(values, assessment)
            for part in PARTS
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
        {"name": rule.name, "workflow": rule.workflow}
        # Written only when on, so that a list from before a switch keeps its `lists_version`.
        | ({"start_when_taken_on": True} if rule.start_when_taken_on else {})
        | ({"merge_without_you": True} if rule.merge_without_you else {})
        # As is a Priority that isn't Normal.
        | ({"priority": rule.priority} if rule.priority not in (None, DEFAULT) else {})
        | {
            part.name: None
            if getattr(rule, part.name) is None
            else sorted(getattr(rule, part.name), key=part.sort_key)
            for part in PARTS
        }
        for rule in tracks
    ]


def rules_from_json(items: list[dict[str, Any]]) -> list[TrackRule]:
    """The list a Project keeps, as rules."""
    return [
        TrackRule(
            name=item["name"],
            workflow=item.get("workflow") or "",
            start_when_taken_on=bool(item.get("start_when_taken_on"))
            and item.get("workflow") != HUMAN,
            merge_without_you=bool(item.get("merge_without_you")) and item.get("workflow") != HUMAN,
            priority=item.get("priority"),
            **{
                part.name: None if item.get(part.name) is None else frozenset(item[part.name])
                for part in PARTS
            },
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
            "removed, moved or changed, and has no Priority.",
        ).at("tracks", 0)
    last = tracks[-1]
    if last.name != CATCH_ALL_NAME or not last.is_catch_all:
        raise InvalidInput(
            "tracks_catch_all",
            f"The last Track is the catch-all, called {CATCH_ALL_NAME}, with no Kind, Effort "
            "or Area. It can't be removed, moved, renamed or given a condition.",
        ).at("tracks", len(tracks) - 1)
    seen: set[str] = set()
    known = {"kinds": set(kinds), "areas": set(areas)}
    for place, rule in enumerate(tracks[1:-1], start=1):
        try:
            _check_name(rule.name, seen)
            _check_rule(rule, known)
        except InvalidInput as refusal:
            raise refusal.at("tracks", place) from None
    for place, rule in enumerate(tracks[1:], start=1):
        try:
            _check_priority(rule)
        except InvalidInput as refusal:
            raise refusal.at("tracks", place) from None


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
        _part_contains(getattr(above, part.name), getattr(rule, part.name)) for part in PARTS
    )


def _part_contains(above: frozenset[str] | None, part: frozenset[str] | None) -> bool:
    """Whether every value the part lets through the part above lets through too."""
    return above is None or (part is not None and part <= above)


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


def _check_rule(rule: TrackRule, known: dict[str, set[str]]) -> None:
    """`known` is the values that exist, by part, for the parts whose values are not fixed."""
    if rule.is_catch_all:
        raise InvalidInput(
            "track_no_condition",
            f"The {rule.name} Track has no Kind, Effort or Area, so it would catch every Task "
            "and the Tracks below it never run. Only the last Track is the catch-all.",
        )
    for part in PARTS:
        values = getattr(rule, part.name)
        if values is None:
            continue
        if not values:
            raise InvalidInput(
                "track_part_empty", f"The {rule.name} Track names no {part.label}: leave it out."
            )
        unknown = sorted(_unknown(values, set(part.fixed or known[part.name])))
        if unknown:
            raise InvalidInput(
                "track_value_unknown",
                f"The {rule.name} Track names a {part.label} that doesn't exist: "
                f"{', '.join(unknown)}.",
            )


def _check_priority(rule: TrackRule) -> None:
    if rule.priority is not None and rule.priority not in list(Priority):
        raise InvalidInput(
            "track_priority_unknown",
            f"The {rule.name} Track has a Priority that doesn't exist: {rule.priority}. It is "
            f"one of {', '.join(Priority)}.",
        )


def _unknown(part: Iterable[str], known: set[str]) -> set[str]:
    return set(part) - known
