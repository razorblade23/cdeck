"""Linking: tying a Local Task to an open Issue in its Project by hand."""

from sqlmodel import Session

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import ensure_not_archived, get_project, require_repo, same_repo
from cdeck.board.session_guards import live_task_ids
from cdeck.board.tasks import get_task, link_issue
from cdeck.board.unlinking import linked_tasks
from cdeck.db import lock_out_other_changes
from cdeck.github import GitHub, GitHubError, Issue
from cdeck.session_host import SessionHost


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


def _ensure_removes_no_session(
    session: Session, host: SessionHost, project_id: int, number: int
) -> None:
    """Refuse a link whose removal of the Task now holding the Issue would orphan a Session or a
    Worktree. One deleted by hand counts until it is forgotten.
    """
    holders = [t for t in linked_tasks(session, project_id) if t.issue_number == number]
    if not holders:
        return  # nothing would be removed, so the Sessions don't matter
    for holder in holders:
        if holder.worktree_path is not None:
            raise RuleViolation(
                "link_would_remove_worktree",
                f"Linking would delete the Task {holder.title!r}, which has a Worktree at "
                f"{holder.worktree_path}. Remove the Worktree first.",
                task_id=holder.id,
                task_title=holder.title,
                issue_number=number,
                worktree=holder.worktree_path,
            )
    live = live_task_ids(host)
    for holder in holders:
        if holder.id in live:
            raise RuleViolation(
                "link_would_remove_session",
                f"Linking would remove the Task {holder.title!r}, which has a live Session. "
                "Stop it first.",
                task_id=holder.id,
                task_title=holder.title,
                issue_number=number,
                attach_command=host.attach_command(holder.id),
            )


def link_task(
    session: Session, github: GitHub, host: SessionHost, task_id: int, number: int
) -> Task:
    """Link a Local Task to the open Issue `number` in its Project's repo.

    A Task already holding the Issue is removed, so it must have no live Session and no Worktree.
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
    _ensure_removes_no_session(session, host, task.project_id, issue.number)
    link_issue(session, task, issue)
    session.commit()
    session.refresh(task)
    return task
