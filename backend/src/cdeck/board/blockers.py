"""Blockers: the Tasks of its Project that a Task waits on (ADR-0036).

A Task is Blocked while any blocker is outside Done. That is worked out here on every read and
never stored, so nobody removes a blocker when work is finished, a blocker that leaves Done blocks
again, and a deleted one no longer blocks.

`Blockers` is read once for the Projects whose Tasks are being shown and answers every question
from memory, so a whole board costs no query per Task. `open_blockers` answers it for one Task.
A blocker may not be the Task, in another Project, above or below it in the tree, or one that
waits on the Task, directly or through others.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, or_, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.labels import TaskLabel
from cdeck.board.models import Task, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import TaskTree
from cdeck.db import lock_out_other_changes

WONTFIX = "wontfix"


class TaskBlocker(SQLModel, table=True):
    """`blocker_id` must be in Done before `task_id` is free."""

    __table_args__ = (Index("ix_taskblocker_pair", "task_id", "blocker_id", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id")
    blocker_id: int = Field(foreign_key="task.id", index=True)
    created_at: datetime = Field(default_factory=utcnow)


@dataclass(frozen=True)
class Blocker:
    """A Task as another Task's blocker, or as what a Task blocks."""

    id: int
    title: str
    column: str
    wontfix: bool  # it carries the `wontfix` Label, so in Done it was dropped, not carried out

    @property
    def open(self) -> bool:
        return self.column != "done"


class Blockers:
    def __init__(
        self,
        tree: TaskTree,
        edges: Iterable[tuple[int, int]],
        wontfix_ids: Iterable[int] = (),
    ) -> None:
        """`edges` are (task id, blocker id)."""
        self._tree = tree
        self._wontfix = set(wontfix_ids)
        self._blockers: dict[int, list[int]] = {}
        self._blocks: dict[int, list[int]] = {}
        for task_id, blocker_id in sorted(edges, key=lambda e: (e[1], e[0])):
            self._blockers.setdefault(task_id, []).append(blocker_id)
            self._blocks.setdefault(blocker_id, []).append(task_id)

    @classmethod
    def load(
        cls, session: Session, project_ids: Iterable[int], tree: TaskTree | None = None
    ) -> "Blockers":
        """The blockers of the Tasks of these Projects, in two queries beyond the tree's."""
        ids = set(project_ids)
        tree = tree or TaskTree.load(session, ids)
        if not ids:
            return cls(tree, [])
        in_projects = select(Task.id).where(col(Task.project_id).in_(ids))
        edges = session.exec(
            select(TaskBlocker.task_id, TaskBlocker.blocker_id).where(
                col(TaskBlocker.task_id).in_(in_projects)
            )
        )
        wontfix = session.exec(
            select(TaskLabel.task_id).where(
                col(TaskLabel.key) == WONTFIX, col(TaskLabel.task_id).in_(in_projects)
            )
        )
        return cls(tree, list(edges), list(wontfix))

    def _as_blocker(self, task_id: int) -> Blocker | None:
        node = self._tree.node(task_id)
        if node is None:
            return None
        return Blocker(node.id, node.title, node.column, node.id in self._wontfix)

    def blockers_of(self, task_id: int) -> list[Blocker]:
        """Every blocker of the Task, in Done or not, in the order they were made."""
        found = (self._as_blocker(b) for b in self._blockers.get(task_id, []))
        return [b for b in found if b is not None]

    def open_blockers(self, task_id: int) -> list[Blocker]:
        """The blockers of the Task that are not in Done: what keeps it Blocked."""
        return [b for b in self.blockers_of(task_id) if b.open]

    def is_blocked(self, task_id: int) -> bool:
        return bool(self.open_blockers(task_id))

    def freed_by_wontfix(self, task_id: int) -> list[Blocker]:
        """The blockers in Done as `wontfix`, which free the Task though its work will not be done.
        None while the Task is still Blocked by another blocker.
        """
        if self.is_blocked(task_id):
            return []
        return [b for b in self.blockers_of(task_id) if b.wontfix]

    def blocks(self, task_id: int) -> list[Blocker]:
        """The Tasks this Task is a blocker of."""
        found = (self._as_blocker(b) for b in self._blocks.get(task_id, []))
        return [b for b in found if b is not None]

    def waits_on(self, task_id: int, other_id: int) -> bool:
        """Whether the Task waits on the other, directly or through other blockers."""
        seen: set[int] = set()
        waiting = [task_id]
        while waiting:
            for blocker_id in self._blockers.get(waiting.pop(), []):
                if blocker_id == other_id:
                    return True
                if blocker_id not in seen:
                    seen.add(blocker_id)
                    waiting.append(blocker_id)
        return False

    def related(self, task_id: int, other_id: int) -> bool:
        """Whether either blocks the other directly."""
        return other_id in self._blockers.get(task_id, []) or task_id in self._blockers.get(
            other_id, []
        )


