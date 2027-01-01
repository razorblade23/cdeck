"""Publish as Issue: creating an Issue from a Local Task, after a preview, and Linking the Task to
it (ADR-0036).

Only the title and body go to GitHub, and the Issue's own text replaces the Task's from then on.
Where an earlier try made an Issue whose text is not the Task's, the preview shows the Issue's text
as what the Task will have, and Publishing keeps the Task's own as a Note by cdeck before Linking.
The Task keeps everything else, and the Issue's labels are not copied over its Labels. A hidden
marker ends the body (`publish_marker`), so a try that stopped between creating the Issue and
Linking it is finished by the next, which finds the Issue by it and creates no second.

The whole of a Publish takes a Sync's turn, so that no Sync can read the new Issue before it is
Linked and make a Task of it.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board import note_marks, publish_marker
from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Note, Task
from cdeck.board.projects import ensure_not_archived, get_project, require_repo, same_repo
from cdeck.board.sync import hold_sync_turn
from cdeck.board.tasks import get_task, link_issue
from cdeck.db import lock_out_other_changes
from cdeck.github import GitHub, GitHubError, Issue


@dataclass(frozen=True)
class Preview:
    """Exactly what Publishing would send, for the user to read first."""

    repo: str
    title: str
    body: str
    digest: str
    mentions: list[str]  # `@name` in the text, which would notify somebody on GitHub
    task_references: list[str]  # `T-42` in the text, which means nothing there
    existing_issue_number: int | None  # an Issue an earlier try made, which Publishing Links
    replaces_text: (
        bool  # its text is not the Task's: title and body are the Issue's, kept as a Note
    )


def _publishable(session: Session, task_id: int) -> tuple[Task, str]:
    """The Task and its Project's repo, if the Task can be Published."""
    task = get_task(session, task_id)
    if task.issue_number is not None:
        raise RuleViolation(
            "task_already_linked",
            f"This Task is already linked to issue #{task.issue_number}.",
            issue_number=task.issue_number,
        )
    project = get_project(session, task.project_id)
    ensure_not_archived(project)
    return task, require_repo(project)


def _earlier_issue(github: GitHub, repo: str, task: Task) -> Issue | None:
    """The open Issue an earlier try made from the Task, if there is one."""
    try:
        snapshot = github.snapshot(repo, set())
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error
    return publish_marker.published_from(task, snapshot.open_issues)


def _preview_of(task: Task, repo: str, earlier: Issue | None) -> Preview:
    replaces = earlier is not None and publish_marker.differs_from(task, earlier)
    if earlier is not None and replaces:
        title, body = earlier.title, earlier.body or ""
    else:
        title, body = task.title, publish_marker.body_to_send(task)
    text = f"{title}\n{body}"
    return Preview(
        repo=repo,
        title=title,
        body=body,
        digest=publish_marker.digest_of(task, repo, earlier),
        mentions=publish_marker.mentions_in(text),
        task_references=publish_marker.task_references_in(text),
        existing_issue_number=earlier.number if earlier is not None else None,
        replaces_text=replaces,
    )


def preview_publish(session: Session, github: GitHub, task_id: int) -> Preview:
    """What Publishing the Local Task would send. Nothing is written anywhere."""
    task, repo = _publishable(session, task_id)
    session.commit()  # no transaction stays open while GitHub is read
    earlier = _earlier_issue(github, repo, get_task(session, task_id))
    task, _ = _publishable(session, task_id)
    return _preview_of(task, repo, earlier)


def publish_task(session: Session, github: GitHub, task_id: int, digest: str) -> Task:
    """Create an Issue from the Local Task and Link the Task to it, if `digest` is that of the
    preview of the Task as it is now. Otherwise nothing is done and the preview is to be shown
    again. A Task whose Issue was made by an earlier try is Linked to it, and no other is made.
    """
    task, repo = _publishable(session, task_id)
    project_id = task.project_id
    session.commit()
    with hold_sync_turn(project_id, repo):
        task, repo = _publishable(session, task_id)
        earlier = _earlier_issue(github, repo, task)
        preview = _preview_of(task, repo, earlier)
        if preview.digest != digest:
            raise RuleViolation(
                "preview_outdated",
                "The Task's title or body, or what is on GitHub, changed since the preview was "
                "shown. Read the preview again.",
                digest=preview.digest,
            )
        if earlier is None:
            title, body = task.title, preview.body
            session.commit()  # no transaction stays open while GitHub is written
            try:
                number = github.create_issue(repo, title, body)
            except GitHubError as error:
                raise UpstreamFailure("github_unwritable", str(error)) from error
            issue = Issue(
                number, title, body, (), f"https://github.com/{repo}/issues/{number}"
            )  # what GitHub now holds
        else:
            issue = earlier
        lock_out_other_changes(session)
        task, repo_now = _publishable(session, task_id)
        if not same_repo(repo_now, repo):
            raise RuleViolation(
                "project_repo_changed",
                f"The Project's GitHub repo changed while Issue #{issue.number} was made in "
                f"{repo}. Publish again to Link it, or change the repo back.",
                project_id=task.project_id,
            )
        if preview.replaces_text:
            session.add(
                Note(task_id=task.id, author=note_marks.CDECK, text=_kept_text(task, issue))
            )
        link_issue(session, task, issue, copy_labels=False)
        task.links_read = True  # a new Issue has no links, and the Task's own stay
        session.add(task)
        session.commit()
        session.refresh(task)
        return task


def _kept_text(task: Task, issue: Issue) -> str:
    """The Task's own text, as a Note, before the Issue's replaces it."""
    body = (task.body or "").strip()
    return (
        f"This Task was Linked to Issue #{issue.number}, which an earlier try of Publish made "
        f"with other text. Its own text before that:\n\n{task.title}"
        + (f"\n\n{body}" if body else "")
    )
