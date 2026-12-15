"""Finishing a Task: moving it to Done, as `cdeck task finish`, optionally as `wontfix`.

It never ends a Session. It is refused while a Session other than the caller's own is live on
the Task, so that nobody's work is pulled from under them. Finishing from the Task's own Session
is allowed, and that Session goes on.
"""

from collections.abc import Callable

from sqlmodel import Session

from cdeck.board import labels
from cdeck.board.authors import Author
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.tasks import place_task
from cdeck.board.worktrees import remove_done_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.session_host import SessionHost


def finish_task(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    *,
    wontfix: bool,
    author: Author,
    caller_session: int | None,
) -> Task:
    lock_out_other_changes(session)  # no Session may start before the Task is Done
    task = get_task(session, task_id)
    ensure_not_archived(get_project(session, task.project_id))
    if task_id in live_task_ids(host) and caller_session != task_id:
        raise RuleViolation(
            "session_live",
            f"Another Session is live on T-{task_id}, so it is not finished. "
            "Finish it from that Session, or stop that Session first.",
        )
    moved = task.column != "done"
    if moved:
        place_task(session, task, "done")
    if wontfix:
        labels.put_label(session, task_id, "wontfix", author.value)
    session.commit()
    if moved:
        remove_done_worktree(session, host, git, changed, task_id)
    return get_task(session, task_id)
