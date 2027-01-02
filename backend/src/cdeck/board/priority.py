"""Priority (ADR-0087): which Queued Run gets a free place first, and the rule that gives a Task
and its Run theirs. Nothing is stored: it is worked out from the Task, the Project's Tracks and,
for a Child Run, its Parent Run, as they are now, and only here.

`board.routing` takes the levels from here and `board.models` takes routing, so this module
imports the models only where it reads them, and `workflows.models`, which is a layer above,
likewise.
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

    PARENT = "parent"  # the Priority of the Parent Run, for a Child Run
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

    @property
    def parent_run_id(self) -> int | None: ...


def of_runs(db: Session, runs: Iterable[RunRef]) -> dict[int, Given]:
    """The Priority of each Run, by its id, in three queries at most however many there are: a
    Child Run has its Parent Run's, which is that of the Parent Run's Task, and any other Run its
    own Task's. So has a Child Run whose Parent Run or that Run's Task can't be read.
    """
    from cdeck.workflows.models import Run

    runs = list(runs)
    parent_ids = {run.parent_run_id for run in runs if run.parent_run_id is not None}
    # A Parent Run is no Child Run itself, as a Child Run's Workflow has no Delegate step, so its
    # Priority is its Task's.
    parent_tasks: dict[int | None, int] = (
        dict(db.exec(select(Run.id, Run.task_id).where(col(Run.id).in_(parent_ids))).all())
        if parent_ids
        else {}
    )
    tasks = of_tasks(db, {run.task_id for run in runs} | set(parent_tasks.values()))
    given: dict[int, Given] = {}
    for run in runs:
        if run.id is None:
            continue
        parent = tasks.get(parent_tasks.get(run.parent_run_id))
        given[run.id] = (
            Given(parent.priority, PrioritySource.PARENT)
            if parent is not None
            else tasks.get(run.task_id, _UNTRIAGED)
        )
    return given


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
