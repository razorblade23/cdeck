"""What sending a Parent Task to Done, or deleting it, asks of its Child Tasks (ADR-0036).

A Parent Task with Child Tasks still open is not finished by accident: whatever way a Task comes
into Done (a move, the Focus view, a Swap, `cdeck task finish`) asks you first, with the reason
`children_open`, and your answer is to finish them all as `wontfix`. Deleting one keeps its Child
Tasks unless you ask to delete them too, which is refused as a whole while any of them is busy.

It sits below the rules for Tasks, which call it, so the placing of a Task in Done is passed in.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal

from sqlmodel import Session

from cdeck.board import labels
from cdeck.board.authors import Author
from cdeck.board.errors import Forbidden, RuleViolation
from cdeck.board.models import Task
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_tree import Node, TaskTree
from cdeck.git import Git
from cdeck.session_host import SessionHost
from cdeck.workflows.occupancy import unfinished_task_ids

# What a request that would finish a Parent Task may say to do with its open Child Tasks.
ChildrenAnswer = Literal["wontfix"]
# What a deletion of a Parent Task may say to do with its Child Tasks.
OnDeleting = Literal["keep", "delete"]


@dataclass(frozen=True)
class ParentFinish:
    """What a request that may send a Task to Done carries: the host that knows the live Sessions,
    and what you answered about the open Child Tasks, if you were asked.
    """

    host: SessionHost
    children: ChildrenAnswer | None = None


def open_below(session: Session, task: Task) -> list[Node]:
    """The Tasks below a Task, at any level, that are not in Done, oldest first: those that count
    (`TaskTree.counted_descendants`), so not the ones waiting in Intake under a Task that is not.
    """
    tree = TaskTree.load(session, [task.project_id])
    nodes = (tree.node(task_id) for task_id in tree.counted_descendants(task.id))
    return sorted((n for n in nodes if n and n.column != "done"), key=lambda n: n.id)


def has_open_below(session: Session, task: Task) -> bool:
    return bool(open_below(session, task))


def _listed(nodes: Iterable[Node]) -> list[dict[str, Any]]:
    return [{"id": n.id, "number": n.number, "title": n.title, "column": n.column} for n in nodes]


def _numbers(nodes: Iterable[Node]) -> str:
    return ", ".join(f"T-{n.number}" for n in nodes)


def _busy(
    session: Session, host: SessionHost, nodes: Iterable[Node]
) -> list[tuple[Node, list[str]]]:
    """Which of these Tasks stand in the way of finishing them for good, and why each does: a
    live Session, or an unfinished Run. Ask while holding the database's write lock.
    """
    live = live_task_ids(host)
    running = unfinished_task_ids(session)
    found = []
    for node in nodes:
        why = []
        if node.id in live:
            why.append("a live Session")
        if node.id in running:
            why.append("an unfinished Run")
        if why:
            found.append((node, why))
    return found


def busy_refusal(found: list[tuple[Node, list[str]]], action: str) -> RuleViolation:
    """The refusal that names each Task standing in the way, and what it has."""
    named = "; ".join(f"T-{n.number} {n.title!r} has {' and '.join(why)}" for n, why in found)
    return RuleViolation(
        "children_busy",
        f"Nothing was changed. {action} needs these Tasks free: {named}. "
        "Stop or finish that first.",
        busy=[{"id": n.id, "number": n.number, "title": n.title, "why": why} for n, why in found],
    )


def settle_children(
    session: Session,
    task: Task,
    parent_finish: ParentFinish | None,
    place_done: Callable[[Session, Task], None],
    *,
    author: Author = Author.USER,
) -> list[int]:
    """Before a Task goes to Done: do what you answered about its open Child Tasks. Without any,
    nothing is done. Without an answer, the Task stays where it is and the refusal `children_open`
    says which are open, for the page to ask. An Agent may not decide it, and is refused.

    "wontfix" finishes every one of them, at any level, as `wontfix`, none having a live Session
    or an unfinished Run, which is otherwise refused as a whole with `children_busy`. Returns the
    ids of those finished, whose Worktrees are to be removed once this is committed. The caller
    owns the transaction, and holds the write lock.
    """
    open_nodes = open_below(session, task)
    if not open_nodes:
        return []
    if author is Author.AGENT:
        raise Forbidden(
            "children_open",
            f"T-{task.number} has open Child Tasks ({_numbers(open_nodes)}). Whether to finish "
            "them as wontfix is for the user to say. Finish them first, or leave it open.",
            task_id=task.id,
            task_title=task.title,
            children=_listed(open_nodes),
        )
    if parent_finish is None or parent_finish.children != "wontfix":
        raise RuleViolation(
            "children_open",
            f"{task.title!r} has open Child Tasks ({_numbers(open_nodes)}). Finish them as "
            "wontfix, or leave it open.",
            task_id=task.id,
            task_title=task.title,
            children=_listed(open_nodes),
        )
    busy = _busy(session, parent_finish.host, open_nodes)
    if busy:
        raise busy_refusal(busy, f"Finishing {task.title!r} with its Child Tasks as wontfix")
    for node in open_nodes:
        child = session.get(Task, node.id)
        if child is not None:
            place_done(session, child)
            labels.put_label(session, child.id, labels.WONTFIX, Author.USER.value)
    return [n.id for n in open_nodes]


def below_for_deletion(session: Session, task: Task) -> list[Node]:
    """Every Task below a Task, at any level, with the deepest first, so that each can be deleted
    before the Task it lies under.
    """
    tree = TaskTree.load(session, [task.project_id])
    nodes = [n for n in (tree.node(i) for i in tree.descendants(task.id)) if n]
    depth = {n.id: len(tree.ancestors(n.id)) for n in nodes}
    return sorted(nodes, key=lambda n: (-depth[n.id], n.id))


def check_free_to_delete(
    session: Session, host: SessionHost, git: Git, nodes: list[Node], worktrees: dict[int, str]
) -> None:
    """Refuse, naming which, if any of these Tasks has a live Session, an unfinished Run or
    unfinished work in its Worktree (`worktrees` has the directory of each that has one). Nothing
    is changed. git can be slow, so hold no write lock; the Sessions and Runs are read first.
    """
    found = {node.id: (node, why) for node, why in _busy(session, host, nodes)}
    session.rollback()  # git is asked with no write lock held
    for node in nodes:
        path = worktrees.get(node.id)
        if path is not None and git.unfinished_work(path) is not None:
            entry = found.setdefault(node.id, (node, []))
            entry[1].append("unfinished work in its Worktree")
    if found:
        ordered = [found[n.id] for n in nodes if n.id in found]
        raise busy_refusal(ordered, "Deleting the Child Tasks too")
