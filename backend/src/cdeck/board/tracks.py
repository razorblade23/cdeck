"""The Tracks (ADR-0026, ADR-0043): one list for all Projects, kept in cdeck's settings. Four are
built in, `trivial < small < large` in the size order and `human` apart, and only their
descriptions can be changed. You may add more, each with a name, a description and a place: in
the size order, or apart from it.

The list is one AppSetting, read as a whole, as every Track change and every check of a Workflow
file reads all of it. Without the setting it is the four built-in Tracks as shipped.
"""

import json
import re
from dataclasses import asdict, dataclass

from sqlmodel import Session, col, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import AppSetting, Project, Task, utcnow
from cdeck.db import lock_out_other_changes

TRACKS_KEY = "tracks"  # its key among the AppSettings
BUILT_IN = ("trivial", "small", "large", "human")
# What each built-in Track is for until you write your own description.
DEFAULT_DESCRIPTIONS = {
    "trivial": "A typo or one-line fix an Agent can just do.",
    "small": "A change that needs a short brief first, then an Agent.",
    "large": "A Task too big for one step, which is broken down first.",
    "human": "Work for you, not an Agent.",
}
# A name: lowercase letters, digits and hyphens, starting with a letter.
NAME = re.compile(r"[a-z][a-z0-9-]*")
MAX_NAME = 24
MAX_DESCRIPTION = 300
# `triage` is a Project's pick of its own, and `untriaged` is what a Task without a Track shows.
RESERVED_NAMES = frozenset({"triage", "untriaged"})
MAX_NAMED = 3  # how many Tasks or Runs a refused removal names


@dataclass(frozen=True)
class TrackEntry:
    name: str
    description: str
    in_order: bool  # in the size order, or apart from it

    @property
    def built_in(self) -> bool:
        return self.name in BUILT_IN


_DEFAULT = [
    TrackEntry("trivial", DEFAULT_DESCRIPTIONS["trivial"], True),
    TrackEntry("small", DEFAULT_DESCRIPTIONS["small"], True),
    TrackEntry("large", DEFAULT_DESCRIPTIONS["large"], True),
    TrackEntry("human", DEFAULT_DESCRIPTIONS["human"], False),
]


def list_tracks(session: Session) -> list[TrackEntry]:
    """Every Track, in the order shown: the size order, smallest first, then those apart from
    it, with `human` last.
    """
    setting = session.get(AppSetting, TRACKS_KEY)
    if setting is None or not setting.value:
        return list(_DEFAULT)
    found = []
    for item in json.loads(setting.value):
        description = item.get("description") or DEFAULT_DESCRIPTIONS.get(item["name"], "")
        found.append(TrackEntry(item["name"], description, bool(item["in_order"])))
    return _arranged(found)


def track_names(session: Session) -> tuple[str, ...]:
    return tuple(track.name for track in list_tracks(session))


def size_order(tracks: list[TrackEntry]) -> list[str]:
    return [track.name for track in tracks if track.in_order]


def moves_up(tracks: list[TrackEntry], before: str | None, after: str) -> bool:
    """Whether the Task goes up the size order, towards `large`. Untriaged and Tracks apart from
    the order stand outside it.
    """
    order = size_order(tracks)
    return before in order and after in order and order.index(after) > order.index(before)


def move_needs_go(tracks: list[TrackEntry], before: str | None, after: str) -> bool:
    """Whether a Run moving a Task from `before` to `after` needs your go at the Gate cdeck adds,
    by the Tracks alone: a move up the size order, or to or from an added Track apart from it. A
    move from untriaged, or to `human`, never does.
    """
    if before is None or after == "human" or before == after:
        return False
    apart = {track.name for track in tracks if not track.in_order and not track.built_in}
    return before in apart or after in apart or moves_up(tracks, before, after)


def offered(session: Session, project: Project) -> list[TrackEntry]:
    """The Tracks Triage may choose for a Task of the Project: the built-in ones, and each added
    one the Project has picked a Workflow for.
    """
    picks = project.track_workflows
    return [t for t in list_tracks(session) if t.built_in or picks.get(t.name) is not None]


def offered_text(tracks: list[TrackEntry]) -> str:
    """What `{{ tracks }}` stands for: one `name: description` line per Track."""
    return "\n".join(f"{track.name}: {track.description}" for track in tracks)


def add_track(session: Session, track: TrackEntry, after: str | None) -> TrackEntry:
    """Add a Track. In the size order it follows `after`, or comes first with None. Raises
    InvalidInput for a name or description that can't be accepted, and for a place that is not
    in the order.
    """
    name = track.name.strip().lower()
    _check_name(name)
    track = TrackEntry(name, _checked_description(track.description), track.in_order)
    lock_out_other_changes(session)
    found = list_tracks(session)
    if any(t.name == name for t in found):
        raise InvalidInput("track_name_taken", f"There is a Track called {name} already.")
    _save(session, _placed(found, track, after))
    session.commit()
    return track


