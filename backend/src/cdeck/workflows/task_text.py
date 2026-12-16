"""The text of a Task that a Run is approved with and `{{ task }}` shows (ADR-0013, ADR-0036).

A Linked Task's is its Issue's title, body and Comments, as GitHub has them, and its Notes. A Local
Task's is its title, body and Notes, all read from cdeck, so nothing is read from GitHub for it.
"""

from dataclasses import replace
from typing import Any

from sqlmodel import Session

from cdeck.board import notes
from cdeck.board.models import Task
from cdeck.board.projects import get_project, require_repo
from cdeck.github import GitHub
from cdeck.workflows import approval
from cdeck.workflows.models import Run


def notes_of(db: Session, task_id: int) -> tuple[tuple[str, str], ...]:
    """The Task's Notes, oldest first, as (author, text)."""
    return tuple((note.author, note.text) for note in notes.list_notes(db, task_id))


def issue_moved(run: Run, task: Task) -> bool:
    """Whether the Task is no longer linked to the Issue the Run holds. A Run of a Task that was
    Local when it began holds none, and goes on after the Task was Linked or Published: what it
    then holds is the Task's text as it is, its Issue included.
    """
    return run.issue_number is not None and task.issue_number != run.issue_number


def read(db: Session, github: GitHub, task: Task) -> approval.IssueText:
    """The Task's text as it is now. For a Linked Task the Issue is read from GitHub, and must be
    open: raises RuleViolation if it is not and UpstreamFailure if it can't be read.
    """
    assert task.id is not None
    if task.issue_number is None:
        return approval.IssueText(
            number=None,
            url=None,
            title=task.title,
            body=task.body or "",
            comments=(),
            notes=notes_of(db, task.id),
        )
    repo, number, task_id = (
        require_repo(get_project(db, task.project_id)),
        task.issue_number,
        task.id,
    )
    db.commit()  # no transaction stays open while GitHub is read
    issue = approval.read_issue(github, repo, number)
    return replace(issue, notes=notes_of(db, task_id))


def held_text(text: approval.IssueText) -> dict[str, Any]:
    """The fields of a Run that hold the text it was approved with."""
    fields: dict[str, Any] = {"task_title": text.title, "task_notes": text.as_notes()}
    if text.number is None:
        return {**fields, "task_body": text.body}
    return {
        **fields,
        "issue_number": text.number,
        "issue_url": text.url,
        "issue_title": text.title,
        "issue_body": text.body,
        "issue_comments": text.as_comments(),
    }


def hold_text(run: Run, text: approval.IssueText | None) -> None:
    """Have the Run hold this text instead, as a Retry or an Accept that was approved does."""
    for name, value in held_text(text).items() if text is not None else ():
        setattr(run, name, value)


def approved_fields(title: str, body: str, number: int | None, url: str | None) -> dict[str, Any]:
    """The fields of a Child Run that hold the title and body cdeck approved for its Task: for a
    Linked Task they are the Issue's, for a Local Task the Task's own, and no Comments are held.
    """
    if number is None:
        return {"task_title": title, "task_body": body}
    return {
        "task_title": title,
        "issue_number": number,
        "issue_url": url,
        "issue_title": title,
        "issue_body": body,
        "issue_comments": [],
    }
