"""Approval (ADR-0013): what lets a Run begin on a Linked Task is the text of its Issue, as you
saw it when you Dispatched. The Issue is hostile text, so cdeck reads it from GitHub, and if it
is not exactly what you approved, it refuses. What it read, and you approved, is the Run's copy.

A Task's Notes belong to that text, on a Linked Task and on a Local one, whose whole text they
and its title and body are. A Note is text an Agent may have written, like a Comment.
"""

from dataclasses import dataclass
from typing import Any

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.github import Comment, GitHub, GitHubError, Issue

COMMENTS_TIME_LIMIT_SECONDS = 20


@dataclass(frozen=True)
class IssueText:
    """A Task's text: an Issue's title, body and visible Comments (author and text, oldest first),
    and the Task's Notes (author and text, oldest first). A Local Task's has no number or url,
    and no Comments.
    """

    number: int | None
    url: str | None
    title: str
    body: str
    comments: tuple[tuple[str | None, str], ...]
    notes: tuple[tuple[str, str], ...] = ()

    def as_comments(self) -> list[dict[str, str | None]]:
        return [{"author": author, "text": text} for author, text in self.comments]

    def as_notes(self) -> list[dict[str, str]]:
        return [{"author": author, "text": text} for author, text in self.notes]


@dataclass(frozen=True)
class Approved:
    """The text of the Issue that the user was shown and approved."""

    title: str
    body: str
    comments: tuple[tuple[str | None, str], ...]
    notes: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_issue(cls, issue: Any) -> "Approved | None":
        """From the request's Issue, whose Comments carry `author` and `text`; None for none."""
        if issue is None:
            return None
        return cls(
            title=issue.title,
            body=issue.body or "",
            comments=tuple((c.author, c.text) for c in issue.comments),
            notes=tuple((n.author, n.text) for n in issue.notes),
        )


def read_open_issue(github: GitHub, repo: str, number: int) -> tuple[Issue, tuple[Comment, ...]]:
    """The open Issue and its visible Comments, with their times, as GitHub has them now.

    Raises UpstreamFailure if they can't be read, and RuleViolation if the Issue is not open.
    """
    try:
        snapshot = github.snapshot(repo, [number])
        issue = next((i for i in snapshot.open_issues if i.number == number), None)
        if issue is None:
            raise RuleViolation(
                "issue_not_open", f"Issue #{number} is not open, so no Run can begin on it."
            )
        comments = github.comments(repo, number, COMMENTS_TIME_LIMIT_SECONDS)
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error
    return issue, tuple(comments.visible)


def read_issue(github: GitHub, repo: str, number: int) -> IssueText:
    """The open Issue and its visible Comments as GitHub has them now, as text to approve.

    Raises UpstreamFailure if they can't be read, and RuleViolation if the Issue is not open.
    """
    issue, comments = read_open_issue(github, repo, number)
    return IssueText(
        number=issue.number,
        url=issue.url,
        title=issue.title,
        body=issue.body or "",
        comments=tuple((c.author, c.body) for c in comments),
    )


def check_approved(read: IssueText, approved: Approved | None) -> None:
    """Refuse unless the text cdeck read is exactly what was approved.

    Raises InvalidInput if nothing was approved, and RuleViolation if the text changed.
    """
    if approved is None:
        raise InvalidInput(
            "approval_required",
            "A Run needs the text of its Task that you approve.",
        )
    if (read.title, read.body, read.comments, read.notes) != (
        approved.title,
        approved.body,
        approved.comments,
        approved.notes,
    ):
        raise RuleViolation(
            "issue_changed",
            "The Task's text changed since you were shown it, so nothing was started. "
            "Look at it again and Dispatch again.",
        )
