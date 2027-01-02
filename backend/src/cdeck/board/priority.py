"""Priority (ADR-0087): which Queued Run gets a free place first, and the rule that gives a Task
and its Run theirs. Nothing is stored: it is worked out from the Task and the Project's Tracks as
they are now, and only here.

`board.routing` takes the levels from here and `board.models` takes routing, so this module
imports the models only where it reads them.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from sqlmodel import Session, col, select

if TYPE_CHECKING:
    from cdeck.board.routing import TrackRule


class Priority(StrEnum):
    """The levels, highest first."""

    URGENT = "urgent"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


DEFAULT = Priority.NORMAL


class PrioritySource(StrEnum):
    """Where a Priority comes from."""

    TRACK = "track"  # the Priority of the Task's Track
    DEFAULT = "default"  # the Task is untriaged


@dataclass(frozen=True)
class Given:
    """A Priority and where it comes from, with the Track's name for `track`."""

    priority: Priority
    source: PrioritySource
    track: str | None = None


_UNTRIAGED = Given(DEFAULT, PrioritySource.DEFAULT)


class RunRef(Protocol):
    """What the rule reads of a Run: a Run, or a row with these of one."""

    @property
    def id(self) -> int | None: ...

    @property
    def task_id(self) -> int: ...


def of_runs(db: Session, runs: Iterable[RunRef]) -> dict[int, Given]:
    """The Priority of each Run, by its id, in two queries however many there are: its Task's."""
    runs = list(runs)
    tasks = of_tasks(db, {run.task_id for run in runs})
    return {run.id: tasks.get(run.task_id, _UNTRIAGED) for run in runs if run.id is not None}


def of_tasks(db: Session, task_ids: Iterable[int]) -> dict[int, Given]:
    """The Priority of each Task there is, by its id, in two queries however many there are."""
    from cdeck.board.models import Project, Task
    from cdeck.board.routing import Assessment, route, rules_from_json

    tasks = db.exec(
        select(Task.id, Task.project_id, Task.kind, Task.effort, Task.areas).where(
            col(Task.id).in_(set(task_ids))
        )
    ).all()
    projects = {project_id for _, project_id, *_ in tasks}
    tracks: dict[int | None, list[TrackRule]] = {
        project_id: rules_from_json(listed)
        for project_id, listed in db.exec(
            select(Project.id, Project.tracks).where(col(Project.id).in_(projects))
        )
    }
    given: dict[int, Given] = {}
    for task_id, project_id, kind, effort, areas in tasks:
        assert task_id is not None
        if kind is None or effort is None:
            given[task_id] = _UNTRIAGED
            continue
        rule = route(Assessment(kind, effort, frozenset(areas)), tracks[project_id]).track
        level = Priority(rule.priority or DEFAULT)
        given[task_id] = Given(level, PrioritySource.TRACK, rule.name)
    return given


def rank(priority: Priority) -> int:
    """The level's place among them: 0 for the highest."""
    return list(Priority).index(priority)
