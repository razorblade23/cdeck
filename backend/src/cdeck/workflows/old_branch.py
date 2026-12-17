"""The old-branch warning on the page of an unfinished Run (ADR-0039): a blocker known to be
merged whose work the Task's own branch lacks, since a Task that has a branch keeps it as it is.

It is worked out from git as the page is read, with no lock held. The branch has the work if the
tip of the blocker's branch, or the commit its Pull request was merged as, is in its history. A
commit the local repository doesn't have is not in it. Where git can't say, there is no warning.
"""

from sqlmodel import Session, col, select

from cdeck.board.blockers import Blockers, TaskBlocker
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.git import Git, GitError
from cdeck.workflows.models import Run


def lacking_blockers(db: Session, git: Git, run: Run) -> list[Task]:
    """The blockers of the Run's Task that are in Done and known merged, whoever moved them, whose
    work its branch lacks. Known merged is recorded (a Pull request, or git's earlier check) or
    seen now: the branch's tip is in the default branch by the local refs, with no fetch. None
    for a Child Run, or a Task with no branch of its own.
    """
    task = db.get(Task, run.task_id)
    if run.parent_run_id is not None or task is None or task.worktree_branch is None:
        return []
    dropped = {b.id for b in Blockers.load(db, [task.project_id]).blockers_of(task.id) if b.wontfix}
    in_done = [
        t
        for t in db.exec(
            select(Task)
            .where(
                col(Task.id).in_(
                    select(TaskBlocker.blocker_id).where(col(TaskBlocker.task_id) == task.id)
                ),
                Task.column == "done",
            )
            .order_by(col(Task.id))
        )
        if t.id not in dropped
    ]
    if not in_done:
        return []
    directory = get_project(db, task.project_id).working_dir
    branch = task.worktree_branch
    wanted = [
        (
            t,
            t.worktree_branch,
            t.merge_commit,
            t.merged_pull_request_at is not None or t.branch_in_default,
        )
        for t in in_done
    ]
    db.rollback()  # git is asked with no transaction open
    try:
        refs = git.refs(directory)
        tip = refs.get(f"refs/heads/{branch}")
        if tip is None:
            return []
        lacking = []
        for t, their_branch, merge_commit, recorded in wanted:
            their_tip = refs.get(f"refs/heads/{their_branch or ''}")
            if not recorded and not _in_default(git, directory, their_tip):
                continue  # nothing says it was merged
            if their_tip is None and merge_commit is None:
                continue  # nothing to look for, so nothing to say
            if not _has(git, directory, tip, their_tip) and not _has(
                git, directory, tip, merge_commit
            ):
                lacking.append(t)
        return lacking
    except GitError:
        return []


def _in_default(git: Git, directory: str, tip: str | None) -> bool:
    """Whether the local refs have the branch's tip in the default branch, whoever moved the Task
    to Done; nothing is fetched.
    """
    return tip is not None and git.default_branch_holds(directory, tip)


def _has(git: Git, directory: str, tip: str, commit: str | None) -> bool:
    return commit is not None and git.commit_contains(directory, tip, commit)
