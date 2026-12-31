"""Copying an Issue's sub-issue and blocked-by links onto its Task, once per link (ADR-0036).

When an Issue first comes onto the board, by Sync or by a hand Link, its parent becomes the parent
of its Task and each Issue that blocks it a blocker, the same rules as for those set by hand. A
link is copied only when both Issues have a Task in the Project. If the other has none, the link
waits (`pending_links`) and is copied by the Sync that finds it has one.

A link is tried until it is copied, or skipped for good: because the rules refuse it, which is
logged, or because you set or removed a parent (or a blocker) of the Task yourself. One refusal
is no reason to skip it: a parent in Intake would take a Task you have taken on off the board, so
that link waits until you take the parent on (ADR-0082). A link added on GitHub after an Issue's
links were read is never looked at. Unlinking clears the mark, so a Task Linked to another Issue
gets its links, as by any hand Link.
"""

import logging
from collections.abc import Iterable, Mapping

from sqlmodel import Session, col, select

from cdeck.board import blockers, intake, task_tree
from cdeck.board.errors import DomainError
from cdeck.board.models import Task
from cdeck.board.pending_links import PendingLink
from cdeck.board.unlinking import linked_tasks
from cdeck.github import IssueLinks

logger = logging.getLogger(__name__)

PARENT = "parent"
BLOCKER = "blocker"


def wanted_numbers(session: Session, project_id: int, new_numbers: Iterable[int]) -> set[int]:
    """The Issue numbers whose links are still to be read: those of the Project's Linked Tasks
    that were not read yet, and `new_numbers`, of Issues about to get a Task.
    """
    unread = (t.issue_number for t in linked_tasks(session, project_id) if not t.links_read)
    return {*unread, *new_numbers}


def copy_links(session: Session, project_id: int, read: Mapping[int, IssueLinks]) -> None:
    """Note the links just `read`, by Issue number, of Linked Tasks not read before, then copy
    every waiting link whose other Issue has a Task. The caller owns the transaction.
    """
    tasks = linked_tasks(session, project_id)
    by_number = {t.issue_number: t for t in tasks}
    for task in tasks:
        if task.links_read or task.issue_number not in read:
            continue
        links = read[task.issue_number]
        wanted = [(PARENT, links.parent)] if links.parent is not None else []
        wanted += [(BLOCKER, number) for number in links.blocked_by]
        for kind, number in wanted:
            session.add(PendingLink(task_id=task.id, kind=kind, other_issue_number=number))
        task.links_read = True
        session.add(task)
    session.flush()
    by_id = {t.id: t for t in tasks}
    waiting = session.exec(
        select(PendingLink)
        .where(col(PendingLink.task_id).in_(list(by_id)))
        .order_by(col(PendingLink.kind).desc(), col(PendingLink.task_id), col(PendingLink.id))
    ).all()  # the parents first, as the rules for blockers read the tree
    for link in waiting:
        other = by_number.get(link.other_issue_number)
        if other is None:
            continue
        task = by_id[link.task_id]
        if link.kind == PARENT:
            if not _copy_parent(session, task, other):
                continue  # it keeps waiting
        else:
            _copy_blocker(session, task, other)
        session.delete(link)
        session.flush()


def _copy_parent(session: Session, task: Task, parent: Task) -> bool:
    """Copy the link, or skip it for good. False if it is to be tried again."""
    if task.parent_touched or task.parent_id is not None:
        return True  # yours, set or removed
    try:
        blockers.check_parent(session, task, parent.id)
        task_tree.set_parent(session, task, parent.id)
    except DomainError as refusal:
        if refusal.reason == intake.PARENT_REASON:
            return False  # not logged, as every Sync tries it until then
        logger.warning("Sync did not copy the parent of T-%s: %s", task.number, refusal.message)
        return True
    if task.column in ("next", "later", "intake"):
        # Here, as `tasks` leads to the Workflow runs, which the Breakdown step lets import this.
        from cdeck.board.tasks import place_task

        # A Child Task has no Card outside Now, nor in Intake under a parent that is there.
        place_task(session, task, "intake" if task.column == "intake" else "later")
    return True


def _copy_blocker(session: Session, task: Task, blocker: Task) -> None:
    if task.blockers_touched:
        return  # yours, set or removed
    try:
        blockers.check_blocker(session, task.id, blocker.id)
    except DomainError as refusal:
        logger.warning("Sync did not copy a blocker of T-%s: %s", task.number, refusal.message)
        return
    blockers.put_blocker(session, task.id, blocker.id)
