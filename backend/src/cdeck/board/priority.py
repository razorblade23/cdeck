"""Priority (ADR-0087): which Queued Run gets a free place first, and the rule that gives a Task
and its Run theirs. Only the one you set on a Task is stored: the Priority is worked out from it,
the Project's Tracks and, for a Child Run, its Parent Run, as they are now, and only here.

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

    TASK = "task"  # the Priority set on the Task itself
    PARENT = "parent"  # the Priority of the Parent Run, for a Child Run
    TRACK = "track"  # the Priority of the Task's Track
    DEFAULT = "default"  # the Task is untriaged


@dataclass(frozen=True)
class Given:
    """A Priority and where it comes from, with the Track's name for `track` and the Parent Task's
    number for `parent`.
    """

    priority: Priority
    source: PrioritySource
    track: str | None = None
    parent_number: int | None = None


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
    """The Priority of each Run, by its id, in three queries at most however many there are."""
    runs = list(runs)
    parents = _parent_tasks(db, runs)
    tasks = of_tasks(db, {run.task_id for run in runs} | {task for task, _ in parents.values()})
    return {run.id: _of_run(run, tasks, parents) for run in runs if run.id is not None}


def of_tasks_now(db: Session, task_ids: Iterable[int]) -> dict[int, Given]:
    """The Priority of each Task there is, by its id, as things stand: where its unfinished Run is
    a Child Run, that Run's. In four queries at most however many Tasks there are.
    """
    from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run

    task_ids = set(task_ids)
    child_runs = db.exec(
        select(Run.id, Run.task_id, Run.parent_run_id).where(
            col(Run.task_id).in_(task_ids),
            col(Run.state).in_(UNFINISHED_RUN_STATES),
            col(Run.parent_run_id).is_not(None),
        )
    ).all()
    parents = _parent_tasks(db, child_runs)
    tasks = of_tasks(db, task_ids | {task for task, _ in parents.values()})
    given = {task_id: tasks[task_id] for task_id in task_ids if task_id in tasks}
    for run in child_runs:
        if run.task_id in given:
            given[run.task_id] = _of_run(run, tasks, parents)
    return given


def _parent_tasks(db: Session, runs: Iterable[RunRef]) -> dict[int, tuple[int, int]]:
    """The id and number of the Task of each Parent Run of these Runs, by the Parent Run's id."""
    from cdeck.board.models import Task
    from cdeck.workflows.models import Run

    parent_ids = {run.parent_run_id for run in runs if run.parent_run_id is not None}
    if not parent_ids:
        return {}
    rows = db.exec(
        select(Run.id, Task.id, Task.number)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(col(Run.id).in_(parent_ids))
    )
    return {run_id: (task_id, number) for run_id, task_id, number in rows}


def _of_run(run: RunRef, tasks: dict[int, Given], parents: dict[int, tuple[int, int]]) -> Given:
    """A Run's Priority: its own Task's, but a Child Run has its Parent Run's unless one is set on
    the Child Task. A Parent Run is no Child Run itself, as a Child Run's Workflow has no Delegate
    step, so its Priority is its Task's. A Parent Run or Task that can't be read counts for nothing.
    """
    own = tasks.get(run.task_id, _UNTRIAGED)
    if own.source == PrioritySource.TASK or run.parent_run_id not in parents:
        return own
    task_id, number = parents[run.parent_run_id]
    return Given(tasks[task_id].priority, PrioritySource.PARENT, parent_number=number)


def of_tasks(db: Session, task_ids: Iterable[int]) -> dict[int, Given]:
    """The Priority of each Task there is, by its id, whatever Runs it has: the one set on it,
    else its Track's. In two queries however many there are.
    """
    from cdeck.board.models import Project, Task
    from cdeck.board.routing import Assessment, route, rules_from_json

    tasks = db.exec(
        select(
            Task.id, Task.project_id, col(Task.priority), Task.kind, Task.effort, Task.areas
        ).where(col(Task.id).in_(set(task_ids)))
    ).all()
    projects = {project_id for _, project_id, *_ in tasks}
    tracks: dict[int | None, list[TrackRule]] = {
        project_id: rules_from_json(listed)
        for project_id, listed in db.exec(
            select(Project.id, Project.tracks).where(col(Project.id).in_(projects))
        )
    }
    given: dict[int, Given] = {}
    for task_id, project_id, own, kind, effort, areas in tasks:
        assert task_id is not None
        if own is not None:
            given[task_id] = Given(Priority(own), PrioritySource.TASK)
            continue
        if kind is None or effort is None:
            given[task_id] = _UNTRIAGED
            continue
        rule = route(Assessment(kind, effort, frozenset(areas)), tracks[project_id]).track
        level = Priority(rule.priority or DEFAULT)
        given[task_id] = Given(level, PrioritySource.TRACK, rule.name)
    return given


def place_of(priority: Priority) -> int:
    """The level's place among them: 0 for the highest."""
    return list(Priority).index(priority)
