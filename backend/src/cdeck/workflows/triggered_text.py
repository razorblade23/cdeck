"""The text a Run begun by a Trigger holds (ADR-0013, ADR-0036).

You approve the text when you add the Label: the Task's title and body as cdeck held them then,
which the `TriggerFiring` keeps. Whatever came after is not covered, so it is left out: Comments
created or edited, and Notes written or edited, after the Label was added. A Linked Task's Issue is
read as the Run begins, and if its title or body are no longer what you approved the Run is not
begun.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from cdeck.board import notes
from cdeck.board.errors import RuleViolation
from cdeck.board.models import as_utc
from cdeck.github import Comment, GitHub
from cdeck.workflows import approval, task_text
from cdeck.workflows.models import TriggerFiring


@dataclass(frozen=True)
class IssueRead:
    """A Linked Task's Issue as read as the Run begins: open, with all its visible Comments."""

    number: int
    url: str
    title: str
    body: str
    comments: tuple[Comment, ...]


def read_issue(github: GitHub, repo: str, number: int) -> IssueRead:
    """Read the open Issue and its Comments with their times. Raises UpstreamFailure if they can't
    be read, and RuleViolation if the Issue is not open.
    """
    issue, comments = approval.read_open_issue(github, repo, number)
    return IssueRead(number, issue.url, issue.title, issue.body or "", comments)


def held_fields(db: Session, firing: TriggerFiring, issue: IssueRead | None) -> dict[str, Any]:
    """The fields of the Run that hold what the Label approved. `issue` is the Linked Task's Issue
    as read now. Raises RuleViolation `issue_changed` where its title or body are not those the
    firing holds.
    """
    added = as_utc(firing.detected_at)
    held_notes = tuple(
        (note.author, note.text)
        for note in notes.list_notes(db, firing.task_id)
        if as_utc(note.created_at) <= added
        and (note.edited_at is None or as_utc(note.edited_at) <= added)
    )
    if issue is None:
        text = approval.IssueText(
            number=None,
            url=None,
            title=firing.title,
            body=firing.body,
            comments=(),
            notes=held_notes,
        )
        return task_text.held_text(text)
    if (issue.title, issue.body) != (firing.title, firing.body):
        raise RuleViolation(
            "issue_changed",
            f"The title or body of Issue #{issue.number} was edited after you added the Label.",
        )
    comments = tuple(
        (c.author, c.body)
        for c in issue.comments
        if c.created_at <= added and (c.edited_at is None or c.edited_at <= added)
    )
    text = approval.IssueText(
        number=issue.number,
        url=issue.url,
        title=issue.title,
        body=issue.body,
        comments=comments,
        notes=held_notes,
    )
    return task_text.held_text(text)
