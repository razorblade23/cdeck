"""What a Project Draft would change, compared with the Project as it is now, and what would
refuse its save.
"""

from collections.abc import Hashable
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import areas, kinds, projects, routing
from cdeck.board.built_in_kinds import with_built_ins
from cdeck.board.errors import DomainError
from cdeck.board.models import Project, Task
from cdeck.board.priority import DEFAULT
from cdeck.board.project_drafts import ProjectDraft
from cdeck.workflows.occupancy import unfinished_task_ids
from cdeck.workflows.read_paths import ReadPathPolicy


@dataclass(frozen=True)
class ListChanges:
    """The names of the entries of one list that differ."""

    added: list[str]
    removed: list[str]
    changed: list[str]
    moved: list[str]


@dataclass(frozen=True)
class Move:
    """A waiting Task whose Track or Workflow the Draft would change."""

    task_id: int
    task_number: int
    title: str
    from_track: str
    from_workflow: str
    to_track: str
    to_workflow: str


@dataclass(frozen=True)
class Summary:
    kinds: ListChanges
    areas: ListChanges
    tracks: ListChanges
    blocks_save: list[str]  # every reason a save of these lists would be refused with now
    never_match: list[routing.NeverMatches]  # of the Draft's Tracks
    moves: list[Move]
    stale: bool  # the lists are not as they were when the Draft was written
    # The Draft's Tracks whose Start when taken on a save would turn on, or off (ADR-0082). A
    # Draft replaces the whole list, so one it lists without the switch has it off.
    starts_on: list[str]
    starts_off: list[str]
    # The same for May merge without you (ADR-0088).
    merges_on: list[str]
    merges_off: list[str]
    # The Draft's Tracks whose Priority a save would change (ADR-0087). One it lists without a
    # Priority is Normal.
    priorities_changed: list[str]


def summarise(
    session: Session, project: Project, draft: ProjectDraft, read_paths: ReadPathPolicy
) -> Summary:
    """Reads only: the Project is left as it is."""
    rules = routing.rules_from_json(draft.tracks)
    on = {rule.name for rule in project.track_rules if rule.start_when_taken_on}
    merging = {rule.name for rule in project.track_rules if rule.merge_without_you}
    levels = {rule.name: rule.priority or DEFAULT for rule in project.track_rules}
    return Summary(
        kinds=_changes(_by_name(project.kinds), _by_name(with_built_ins(draft.kinds))),
        areas=_changes(_by_name(project.areas), _by_name(draft.areas)),
        tracks=_changes(
            {rule.name: rule for rule in project.track_rules},
            {rule.name: rule for rule in rules},
        ),
        blocks_save=_refusals(session, project, draft, read_paths),
        never_match=routing.never_matches(rules),
        moves=_moves(session, project, rules),
        stale=draft.version != project.lists_version,
        starts_on=[r.name for r in rules if r.start_when_taken_on and r.name not in on],
        starts_off=[r.name for r in rules if not r.start_when_taken_on and r.name in on],
        merges_on=[r.name for r in rules if r.merge_without_you and r.name not in merging],
        merges_off=[r.name for r in rules if not r.merge_without_you and r.name in merging],
        priorities_changed=[
            r.name for r in rules if (r.priority or DEFAULT) != levels.get(r.name, DEFAULT)
        ],
    )


def _by_name(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {entry["name"]: entry for entry in entries}


def _changes(now: dict[str, Any], then: dict[str, Any]) -> ListChanges:
    both_now = [name for name in now if name in then]
    both_then = [name for name in then if name in now]
    in_place = set(_longest_common_subsequence(both_now, both_then))
    return ListChanges(
        added=[name for name in then if name not in now],
        removed=[name for name in now if name not in then],
        changed=[name for name in both_then if now[name] != then[name]],
        moved=[name for name in both_then if name not in in_place],
    )


def _longest_common_subsequence[T: Hashable](one: list[T], other: list[T]) -> list[T]:
    # longest[i][j] is of one[i:] and other[j:].
    longest = [[0] * (len(other) + 1) for _ in range(len(one) + 1)]
    for i in reversed(range(len(one))):
        for j in reversed(range(len(other))):
            longest[i][j] = (
                longest[i + 1][j + 1] + 1
                if one[i] == other[j]
                else max(longest[i + 1][j], longest[i][j + 1])
            )
    found, i, j = [], 0, 0
    while i < len(one) and j < len(other):
        if one[i] == other[j]:
            found.append(one[i])
            i, j = i + 1, j + 1
        elif longest[i + 1][j] >= longest[i][j + 1]:
            i += 1
        else:
            j += 1
    return found


def _refusals(
    session: Session, project: Project, draft: ProjectDraft, read_paths: ReadPathPolicy
) -> list[str]:
    """In the order a save makes its checks, with the lists as the form would send them."""
    changes = {"kinds": with_built_ins(draft.kinds), "areas": draft.areas, "tracks": draft.tracks}
    try:
        lists = projects.checked_lists(project, changes)
    except DomainError as refusal:
        return [refusal.message]  # the other checks need lists that hold together
    found = [
        *projects.pick_refusals(session, project, changes, read_paths),
        *kinds.in_use_refusals(session, project, lists.kinds, lists.tracks),
        *areas.in_use_refusals(session, project, lists.areas, lists.tracks),
    ]
    return [refusal.message for refusal in found]


def _moves(session: Session, project: Project, rules: list[routing.TrackRule]) -> list[Move]:
    """For each waiting Task (assessed, not in Done and with no unfinished Run), in Task id order,
    whose Track or Workflow differs.
    """
    running = unfinished_task_ids(session)
    tasks = session.exec(
        select(Task)
        .where(Task.project_id == project.id, Task.column != "done")
        .order_by(col(Task.id))
    )
    current = project.track_rules
    moves = []
    for task in tasks:
        if task.assessment is None or task.id in running:
            continue
        before = routing.route(task.assessment, current).track
        after = routing.route(task.assessment, rules).track
        if (before.name, before.workflow) != (after.name, after.workflow):
            moves.append(
                Move(
                    task.id,
                    task.number,
                    task.title,
                    before.name,
                    before.workflow,
                    after.name,
                    after.workflow,
                )
            )
    return moves
