"""Tasks as a graph (ADR-0036): the blockers a new Task is made with, and what can be picked up.

A Task is ready when it is open (not in Done), not Blocked, not a Parent Task with Child Tasks
still open, since its work is in those, and not taken: Claimed, with a live Session or with an
Unfinished Run. That is worked out here, in one place, on every read.
"""

from collections.abc import Iterable

from sqlmodel import Session, col, select

from cdeck.board import claims
from cdeck.board.blockers import Blockers, TaskBlocker
from cdeck.board.errors import InvalidInput, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import TaskTree
from cdeck.session_host import SessionHost, SessionHostError
from cdeck.workflows.runs import unfinished_task_ids


def add_new_blockers(session: Session, task_id: int, blocker_ids: Iterable[int]) -> None:
    """Make a Task just made Blocked by these Tasks, without committing."""
    for blocker_id in blocker_ids:
        session.add(TaskBlocker(task_id=task_id, blocker_id=blocker_id))


def list_tasks(
    session: Session,
    project_id: int,
    *,
    parent_id: int | None = None,
    ready: bool = False,
    columns: Iterable[str] | None = None,
    host: SessionHost | None = None,
) -> list[Task]:
    """The Tasks of a Project in the order they were made: only the direct Child Tasks of
    `parent_id` if one is given, only those in these Columns if given (`ready` leaves out Done in
    any case), only those that are ready if asked, which needs the Session `host`.
    """
    ensure_not_archived(get_project(session, project_id))
    if parent_id is not None:
        parent = get_task(session, parent_id)
        if parent.project_id != project_id:
            raise InvalidInput(
                "parent_other_project", f"T-{parent_id} is not a Task of this Project."
            )
    query = select(Task).where(Task.project_id == project_id)
    if parent_id is not None:
        query = query.where(Task.parent_id == parent_id)
    if columns is not None:
        query = query.where(col(Task.column).in_(list(columns)))
    found = list(session.exec(query.order_by(col(Task.id))))
    if not ready:
        return found
    if host is None:
        raise ValueError("What is ready depends on the Sessions, so it needs the host.")
    try:
        live = {s.task_id: s.key for s in host.live_sessions()}
    except SessionHostError as error:
        raise UpstreamFailure(
            "sessions_unreadable",
            f"Could not check for live Sessions, so what is ready is unknown: {error}",
        ) from error
    keys = {task_id: key for task_id, key in live.items() if key is not None}
    taken = {
        *live,
        *unfinished_task_ids(session),
        *claims.claimed_task_ids(session, keys),
    }
    tree = TaskTree.load(session, [project_id])
    waits = Blockers.load(session, [project_id], tree)
    return [t for t in found if t.id not in taken and _is_ready(tree, waits, t)]


def _is_ready(tree: TaskTree, waits: Blockers, task: Task) -> bool:
    if task.column == "done" or waits.is_blocked(task.id):
        return False
    below = (tree.node(i) for i in tree.descendants(task.id))
    return not any(n and n.column != "done" for n in below)
