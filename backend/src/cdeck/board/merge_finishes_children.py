"""What the merge of a Parent Task's Pull request finishes below it (ADR-0036, ADR-0037).

The one Pull request of a Parent Task's branch holds the work its Combine steps put there. When it
is merged, the direct Child Tasks whose work a Completed Combine step of any of the Parent Task's
Runs put on that branch, and that were in the Pull request, are finished first, each as a Task whose
own Pull request was merged is (`merged_pull_requests.finish_for_merge`); the Parent Task then is,
if none is left open.

A Child Task was in the Pull request if it was combined before the merge: the commit it was
combined at is in the history of the commit the Pull request was merged at, where the repository
holds both, and otherwise the Combine step finished before the merge. One that left Done after the
merge, was left out, Cancelled or made later stays open.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task, as_utc
from cdeck.git import Git, GitError
from cdeck.github import MergedPullRequest
from cdeck.workflows.combining import entries
from cdeck.workflows.models import Run, Step


def children_in_pull_request(
    session: Session,
    git: Git,
    directory: str,
    parent: Task,
    merged: MergedPullRequest,
    in_done: bool = False,
) -> list[Task]:
    """The Child Tasks of the Parent Task that are not in Done and were in its merged Pull
    request, oldest first. With `in_done`, those in Done that have no merge recorded instead.
    """
    where = [Task.parent_id == parent.id]
    if in_done:
        where += [Task.column == "done", col(Task.merged_pull_request_at).is_(None)]
    else:
        where.append(col(Task.column) != "done")
    open_children = {child.id: child for child in session.exec(select(Task).where(*where))}
    if not open_children:
        return []
    found: set[int] = set()
    for step in _combine_steps(session, parent.id):
        output: dict[str, Any] = step.output if isinstance(step.output, dict) else {}
        for entry in entries(output.get("combined")):
            child = open_children.get(entry.get("task_id"))  # type: ignore[arg-type]
            if child is None or child.id in found or _left_done_after(child, merged):
                continue
            commit = entry.get("commit") or output.get("tip")
            if _combined_before(git, directory, step, commit, merged):
                found.add(child.id)
    return [open_children[task_id] for task_id in sorted(found)]


def _combine_steps(session: Session, task_id: int | None) -> list[Step]:
    return list(
        session.exec(
            select(Step)
            .join(Run, col(Run.id) == col(Step.run_id))
            .where(Run.task_id == task_id, Step.type == "combine", Step.state == "succeeded")
            .order_by(col(Step.id))
        )
    )


def _left_done_after(child: Task, merged: MergedPullRequest) -> bool:
    left = child.left_done_at
    return left is not None and as_utc(left) > merged.merged_at


def _combined_before(
    git: Git, directory: str, step: Step, commit: object, merged: MergedPullRequest
) -> bool:
    if isinstance(commit, str) and merged.head_commit:
        try:
            if git.has_commit(directory, merged.head_commit) and git.has_commit(directory, commit):
                return git.commit_contains(directory, merged.head_commit, commit)
        except GitError:
            pass  # as if the repository lacked them
    finished = step.finished_at
    return finished is not None and as_utc(finished) <= merged.merged_at
