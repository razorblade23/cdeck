"""Linking: tying a Local Task to an open Issue in its Project by hand."""

from sqlmodel import Session

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import ensure_not_archived, get_project, require_repo, same_repo
from cdeck.board.tasks import get_task, link_issue
from cdeck.db import lock_out_other_changes
from cdeck.github import GitHub, GitHubError, Issue


def _linkable(session: Session, task_id: int) -> tuple[Task, str]:
    """The Task and its Project's repo, if the Task can be linked to an Issue there."""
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


def _open_issue(github: GitHub, repo: str, number: int) -> Issue:
    """Read the open Issue `number`, refusing any number that isn't one."""
    not_found = InvalidInput("issue_not_found", f"#{number} is not an Issue in {repo}.")
    if number < 1:  # no Issue has such a number, so there is nothing to ask GitHub
        raise not_found
    try:
        snapshot = github.snapshot(repo, {number})
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error
    for issue in snapshot.open_issues:
        if issue.number == number:
            return issue
    if any(issue.number == number for issue in snapshot.closed):
        raise RuleViolation("issue_closed", f"Issue #{number} is closed.", issue_number=number)
    raise not_found


def link_task(session: Session, github: GitHub, task_id: int, number: int) -> Task:
    """Link a Local Task to the open Issue `number` in its Project's repo.

    A refusal changes nothing.
    """
    _, repo = _linkable(session, task_id)
    session.commit()  # no transaction stays open while GitHub is read
    issue = _open_issue(github, repo, number)
    # Checked again: the Task or its Project may have changed while GitHub was read. A Sync, a
    # Project edit or another link must not come between this check and the write.
    lock_out_other_changes(session)
    task, repo_now = _linkable(session, task_id)
    if not same_repo(repo_now, repo):
        raise RuleViolation(
            "project_repo_changed",
            "The Project's GitHub repo changed while the Issue was read. Try again.",
            project_id=task.project_id,
        )
    link_issue(session, task, issue)
    session.commit()
    session.refresh(task)
    return task
