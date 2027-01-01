"""Approval (ADR-0013): what lets a Run begin on a Linked Task is the text of its Issue, as you
saw it when you Dispatched. The Issue is hostile text, so cdeck reads it from GitHub, and if it
is not exactly what you approved, it refuses. What it read, and you approved, is the Run's copy.

A Task's Notes belong to that text, on a Linked Task and on a Local one, whose whole text they
and its title and body are. A Note is text an Agent may have written, like a Comment. Each Note's
Category and Superseded mark are part of it too (ADR-0084).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.github import ClosedIssue, Comments, GitHub, GitHubError, Issue

COMMENTS_TIME_LIMIT_SECONDS = 20


class HeldNote(NamedTuple):
    """A Note as it is shown, approved and held by a Run. `id` is the Note's number, `category` is
    None for a plain one, and `superseded_by` names what superseded it (`Note 245` or `T-99`), None
    for a current one. A Run begun before these were held has only `author` and `text`.
    """

    author: str
    text: str
    id: int | None = None
    category: str | None = None
    superseded_by: str | None = None


def same_notes(read: Sequence[HeldNote], held: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the Notes as read are those a Run holds, going only by what it holds of each, so
    that a Run holding less is not taken for changed.
    """
    return len(read) == len(held) and all(
        all(getattr(note, name) == value for name, value in one.items())
        for note, one in zip(read, held, strict=True)
    )


@dataclass(frozen=True)
class TaskText:
    """A Task's text: an Issue's title, body and visible Comments (author and text, oldest first),
    and the Task's Notes (oldest first, Superseded ones included). A Local Task's has no number or
    url, and no Comments. `comments_read` is what an Issue's Comments were read as, with their times
    and how many are hidden; it is not part of the text.
    """

    number: int | None
    url: str | None
    title: str
    body: str
    comments: tuple[tuple[str | None, str], ...]
    notes: tuple[HeldNote, ...] = ()
    comments_read: Comments | None = field(default=None, compare=False)

    def as_comments(self) -> list[dict[str, str | None]]:
        return [{"author": author, "text": text} for author, text in self.comments]

    def as_notes(self) -> list[dict[str, Any]]:
        return [note._asdict() for note in self.notes]


@dataclass(frozen=True)
class Approved:
    """The text of the Issue that the user was shown and approved."""

    title: str
    body: str
    comments: tuple[tuple[str | None, str], ...]
    notes: tuple[HeldNote, ...] = ()

    @classmethod
    def from_issue(cls, issue: Any) -> "Approved | None":
        """From the request's Issue, whose Comments carry `author` and `text`; None for none."""
        if issue is None:
            return None
        return cls(
            title=issue.title,
            body=issue.body or "",
            comments=tuple((c.author, c.text) for c in issue.comments),
            notes=tuple(
                HeldNote(n.author, n.text, n.id, n.category, n.superseded_by) for n in issue.notes
            ),
        )


def read_open_issue(
    github: GitHub, repo: str, number: int, *, by_number: bool = False
) -> tuple[Issue, Comments]:
    """The open Issue and its Comments, with their times, as GitHub has them now.
    `by_number` reads that one Issue, which is quicker than finding it among all the open ones.

    Raises UpstreamFailure if they can't be read, and RuleViolation if the Issue is not open.
    """
    try:
        if by_number:
            issue = github.issue(repo, number)
        else:
            snapshot = github.snapshot(repo, [number])
            issue = next((i for i in snapshot.open_issues if i.number == number), None)
        if issue is None or isinstance(issue, ClosedIssue):
            raise RuleViolation(
                "issue_not_open", f"Issue #{number} is not open, so no Run can begin on it."
            )
        comments = github.comments(repo, number, COMMENTS_TIME_LIMIT_SECONDS)
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error
    return issue, comments


def read_issue(github: GitHub, repo: str, number: int, *, by_number: bool = False) -> TaskText:
    """The open Issue and its visible Comments as GitHub has them now, as text to approve.

    Raises UpstreamFailure if they can't be read, and RuleViolation if the Issue is not open.
    """
    return text_of(*read_open_issue(github, repo, number, by_number=by_number))


def text_of(issue: Issue, comments: Comments) -> TaskText:
    """An open Issue and its Comments, as read, as text to approve."""
    return TaskText(
        number=issue.number,
        url=issue.url,
        title=issue.title,
        body=issue.body or "",
        comments=tuple((c.author, c.body) for c in comments.visible),
        comments_read=comments,
    )


def required() -> InvalidInput:
    """Why nothing is done for a text that was not approved."""
    return InvalidInput("approval_required", "A Run needs the text of its Task that you approve.")


def check_approved(read: TaskText, approved: Approved | None) -> None:
    """Refuse unless the text cdeck read is exactly what was approved.

    Raises InvalidInput if nothing was approved, and RuleViolation if the text changed.
    """
    if approved is None:
        raise required()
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
