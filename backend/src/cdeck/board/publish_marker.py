"""What tells an Issue that cdeck made from a Local Task (ADR-0036: Publish as Issue).

A hidden marker ends the body of the Issue. It is how a second try finds the Issue an earlier one
made but did not get to Link, and how Sync knows to leave that Issue alone until it is Linked.
Depends only on the models, so that Sync can use it.
"""

import hashlib
import json
import re
from collections.abc import Iterable

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.github import Issue

MARKER_START = "<!-- cdeck publish "

# `T-42` means nothing on GitHub; `@name` and `@org/team` notify people or groups there.
_TASK_REFERENCE = re.compile(r"(?<![\w-])T-\d+\b")
_MENTION = re.compile(r"(?<![\w@`])@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:/[\w.-]+)?")


def marker_for(task: Task) -> str:
    """The marker of the Task. Its creation time is part of it, so that another cdeck's Task with
    the same number is never taken for it.
    """
    # Without a zone: SQLite hands the time back without one.
    created = task.created_at.replace(tzinfo=None).isoformat(timespec="microseconds")
    return f"{MARKER_START}task={task.id} created={created} -->"


def body_to_send(task: Task) -> str:
    """The body of the Issue as created: the Task's body, as written, then the marker."""
    marker = marker_for(task)
    return f"{task.body.rstrip()}\n\n{marker}" if task.body and task.body.strip() else marker


def differs_from(task: Task, issue: Issue) -> bool:
    """Whether the title or body of an Issue an earlier try made is not the Task's own."""

    def plain(text: str | None) -> str:
        return (text or "").replace("\r\n", "\n").strip()

    return plain(issue.title) != plain(task.title) or plain(issue.body) != plain(body_to_send(task))


def digest_of(task: Task, repo: str, earlier: Issue | None) -> str:
    """What a preview shows, as one string: a Publish carries it, and is refused if it differs
    from the one worked out again, which means the text, the repo or the Issue an earlier try
    made changed since.
    """
    existing = [earlier.number, earlier.title, earlier.body or ""] if earlier else None
    text = json.dumps([repo.casefold(), task.title, task.body or "", existing])
    return hashlib.sha256(text.encode()).hexdigest()


def mentions_in(text: str) -> list[str]:
    """The `@` mentions in the text, each once, in order of appearance."""
    return list(dict.fromkeys(_MENTION.findall(text)))


def task_references_in(text: str) -> list[str]:
    """The `T-42` references in the text, each once, in order of appearance."""
    return list(dict.fromkeys(_TASK_REFERENCE.findall(text)))


def published_from(task: Task, issues: Iterable[Issue]) -> Issue | None:
    """The Issue among these that was made from the Task, if one was."""
    marker = marker_for(task)
    return next((issue for issue in issues if marker in (issue.body or "")), None)


def numbers_of_unlinked_publications(
    session: Session, project_id: int, issues: Iterable[Issue]
) -> set[int]:
    """The numbers of these Issues that were made from a Local Task of the Project and are not
    Linked to it yet. Sync leaves them be, so that the Task is Linked rather than a second made.
    """
    marked = [issue for issue in issues if MARKER_START in (issue.body or "")]
    if not marked:
        return set()
    local = session.exec(
        select(Task).where(Task.project_id == project_id, col(Task.issue_number).is_(None))
    ).all()
    markers = [marker_for(task) for task in local]
    return {
        issue.number for issue in marked if any(marker in (issue.body or "") for marker in markers)
    }
