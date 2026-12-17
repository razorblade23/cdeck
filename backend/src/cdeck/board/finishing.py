"""Finishing a Task: moving it to Done, as `cdeck task finish`, optionally as `wontfix`.

It never ends a Session. It is refused while a Session other than the caller's own is live on
the Task, so that nobody's work is pulled from under them. Finishing from the Task's own Session
is allowed, and that Session goes on. An Agent may not finish a Task with an unfinished Run,
which finishing cancels: that is for you to decide.

A Task with open Child Tasks is finished only once `children` says to finish them as `wontfix`,
which an Agent may not say (see `parent_rules.settle_children`).
"""

from collections.abc import Callable

from sqlmodel import Session

from cdeck.board import claims, labels, merge_check, parent_rules
from cdeck.board.authors import Author
from cdeck.board.errors import Forbidden, RuleViolation
from cdeck.board.models import Task
from cdeck.board.parent_rules import ChildrenAnswer, ParentFinish
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.tasks import place_task
from cdeck.board.worktrees import remove_done_worktree
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.session_host import SessionHost
from cdeck.workflows import cancelling


def finish_task(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    *,
    wontfix: bool,
    children: ChildrenAnswer | None = None,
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
    run = cancelling.unfinished_run_of(session, task_id)
    if run is not None and author is Author.AGENT and task.column != "done":
        raise Forbidden(
            "agent_forbidden",
            f"An Agent may not finish T-{task_id} while its Run {run.id} is unfinished "
            f"({run.state}), as finishing would cancel it; only you can.",
        )
    claims.refuse_other_holder(
        session, claims.keys_of(host), task_id, author=author, caller_session=caller_session
    )
    moved = task.column != "done"
    finished: list[int] = []
    if moved:
        finished = parent_rules.settle_children(
            session,
            task,
            ParentFinish(host, children),
            lambda db, child: place_task(db, child, "done", by_user=author is Author.USER),
            author=author,
        )
        place_task(session, task, "done", by_user=author is Author.USER)
    if wontfix:
        labels.put_label(session, task_id, labels.WONTFIX, author.value)
    session.commit()
    if moved:
        if author is Author.AGENT:  # only an Agent's finish leaves work that may be unmerged
            merge_check.check(session, git, task.project_id, [task_id, *finished])
        for done_id in (task_id, *finished):
            remove_done_worktree(session, host, git, changed, done_id)
    return get_task(session, task_id)