def edit_track(
    session: Session, name: str, description: str, place: tuple[bool, str | None] | None
) -> TrackEntry:
    """Change a Track's description and, for an added one, its place (`in_order`, `after`), or
    keep its place with None. A changed place applies to later moves. Raises NotFound.
    """
    description = _checked_description(description)
    lock_out_other_changes(session)
    found = list_tracks(session)
    old = _find(found, name)
    if place is not None and old.built_in and place[0] != old.in_order:
        raise InvalidInput(
            "track_built_in", f"The {name} Track is built in: only its description can change."
        )
    if place is None or old.built_in:
        track = TrackEntry(name, description, old.in_order)
        _save(session, [track if t.name == name else t for t in found])
    else:
        track = TrackEntry(name, description, place[0])
        _save(session, _placed([t for t in found if t.name != name], track, place[1]))
    session.commit()
    return track


def remove_track(session: Session, name: str) -> None:
    """Remove an added Track, and every Project's pick for it. Refused while any Task is on it,
    in Done and in archived Projects too, or an Unfinished Run uses it. Raises NotFound.
    """
    from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run  # the Runs depend on the board

    lock_out_other_changes(session)
    found = list_tracks(session)
    track = _find(found, name)
    if track.built_in:
        raise RuleViolation("track_built_in", f"The {name} Track is built in, so it stays.")
    tasks = session.exec(select(Task.id).where(Task.track == name).order_by(col(Task.id))).all()
    runs = session.exec(
        select(Run.id)
        .where(
            col(Run.state).in_(UNFINISHED_RUN_STATES),
            (Run.track == name) | (Run.track_to == name),
        )
        .order_by(col(Run.id))
    ).all()
    if tasks or runs:
        raise RuleViolation("track_in_use", _in_use_message(list(tasks), list(runs)))
    _save(session, [t for t in found if t.name != name])
    for project in session.exec(select(Project)):
        if name in project.added_track_workflows:
            project.added_track_workflows = {
                k: v for k, v in project.added_track_workflows.items() if k != name
            }
            project.updated_at = utcnow()
            session.add(project)
    session.commit()


def _in_use_message(tasks: list[int], runs: list[int]) -> str:
    names = [f"T-{n}" for n in tasks] + [f"Run #{n}" for n in runs]
    shown = names[:MAX_NAMED]
    more = len(names) - len(shown)
    listed = (
        f"{', '.join(shown)} and {more} more"
        if more
        else (shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}")
    )
    verb = "is" if len(names) == 1 else "are"
    first = f"Move {'it' if len(tasks) == 1 else 'them'} to another Track" if tasks else ""
    if runs:
        first = f"{first}, and let the Runs end," if first else "Let the Runs end"
    return (
        f"Can't remove it: {listed} {verb} on this Track. {first} first. To only stop Triage "
        "using it, clear its Workflow in Edit project."
    )


def _check_name(name: str) -> None:
    if not NAME.fullmatch(name) or len(name) > MAX_NAME:
        raise InvalidInput(
            "track_name_invalid",
            f"A Track's name has lowercase letters, digits and hyphens, starts with a letter and "
            f"has at most {MAX_NAME} characters.",
        )
    if name in RESERVED_NAMES:
        raise InvalidInput("track_name_invalid", f"{name} can't be a Track's name.")


def _checked_description(description: str) -> str:
    description = " ".join(description.split())  # `{{ tracks }}` gives each Track one line
    if not description:
        raise InvalidInput("track_description_empty", "Say what the Track is for.")
    if len(description) > MAX_DESCRIPTION:
        raise InvalidInput(
            "track_description_too_long",
            f"What a Track is for has at most {MAX_DESCRIPTION} characters.",
        )
    return description


def _find(found: list[TrackEntry], name: str) -> TrackEntry:
    track = next((t for t in found if t.name == name), None)
    if track is None:
        raise NotFound("track_not_found", f"There is no Track {name}.")
    return track


def _placed(found: list[TrackEntry], track: TrackEntry, after: str | None) -> list[TrackEntry]:
    """The list with the Track put in: in the size order after `after`, or apart, before
    `human`.
    """
    if not track.in_order:
        return _arranged([*found, track])
    order = size_order(found)
    if after is not None and after not in order:
        raise InvalidInput(
            "track_place_unknown",
            f"There is no Track {after} in the size order. Choose its place again.",
        )
    index = 0 if after is None else order.index(after) + 1
    order.insert(index, track.name)
    by_name = {t.name: t for t in [*found, track]}
    return _arranged([by_name[n] for n in order] + [t for t in found if not t.in_order])


def _arranged(found: list[TrackEntry]) -> list[TrackEntry]:
    """In the order shown: the size order as it stands, then those apart, `human` last."""
    in_order = [t for t in found if t.in_order]
    apart = [t for t in found if not t.in_order and t.name != "human"]
    return in_order + apart + [t for t in found if t.name == "human"]


def _save(session: Session, found: list[TrackEntry]) -> None:
    items = []
    for track in found:
        item = asdict(track)
        if DEFAULT_DESCRIPTIONS.get(track.name) == track.description:
            item["description"] = None  # as shipped, so that a better default reaches it
        items.append(item)
    setting = session.get(AppSetting, TRACKS_KEY)
    value = json.dumps(items)
    if setting is None:
        session.add(AppSetting(key=TRACKS_KEY, value=value))
    else:
        setting.value = value
        session.add(setting)
