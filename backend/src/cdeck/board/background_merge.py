"""A press of Merge, split so that it answers at once: `accept` does the quick checks and claims
the Task, and `carry_out` then does the merge itself, with a database session of its own, and
keeps what came of it in `merge_progress`. The rules of the merge are those of `merging`.

FastAPI runs `carry_out` after the answer is sent. The server gives a request only a few seconds
to end when it is told to stop, so the app waits for a working merge as it shuts down (`main`). A
wait for checks (`merge_waiting`) ends at once then, and merges nothing.
"""

import logging
import threading
from collections.abc import Callable

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import (
    merge_finishes_children,
    merge_progress,
    merge_waiting,
    merging,
    pull_requests,
    task_numbers,
)
from cdeck.board.errors import DomainError, InvalidInput, RuleViolation
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, deleted_by_hand
from cdeck.github import MERGE_METHODS, GitHub
from cdeck.session_host import SessionHost
from cdeck.workflows import occupancy

logger = logging.getLogger(__name__)


def accept(
    db: Session,
    git: Git,
    task_id: int,
    *,
    title: str,
    method: str | None,
    expected_head: str,
    new_pull_request: bool,
) -> int:
    """Claim the Task for a merge, and refuse the press for what can be told at once: a merge
    already working, what the board says, a branch that moved, and a title or method that can't
    be used. A refusal leaves no claim. Neither GitHub nor the assessment is asked. Returns the id
    of the Task's Project.
    """
    lock_out_other_changes(db)
    merges = merge_progress.of(db.get_bind())
    task = get_task(db, task_id)
    project_id = task.project_id
    # Claimed with changes locked out, before the merge is assessed, so no Run slips in. Not
    # where a Run is unfinished: that one must go on, and the press is refused below.
    claimed = task_id not in occupancy.unfinished_task_ids(db)
    # Their own Runs don't refuse the merge, but none may begin on them: it would be Cancelled.
    combined = {c.child_id for c in merge_finishes_children.combined_by(db, task_id)}
    earlier = merges.claim(task, combined) if claimed else None
    try:
        standing = pull_requests.read_standing(db, task_id)  # ends the transaction
        _check(git, task_id, standing, title, method, expected_head, new_pull_request)
    except BaseException:
        if claimed:
            merges.release(task_id, earlier)
        raise
    return project_id


def _check(
    git: Git,
    task_id: int,
    standing: pull_requests.Standing,
    title: str,
    method: str | None,
    expected_head: str,
    new_pull_request: bool,
) -> None:
    branch, worktree = standing.branch, standing.worktree
    if standing.repo is None and (branch is None or worktree is None):
        raise RuleViolation(
            "project_without_repo", "This Task's Project has no GitHub repo.", task_id=task_id
        )
    if standing.repo is not None:  # a Local merge has no title or method
        if method is not None and method not in MERGE_METHODS:
            raise InvalidInput("merge_method_unknown", f"{method!r} is not a merge method.")
        if new_pull_request and not title.strip():
            raise InvalidInput("pull_request_title_missing", "A Pull request needs a title.")
    reason = pull_requests.board_reason(standing)
    if reason is None and worktree is not None and deleted_by_hand(worktree):
        reason = pull_requests.WORKTREE_GONE
    if reason is not None:
        raise RuleViolation("unavailable", reason, task_id=task_id)
    assert branch is not None and worktree is not None
    try:
        head = git.branch_head(worktree, branch)
    except GitError as error:
        raise RuleViolation(
            "unavailable", f"Could not read the branch {branch}: {error}", task_id=task_id
        ) from error
    if head != expected_head:
        raise merging.branch_moved(task_id)


def carry_out(
    engine: Engine,
    git: Git,
    github: GitHub,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    *,
    title: str,
    body: str,
    method: str | None,
    expected_head: str,
    skip_checks: bool,
    pacing: merge_waiting.Pacing,
    stopping: threading.Event,
) -> None:
    """Merge the claimed Task. Whatever happens ends as progress that says so, which releases
    the Task.
    """
    merges = merge_progress.of(engine)

    def assessed(found: merging.Assessment) -> None:
        merges.update(
            task_id,
            mode=_mode(found),
            draft=bool(found.pull_request and found.pull_request.draft),
            target_branch=found.target,
            pushes=found.pushes,
        )
        changed()

    try:
        with Session(engine) as db:
            name = task_numbers.name_of(db, task_id)
            project = get_project(db, get_task(db, task_id).project_id)
            waits = project.wait_for_checks and not skip_checks
            db.commit()

            def await_checks(
                found: merging.Assessment, prepared: merging.Prepared
            ) -> tuple[merging.Assessment, merging.Prepared]:
                return merge_waiting.wait_for_checks(
                    db,
                    git,
                    github,
                    task_id,
                    found,
                    prepared,
                    pacing=pacing,
                    stopping=stopping,
                    changed=changed,
                )

            try:
                outcome = merging.merge_by_hand(
                    db,
                    git,
                    github,
                    host,
                    changed,
                    task_id,
                    title=title,
                    body=body,
                    method=method,
                    expected_head=expected_head,
                    on_assessed=assessed,
                    await_checks=await_checks if waits else None,
                )
            except DomainError as error:
                logger.warning("The merge of %s did not go through: %s", name, error.message)
                merges.update(task_id, state="failed", reason=error.reason, message=error.message)
            else:
                merges.update(task_id, state="merged", result=outcome)
    except Exception:
        logger.exception("Merging the Task with id %s failed", task_id)
    finally:
        if merges.working(task_id):  # an exception nothing above expected
            merges.update(
                task_id,
                state="failed",
                reason="merge_failed",
                # the words the page gives a request that failed like this
                message=f"POST /api/tasks/{task_id}/merge failed: 500",
            )
        changed()


def _mode(found: merging.Assessment) -> str:
    """What a press does with the assessed branch, as the dialog names it."""
    if found.merged is not None:
        return "finish"
    if found.local:
        return "merge-local"
    return "merge-open" if found.pull_request is not None else "merge-new"
