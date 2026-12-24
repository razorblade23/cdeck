"""Parallel work: the other unfinished Tasks of a Task's Project and what their branches change
(ADR-0068), as `{{ parallel_work }}` tells it. The Run page's Evidence looks for Conflicts among
the branches of the same Tasks.
"""

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError

MAX_TASKS = 30
MAX_FILES_PER_TASK = 40


def other_tasks(db: Session, task: Task) -> list[Task]:
    """The other Tasks of the Task's Project that are not Done and have a Worktree branch, by
    number.
    """
    query = (
        select(Task)
        .where(
            Task.project_id == task.project_id,
            Task.id != task.id,
            Task.column != "done",
            col(Task.worktree_branch).is_not(None),
        )
        .order_by(col(Task.number))
    )
    return list(db.exec(query))


def parallel_work(db: Session, git: Git, task: Task, project: Project) -> str:
    """One `T-<number> <title>: <files>` line for each of the other Tasks whose branch holds
    commits the default branch lacks and the Task's own branch doesn't contain. It never fails:
    what git can't read is said in the line.
    """
    others = [(t.number, t.title, t.worktree_branch or "") for t in other_tasks(db, task)]
    work: dict[str, list[str] | None] = {}
    if others:
        branches = [branch for _, _, branch in others]
        try:
            work = git.unmerged_work(project.working_dir, task.worktree_branch, branches)
        except GitError:
            work = dict.fromkeys(branches)
    lines = [
        f"T-{number} {title}: {_files(work[branch])}"
        for number, title, branch in others
        if branch in work
    ]
    if len(lines) > MAX_TASKS:
        lines = [*lines[:MAX_TASKS], f"and {len(lines) - MAX_TASKS} more"]
    return "\n".join(lines) or "(no parallel work)"


def _files(files: list[str] | None) -> str:
    if files is None:
        return "(files unknown)"
    if not files:
        return "(no files changed)"
    named = files[:MAX_FILES_PER_TASK]
    if len(files) > len(named):
        named.append(f"and {len(files) - len(named)} more")
    return ", ".join(named)