def open_blockers(session: Session, task_id: int) -> list[Blocker]:
    """The open blockers of one Task: its blockers that are not yet in Done."""
    task = get_task(session, task_id)
    return Blockers.load(session, [task.project_id]).open_blockers(task_id)


def describe(blockers: Iterable[Blocker]) -> str:
    return ", ".join(f"T-{b.id} {b.title}" for b in blockers)


def check_free(session: Session, task_id: int) -> None:
    """Refuse, with the open blockers named, a Run on a Blocked Task."""
    held = open_blockers(session, task_id)
    if held:
        raise RuleViolation(
            "task_blocked", f"T-{task_id} is Blocked, until it is in Done: {describe(held)}."
        )


def check_blocker(session: Session, task_id: int, blocker_id: int) -> Task:
    """Refuse a blocker that is no Task, is the Task itself, is in another Project, lies above or
    below the Task in the tree, or waits on the Task. Returns the Task.
    """
    task = get_task(session, task_id)
    blocker = session.get(Task, blocker_id)
    if blocker is None:
        raise NotFound("blocker_not_found", f"There is no Task {blocker_id} to wait on.")
    if blocker.id == task.id:
        raise InvalidInput("blocker_self", f"T-{task_id} cannot be blocked by itself.")
    if blocker.project_id != task.project_id:
        raise InvalidInput(
            "blocker_other_project", "A Task can only be blocked by a Task of its own Project."
        )
    tree = TaskTree.load(session, [task.project_id])
    if blocker_id in tree.ancestors(task_id) or blocker_id in tree.descendants(task_id):
        raise InvalidInput(
            "blocker_in_tree",
            f"T-{blocker_id} is above or below T-{task_id} in its tree, so it can never be "
            "finished first.",
        )
    if Blockers.load(session, [task.project_id], tree).waits_on(blocker_id, task_id):
        raise InvalidInput(
            "blocker_loop",
            f"T-{blocker_id} already waits on T-{task_id}, so they would wait on each other.",
        )
    return task


def add_blocker(session: Session, task_id: int, blocker_id: int) -> None:
    """Make the Task wait on the other, and commit. One it already waits on is left as it is."""
    lock_out_other_changes(session)  # a Task or edge must not change before this is saved
    task = check_blocker(session, task_id, blocker_id)
    task.blockers_touched = True
    session.add(task)
    held = session.exec(
        select(TaskBlocker).where(
            col(TaskBlocker.task_id) == task_id, col(TaskBlocker.blocker_id) == blocker_id
        )
    ).first()
    if held is None:
        session.add(TaskBlocker(task_id=task_id, blocker_id=blocker_id))
    session.commit()


def remove_blocker(session: Session, task_id: int, blocker_id: int) -> None:
    """Make the Task stop waiting on the other, and commit; one it did not wait on is left alone."""
    task = get_task(session, task_id)
    task.blockers_touched = True
    session.add(task)
    session.exec(
        delete(TaskBlocker).where(
            col(TaskBlocker.task_id) == task_id, col(TaskBlocker.blocker_id) == blocker_id
        )
    )
    session.commit()


def delete_for(session: Session, task_id: int) -> None:
    """Drop every blocker the deleted Task had and every wait on it, without committing."""
    session.exec(
        delete(TaskBlocker).where(
            or_(col(TaskBlocker.task_id) == task_id, col(TaskBlocker.blocker_id) == task_id)
        )
    )


def check_parent(session: Session, task: Task, parent_id: int) -> None:
    """Refuse a new parent that would put the Task or a Task below it above or below one it is
    blocked by or blocks, which no blocker may be.
    """
    tree = TaskTree.load(session, [task.project_id])
    blockers = Blockers.load(session, [task.project_id], tree)
    moving = [task.id, *tree.descendants(task.id)]
    above = [parent_id, *tree.ancestors(parent_id)]
    for x in moving:
        for y in above:
            if blockers.related(x, y):
                raise InvalidInput(
                    "parent_blocker",
                    f"T-{x} and T-{y} block each other's work, so one cannot be under the other.",
                )
