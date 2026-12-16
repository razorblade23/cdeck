"""The text a Run begun by a Trigger holds (ADR-0013, ADR-0036).

You approve the text when you add the Label: the Task's title and body as cdeck held them then,
which the `TriggerFiring` keeps. Whatever came after is not covered, so it is left out: Comments
created or edited, and Notes written or edited, after the Label was added. A Linked Task's Issue is
read as the Run begins, and if its title or body are no longer what you approved the Run is not
begun.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session

from cdeck.board import notes
from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.github import Comment, GitHub, GitHubError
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
    try:
        snapshot = github.snapshot(repo, [number])
        issue = next((i for i in snapshot.open_issues if i.number == number), None)
        if issue is None:
            raise RuleViolation(
                "issue_not_open", f"Issue #{number} is not open, so no Run can begin on it."
            )
        comments = github.comments(repo, number, approval.COMMENTS_TIME_LIMIT_SECONDS)
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error
    return IssueRead(number, issue.url, issue.title, issue.body or "", comments.visible)


def _aware(moment: datetime) -> datetime:
    # SQLite hands times back without a zone; they were saved as UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def held_fields(db: Session, firing: TriggerFiring, issue: IssueRead | None) -> dict[str, Any]:
    """The fields of the Run that hold what the Label approved. `issue` is the Linked Task's Issue
    as read now. Raises RuleViolation `issue_changed` where its title or body are not those the
    firing holds.
    """
    added = _aware(firing.detected_at)
    held_notes = tuple(
        (note.author, note.text)
        for note in notes.list_notes(db, firing.task_id)
        if _aware(note.created_at) <= added
        and (note.edited_at is None or _aware(note.edited_at) <= added)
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
