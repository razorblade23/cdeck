"""Blockers: the Tasks of its Project that a Task is Blocked by (ADR-0036).

A Task is Blocked while any blocker is outside Done. That is worked out here on every read and
never stored, so nobody removes a blocker when work is finished, a blocker that leaves Done blocks
again, and a deleted one no longer blocks.

`Blockers` is read once for the Projects whose Tasks are being shown and answers every question
from memory, so a whole board costs no query per Task. `open_blockers` answers it for one Task.
A blocker may not be the Task, in another Project, above or below it in the tree, or one that
waits on the Task, directly or through others. A Parent Task counts as waiting for its Child Tasks,
so a wait that comes back to a Task through the tree is a loop too.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, or_, select

from cdeck.board import task_numbers
from cdeck.board.errors import InvalidInput, NotFound
from cdeck.board.label_table import WONTFIX, TaskLabel
from cdeck.board.models import Task, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import Node, TaskTree
from cdeck.db import lock_out_other_changes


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
    parent_id: int | None  # with it, whether the blocker is Open: a Child Task stored in Later
    wontfix: bool  # it carries the `wontfix` Label, so in Done it was dropped, not carried out
    number: int
    parent_number: int | None
    in_intake: bool = False  # it, or a Parent Task above it, is in Intake (ADR-0082)

    @property
    def open(self) -> bool:
        return self.column != "done"


@dataclass(frozen=True)
class Hold:
    """A Task that holds a Run of another Task back (ADR-0039). `open` is a blocker not in Done;
    `unmerged` is one in Done whose work is not yet in the default branch.
    """

    id: int
    title: str
    state: Literal["open", "unmerged"]
    number: int


def unmerged_in_done(session: Session, project_ids: Iterable[int]) -> Iterable[int]:
    """The ids of the Tasks of these Projects that are Unmerged (ADR-0040): in Done with a branch
    of their own, not put there by you, and neither a merged Pull request nor git has shown the
    work in the default branch. Until a check has run, a Task in Done is Unmerged.
    """
    return session.exec(
        select(Task.id).where(
            col(Task.project_id).in_(set(project_ids)),
            Task.column == "done",
            col(Task.worktree_branch).is_not(None),
            col(Task.done_by_user).is_(False),
            col(Task.branch_in_default).is_(False),
            col(Task.merged_pull_request_at).is_(None),
        )
    )


def unmerged_once_done(session: Session, project_ids: Iterable[int]) -> Iterable[int]:
    """The ids of the Tasks of these Projects that would be Unmerged were they put in Done by
    anyone but you, as far as is stored: those with a branch of their own whose work neither a
    merged Pull request nor git has shown in the default branch. Tasks already in Done included.
    """
    return session.exec(
        select(Task.id).where(
            col(Task.project_id).in_(set(project_ids)),
            col(Task.worktree_branch).is_not(None),
            col(Task.branch_in_default).is_(False),
            col(Task.merged_pull_request_at).is_(None),
        )
    )


def count_blocked(session: Session, project_id: int, tree: TaskTree | None = None) -> int:
    """How many of the Project's Tasks not in Done are Blocked, Child Tasks included. Those in
    Intake are not on the board and are left out; a blocker there counts as any other. `tree` is
    one already read that has the Project's Tasks.
    """
    still_open = select(Task.id).where(Task.column != "done")
    blocked = session.exec(
        select(TaskBlocker.task_id)
        .join(Task, col(Task.id) == col(TaskBlocker.task_id))
        .where(
            Task.project_id == project_id,
            Task.column != "done",
            col(TaskBlocker.blocker_id).in_(still_open),
        )
        .distinct()
    ).all()
    tree = tree or TaskTree.load(session, [project_id])
    return sum(tree.intake_holder(task_id) is None for task_id in blocked)


class Blockers:
    def __init__(
        self,
        tree: TaskTree,
        edges: Iterable[tuple[int, int]],
        wontfix_ids: Iterable[int] = (),
        unmerged_ids: Iterable[int] = (),
    ) -> None:
        """`edges` are (task id, blocker id). `unmerged_ids` are the Tasks in Done whose branch is
        not known to be merged, as `unmerged_in_done` says.
        """
        self._tree = tree
        self._wontfix = set(wontfix_ids)
        self._unmerged = set(unmerged_ids)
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
        return cls(tree, list(edges), list(wontfix), list(unmerged_in_done(session, ids)))

    def _as_blocker(self, task_id: int) -> Blocker | None:
        node = self._tree.node(task_id)
        if node is None:
            return None
        parent = None if node.parent_id is None else self._tree.node(node.parent_id)
        return Blocker(
            node.id,
            node.title,
            node.column,
            node.parent_id,
            node.id in self._wontfix,
            node.number,
            parent.number if parent else None,
            self._tree.intake_holder(node.id) is not None,
        )

    def blockers_of(self, task_id: int) -> list[Blocker]:
        """Every blocker of the Task, in Done or not, in the order they were made."""
        found = (self._as_blocker(b) for b in self._blockers.get(task_id, []))
        return [b for b in found if b is not None]

    def open_blockers(self, task_id: int) -> list[Blocker]:
        """The blockers of the Task that are not in Done: what keeps it Blocked."""
        return [b for b in self.blockers_of(task_id) if b.open]

    def holding(self, task_id: int) -> list[Hold]:
        """The Tasks that hold the Task's Run back, in the order the blockers were made: the one
        answer to whether a Run may begin its first Step. Apart from what Blocked means.
        """
        held: list[Hold] = []
        for b in self.blockers_of(task_id):
            if b.open:
                held.append(Hold(b.id, b.title, "open", b.number))
            elif b.id in self._unmerged and not b.wontfix:  # a dropped one never holds a Run
                held.append(Hold(b.id, b.title, "unmerged", b.number))
        return held

    def dropped(self, task_id: int) -> bool:
        """Whether the Task is in Done as `wontfix`: dropped, so the Runs waiting for it as a
        blocker are Cancelled (ADR-0039).
        """
        found = self._as_blocker(task_id)
        return found is not None and not found.open and found.wontfix

    def after(
        self,
        *,
        links_removed: Iterable[tuple[int, int]] = (),
        tasks_deleted: Iterable[int] = (),
        done_by_you: Iterable[int] = (),
        wontfix_added: Iterable[int] = (),
    ) -> "Blockers":
        """The blockers as they will be once these changes are made, read from memory:
        `links_removed` as (task id, blocker id), Tasks deleted with every link of theirs, Tasks
        you put in Done (so never Unmerged) and Tasks that gain `wontfix`.
        """
        removed, deleted, done = set(links_removed), set(tasks_deleted), set(done_by_you)
        nodes: list[Node] = [
            replace(n, column="done") if n.id in done else n
            for n in self._tree.nodes()
            if n.id not in deleted
        ]
        edges = [
            (task_id, blocker_id)
            for task_id, blocker_ids in self._blockers.items()
            for blocker_id in blocker_ids
            if (task_id, blocker_id) not in removed and not {task_id, blocker_id} & deleted
        ]
        return Blockers(
            TaskTree(nodes), edges, self._wontfix | set(wontfix_added), self._unmerged - done
        )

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
        """Whether the Task waits on the other, directly or through other blockers, a Parent Task
        waiting for its Child Tasks as well.
        """
        seen: set[int] = set()
        waiting = [task_id]
        while waiting:
            current = waiting.pop()
            below = [c.id for c in self._tree.children(current)]
            for next_id in [*self._blockers.get(current, []), *below]:
                if next_id == other_id:
                    return True
                if next_id not in seen:
                    seen.add(next_id)
                    waiting.append(next_id)
        return False

    def related(self, task_id: int, other_id: int) -> bool:
        """Whether either blocks the other directly."""
        return other_id in self._blockers.get(task_id, []) or task_id in self._blockers.get(
            other_id, []
        )

    def _name(self, task_id: int) -> str:
        node = self._tree.node(task_id)
        return task_numbers.name(node.number if node else None)

    def parent_refusal(self, task_id: int, parent_id: int) -> InvalidInput | None:
        """Why the Task may not be put under that parent, as far as blockers go: it or a Task
        below it would be above or below a Task it is blocked by or blocks, or the parent would
        wait on the Task through others, which it waits for as its Child Task.
        """
        moving = [task_id, *self._tree.descendants(task_id)]
        above = [parent_id, *self._tree.ancestors(parent_id)]
        for x in moving:
            for y in above:
                if self.related(x, y):
                    return InvalidInput(
                        "parent_blocker",
                        f"{self._name(x)} and {self._name(y)} are Blocked by one another, so one "
                        "cannot be under the other.",
                    )
        if not self._tree.would_loop(task_id, parent_id) and self.waits_on(task_id, parent_id):
            return InvalidInput(
                "blocker_loop", _loop_message(self._name(task_id), self._name(parent_id))
            )
        return None

    def blocker_refusal(
        self, blocker_id: int, task_id: int | None, parent_id: int | None
    ) -> InvalidInput | None:
        """Why the Task, or a Task about to be made under `parent_id`, may not be Blocked by
        `blocker_id`, a Task of its Project: it is the Task, above or below it in the tree, or
        Blocked by it, directly, through others or through a Parent Task's Child Tasks.
        """
        tree = self._tree
        if blocker_id == task_id:
            return InvalidInput(
                "blocker_self", f"{self._name(task_id)} cannot be Blocked by itself."
            )
        if task_id is not None:
            subject = f"above or below {self._name(task_id)}"
            around = {*tree.ancestors(task_id), *tree.descendants(task_id)}
            waiter = task_id
        else:
            subject = "above the new Task"
            above = [parent_id, *tree.ancestors(parent_id)] if parent_id is not None else []
            around, waiter = set(above), parent_id
        if blocker_id in around:
            return InvalidInput(
                "blocker_in_tree",
                f"{self._name(blocker_id)} is {subject} in its tree, so it can never be "
                "finished first.",
            )
        if waiter is not None and self.waits_on(blocker_id, waiter):
            return InvalidInput(
                "blocker_loop", _loop_message(self._name(blocker_id), self._name(waiter))
            )
        return None


def _loop_message(task: str, other: str) -> str:
    return (
        f"{task} is already Blocked by {other}, directly, through other Tasks or "
        "through the Child Tasks a Parent Task waits for, so they would be Blocked by each other."
    )


def open_blockers(session: Session, task_id: int) -> list[Blocker]:
    """The open blockers of one Task: its blockers that are not yet in Done."""
    task = get_task(session, task_id)
    return Blockers.load(session, [task.project_id]).open_blockers(task_id)


def holding(session: Session, task_id: int) -> list[Hold]:
    """The Tasks that hold back a Run of one Task, as `Blockers.holding` says."""
    task = get_task(session, task_id)
    return Blockers.load(session, [task.project_id]).holding(task_id)


def describe(blockers: Iterable[Blocker]) -> str:
    return ", ".join(f"T-{b.number} {b.title}" for b in blockers)


def _check_blocker_task(session: Session, project_id: int, blocker_id: int) -> None:
    blocker = session.get(Task, blocker_id)
    if blocker is None:
        raise NotFound("blocker_not_found", f"There is no Task {blocker_id} to be Blocked by.")
    if blocker.project_id != project_id:
        raise InvalidInput(
            "blocker_other_project", "A Task can only be Blocked by a Task of its own Project."
        )


def check_blocker(session: Session, task_id: int, blocker_id: int) -> Task:
    """Refuse a blocker that is no Task, is the Task itself, is in another Project, lies above or
    below the Task in the tree, or waits on the Task. Returns the Task.
    """
    task = get_task(session, task_id)
    _check_blocker_task(session, task.project_id, blocker_id)
    waits = Blockers.load(session, [task.project_id])
    refusal = waits.blocker_refusal(blocker_id, task_id, None)
    if refusal is not None:
        raise refusal
    return task


def check_new_blockers(
    session: Session, project_id: int, parent_id: int | None, blocker_ids: Iterable[int]
) -> list[int]:
    """The same refusals for a Task not yet made, under `parent_id` if it is given: a blocker
    that is no Task, is in another Project, is its parent or above it, or waits on its parent,
    which waits for it. Returns the ids without repeats.
    """
    waits = Blockers.load(session, [project_id])
    found: list[int] = []
    for blocker_id in blocker_ids:
        _check_blocker_task(session, project_id, blocker_id)
        refusal = waits.blocker_refusal(blocker_id, None, parent_id)
        if refusal is not None:
            raise refusal
        if blocker_id not in found:
            found.append(blocker_id)
    return found


def add_blocker(session: Session, task_id: int, blocker_id: int) -> None:
    """Make the Task wait on the other, and commit. One it already waits on is left as it is."""
    lock_out_other_changes(session)  # a Task or edge must not change before this is saved
    add_users_blocker(session, task_id, blocker_id)
    session.commit()


def add_users_blocker(session: Session, task_id: int, blocker_id: int) -> None:
    """`add_blocker` without the lock and the commit, for an act that saves more than this: the
    blocker is checked, and the Task's blockers count as touched by the user.
    """
    task = check_blocker(session, task_id, blocker_id)
    task.blockers_touched = True
    session.add(task)
    put_blocker(session, task_id, blocker_id)


def put_blocker(session: Session, task_id: int, blocker_id: int) -> None:
    """Make the Task wait on the other, unless it does, without checking or committing."""
    held = session.exec(
        select(TaskBlocker).where(
            col(TaskBlocker.task_id) == task_id, col(TaskBlocker.blocker_id) == blocker_id
        )
    ).first()
    if held is None:
        session.add(TaskBlocker(task_id=task_id, blocker_id=blocker_id))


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
    Blocked by or blocks, or that would make a loop of waiting through the tree.
    """
    refusal = Blockers.load(session, [task.project_id]).parent_refusal(task.id, parent_id)
    if refusal is not None:
        raise refusal
