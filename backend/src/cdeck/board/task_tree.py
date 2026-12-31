"""The tree of Parent Tasks and Child Tasks (ADR-0036): ancestors, descendants, loops and progress.

A `TaskTree` is read once for the Projects whose Tasks are being shown, with a single query for
each, and answers every question from memory, so reading a whole board costs no query per Task.
Changing a parent goes through `set_parent`, which refuses what the rules forbid.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlmodel import Session, col, select, update

from cdeck.board.errors import InvalidInput, NotFound
from cdeck.board.models import Task, utcnow


@dataclass(frozen=True)
class Node:
    id: int
    project_id: int
    parent_id: int | None
    title: str
    column: str
    number: int
    taken_on: bool


@dataclass(frozen=True)
class Progress:
    """How many of a Parent Task's own Child Tasks are in Done."""

    done: int
    total: int


@dataclass(frozen=True)
class Inside:
    """What a Parent Task's Card reveals about every Task below it, at any depth."""

    needs_you: int  # Tasks whose Session or latest Run waits on you
    live_sessions: int  # Tasks with a live Session
    runs_in_progress: int  # Tasks whose latest Run is Queued, Running or At a Join


def home_column(parent_column: str) -> str:
    """Where a Task taken out of its parent, or left by it, comes onto the board: the Column its
    parent was in if that is Next, otherwise Later.
    """
    return "next" if parent_column == "next" else "later"


class TaskTree:
    def __init__(self, nodes: Iterable[Node]) -> None:
        self._nodes = {node.id: node for node in nodes}
        self._children: dict[int, list[Node]] = {}
        for node in sorted(self._nodes.values(), key=lambda n: n.id):
            if node.parent_id is not None:
                self._children.setdefault(node.parent_id, []).append(node)

    @classmethod
    def load(cls, session: Session, project_ids: Iterable[int]) -> "TaskTree":
        """The tree of the Tasks of these Projects, in one query."""
        ids = set(project_ids)
        if not ids:
            return cls([])
        query = select(
            Task.id,
            Task.project_id,
            Task.parent_id,
            Task.title,
            Task.column,
            Task.number,
            col(Task.taken_on_at).is_not(None),
        ).where(col(Task.project_id).in_(ids))
        return cls(Node(*row) for row in session.exec(query))

    def nodes(self) -> list[Node]:
        """Every Task of the tree, oldest first."""
        return sorted(self._nodes.values(), key=lambda n: n.id)

    def node(self, task_id: int) -> Node | None:
        return self._nodes.get(task_id)

    def parent(self, task_id: int) -> Node | None:
        node = self._nodes.get(task_id)
        return self._nodes.get(node.parent_id) if node and node.parent_id is not None else None

    def children(self, task_id: int) -> list[Node]:
        """The Child Tasks of a Task, oldest first."""
        return list(self._children.get(task_id, []))

    def ancestors(self, task_id: int) -> list[int]:
        """The ids above a Task, the top one first: `[T-40, T-41]` for `T-42` under `T-41`."""
        found: list[int] = []
        node = self._nodes.get(task_id)
        while node is not None and node.parent_id is not None and node.parent_id not in found:
            found.append(node.parent_id)
            node = self._nodes.get(node.parent_id)
        return found[::-1]

    def descendants(self, task_id: int) -> list[int]:
        """The ids of every Task below a Task, at any depth."""
        found: list[int] = []
        waiting = [task_id]
        while waiting:
            for child in self._children.get(waiting.pop(), []):
                if child.id not in found:
                    found.append(child.id)
                    waiting.append(child.id)
        return found

    def counted_children(self, task_id: int) -> list[Node]:
        """The Child Tasks that count as the Task's own: to whether it has open ones, or any, and
        to how many are done. One in Intake counts only for a Parent Task that is in Intake
        itself, as until it is taken on it is not on the board (ADR-0082). Whatever asks that
        asks here; `children` is for the tree itself and for what lists them.
        """
        children = self.children(task_id)
        if self.intake_holder(task_id) is not None:
            return children
        return [child for child in children if child.column != "intake"]

    def counted_descendants(self, task_id: int) -> list[int]:
        """The ids of the Tasks below the Task that count, as `counted_children` says, at any
        depth: what is below one that does not count does not either.
        """
        found: list[int] = []
        waiting = [task_id]
        while waiting:
            for child in self.counted_children(waiting.pop()):
                if child.id not in found:
                    found.append(child.id)
                    waiting.append(child.id)
        return found

    def inside(
        self,
        task_id: int,
        needs_you: Iterable[int],
        live_sessions: Iterable[int],
        runs_in_progress: Iterable[int],
    ) -> Inside | None:
        """How many Tasks below a Task, at any depth, are in each of the three sets of Task ids
        given; None for a Task with none below it.
        """
        below = set(self.counted_descendants(task_id))
        if not below:
            return None
        return Inside(
            needs_you=len(below.intersection(needs_you)),
            live_sessions=len(below.intersection(live_sessions)),
            runs_in_progress=len(below.intersection(runs_in_progress)),
        )

    def intake_holder(self, task_id: int) -> Node | None:
        """The topmost of the Task and the Tasks above it that is in Intake; None if none is, and
        the Task is then not in Intake (`board.intake`).
        """
        for one in [*self.ancestors(task_id), task_id]:
            node = self._nodes.get(one)
            if node is not None and node.column == "intake":
                return node
        return None

    def holds_taken_on(self, task_id: int, *, open_only: bool = False) -> bool:
        """Whether the Task, or one below it at any depth, is taken on, in Done or not (or, with
        `open_only`, not in Done): it is not to end up in Intake.
        """
        found = (self._nodes.get(one) for one in [task_id, *self.descendants(task_id)])
        return any(
            node is not None and node.taken_on and not (open_only and node.column == "done")
            for node in found
        )

    def would_loop(self, task_id: int, parent_id: int) -> bool:
        """Whether making `parent_id` the parent of `task_id` would put a Task under itself."""
        return parent_id == task_id or task_id in self.ancestors(parent_id)

    def progress(self, task_id: int) -> Progress | None:
        """The Child Tasks in Done out of those that count; None for a Task with none."""
        children = self.counted_children(task_id)
        if not children:
            return None
        return Progress(done=sum(1 for c in children if c.column == "done"), total=len(children))


