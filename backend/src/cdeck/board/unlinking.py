"""Unlinking: turning Linked Tasks back into Local Tasks.

It depends only on the models, so that both Projects and Tasks can use it.
"""

from typing import Any

from sqlmodel import Session, col, delete, select

from cdeck.board import pending_links
from cdeck.board.models import Dismissal, IssueState, Task, utcnow
from cdeck.github import Issue


def issue_fields(issue: Issue | None) -> dict[str, Any]:
    """The Task fields that tie it to an open Issue; given no Issue, all empty, as in a Local
    Task.
    """
    state: IssueState = "open"
    return {
        "issue_number": issue.number if issue else None,
        "issue_state": state if issue else None,
        "issue_closed_at": None,
        "issue_labels": list(issue.labels) if issue else None,
        "issue_url": issue.url if issue else None,
    }


def linked_tasks(session: Session, project_id: int) -> list[Task]:
    """The Project's Linked Tasks, in issue-number order."""
    query = select(Task).where(Task.project_id == project_id, col(Task.issue_number).is_not(None))
    return list(session.exec(query.order_by(col(Task.issue_number))))


def make_local(session: Session, task: Task) -> None:
    """Turn a Linked Task into a Local Task, keeping its title, body and place.

    The caller owns the transaction.
    """
    # The copies are forgotten, so a later Link copies the labels and links of its Issue afresh.
    task.sqlmodel_update(
        {
            **issue_fields(None),
            "labels_copied": False,
            "links_read": False,
            "updated_at": utcnow(),
        }
    )
    pending_links.delete_for(session, task.id)
    session.add(task)


def unlink_all(session: Session, project_id: int) -> None:
    """Forget the Project's tie to its Issues: its Linked Tasks become Local Tasks and its
    dismissals are removed.

    The caller owns the transaction.
    """
    for task in linked_tasks(session, project_id):
        make_local(session, task)
    session.exec(delete(Dismissal).where(col(Dismissal.project_id) == project_id))