def check_parent(
    session: Session,
    project_id: int,
    task_id: int | None,
    parent_id: int,
    *,
    open_task: bool,
    moving: bool = True,
) -> None:
    """Refuse a parent that is no Task, is in another Project than the Task's, would form a loop,
    or is in Done while the Task is `open_task`, not in Done: it would have no Card. A Task that is
    taken on, or has such a Task below it, in Done or not, is also refused a parent in Intake,
    under which that Task is off the board once open, unless the Task is not `moving`, being under
    it already.
    A Task not yet made has no `task_id`, can form no loop and is not asked about Intake.
    """
    parent = session.get(Task, parent_id)
    if parent is None:
        raise NotFound("parent_not_found", f"There is no Task {parent_id} to put it under.")
    if parent.project_id != project_id:
        raise InvalidInput(
            "parent_other_project", "A Task can only be under a Task of its own Project."
        )
    if task_id is not None:
        tree = TaskTree.load(session, [project_id])
        if tree.would_loop(task_id, parent_id):
            node = tree.node(task_id)
            assert node is not None
            raise InvalidInput(
                "parent_loop",
                f"T-{parent.number} is T-{node.number} or lies under it, so it cannot be its "
                "parent.",
            )
    if open_task and parent.column == "done":
        raise InvalidInput(
            "parent_in_done",
            f"T-{parent.number} is in Done, so an open Task cannot be put under it. Move "
            f"T-{parent.number} out of Done first.",
        )
    if task_id is None or not moving:
        return
    if tree.holds_taken_on(task_id) and tree.intake_holder(parent_id) is not None:
        from cdeck.board import intake  # here: `intake` imports this module

        raise intake.parent_refusal(parent.number)


def set_parent(session: Session, task: Task, parent_id: int | None) -> None:
    """Put the Task under the Task `parent_id`, or take it out of its parent with None, without
    committing. Moving it to another parent is the same call.
    """
    if parent_id is not None:
        check_parent(
            session,
            task.project_id,
            task.id,
            parent_id,
            open_task=task.column != "done",
            # Naming the same parent again changes nothing.
            moving=task.parent_id != parent_id,
        )
    if task.parent_id != parent_id:
        task.parent_id = parent_id
        task.updated_at = utcnow()
        session.add(task)


def release_children(session: Session, task_id: int, to: int | None = None) -> None:
    """Take every Child Task out of a Task that is being deleted, so none names a Task that is
    gone. They stay, as Tasks of their own, or under the Task `to` if one is given.
    """
    session.exec(update(Task).where(col(Task.parent_id) == task_id).values(parent_id=to))
