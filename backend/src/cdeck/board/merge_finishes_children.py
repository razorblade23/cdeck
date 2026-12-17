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

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task, as_utc
from cdeck.git import Git, GitError
from cdeck.github import MergedPullRequest
from cdeck.workflows.combining import entries
from cdeck.workflows.models import Run, Step


@dataclass(frozen=True)
class Boundary:
    """Where a Combine step's work counts as held: in the history of `commit` where the repository
    has it, otherwise combined by `at`.
    """

    commit: str | None
    at: datetime


@dataclass(frozen=True)
class Combined:
    """A Child Task a Completed Combine step of its Parent Task's Runs combined, at `commit`."""

    child_id: int
    commit: str | None
    at: datetime | None  # when the step finished


def children_in_pull_request(
    session: Session, git: Git, directory: str, parent: Task, merged: MergedPullRequest
) -> list[Task]:
    """The Child Tasks of the Parent Task that are not in Done and were in its merged Pull
    request, oldest first.
    """
    open_children = {
        child.id: child
        for child in session.exec(
            select(Task).where(Task.parent_id == parent.id, col(Task.column) != "done")
        )
    }
    if not open_children:
        return []
    boundary = Boundary(merged.head_commit, merged.merged_at)
    found: set[int] = set()
    for entry in combined_by(session, parent.id):
        child = open_children.get(entry.child_id)
        if child is None or child.id in found or _left_done_after(child.left_done_at, boundary):
            continue
        if _combined_before(git, directory, entry, boundary):
            found.add(child.id)
    return [open_children[task_id] for task_id in sorted(found)]


def combined_by(session: Session, task_id: int | None) -> list[Combined]:
    """What the Completed Combine steps of the Task's Runs combined, in the order they finished."""
    combined: list[Combined] = []
    for step in _combine_steps(session, task_id):
        output: dict[str, Any] = step.output if isinstance(step.output, dict) else {}
        for entry in entries(output.get("combined")):
            child_id = entry.get("task_id")
            if isinstance(child_id, int):
                commit = entry.get("commit") or output.get("tip")
                combined.append(
                    Combined(
                        child_id,
                        commit if isinstance(commit, str) else None,
                        None if step.finished_at is None else as_utc(step.finished_at),
                    )
                )
    return combined


@dataclass(frozen=True)
class ChildInDone:
    id: int
    parent_id: int | None
    column: str
    left_done_at: datetime | None
    recorded: bool  # a merge into the default branch is recorded on it


@dataclass(frozen=True)
class FamilyRead:
    """The Child Tasks of a Project and what was combined into each Parent Task, read in one go
    so that git can then be asked with no transaction open.
    """

    tasks: dict[int, ChildInDone]
    combined: dict[int, list[Combined]]

    @classmethod
    def load(cls, session: Session, project_id: int) -> "FamilyRead":
        rows = session.exec(
            select(Task.id, Task.parent_id, Task.column, Task.left_done_at).where(
                Task.project_id == project_id
            )
        ).all()
        recorded = set(
            session.exec(
                select(Task.id).where(
                    Task.project_id == project_id,
                    col(Task.merged_pull_request_at).is_not(None),
                )
            )
        )
        tasks = {
            task_id: ChildInDone(task_id, parent_id, column, left, task_id in recorded)
            for task_id, parent_id, column, left in rows
        }
        parents = {t.parent_id for t in tasks.values() if t.parent_id is not None}
        return cls(tasks, {parent_id: combined_by(session, parent_id) for parent_id in parents})

    def done_in(self, git: Git, directory: str, parent_id: int, merged: Boundary) -> list[int]:
        """The ids of the Tasks in Done, with no merge recorded, below the Parent Task at any
        depth, whose work was in what the Parent Task held at the boundary: those it combined
        before, and what each of those had combined when it was.
        """
        found: list[int] = []
        seen: set[int] = set()

        def walk(parent: int, boundary: Boundary) -> None:
            for entry in self.combined.get(parent, []):
                child = self.tasks.get(entry.child_id)
                if child is None or child.parent_id != parent or child.id in seen:
                    continue
                if _left_done_after(child.left_done_at, boundary):
                    continue
                if not _combined_before(git, directory, entry, boundary):
                    continue
                seen.add(child.id)
                if child.column == "done" and not child.recorded:
                    found.append(child.id)
                walk(child.id, Boundary(entry.commit, entry.at or boundary.at))

        walk(parent_id, merged)
        return found


def _combine_steps(session: Session, task_id: int | None) -> list[Step]:
    return list(
        session.exec(
            select(Step)
            .join(Run, col(Run.id) == col(Step.run_id))
            .where(Run.task_id == task_id, Step.type == "combine", Step.state == "succeeded")
            .order_by(col(Step.id))
        )
    )


def _left_done_after(left_done_at: datetime | None, boundary: Boundary) -> bool:
    return left_done_at is not None and as_utc(left_done_at) > boundary.at


def left_done_after_merge(task: Task, merged: MergedPullRequest) -> bool:
    return _left_done_after(task.left_done_at, Boundary(merged.head_commit, merged.merged_at))


def _combined_before(git: Git, directory: str, entry: Combined, boundary: Boundary) -> bool:
    if entry.commit and boundary.commit:
        try:
            if git.has_commit(directory, boundary.commit) and git.has_commit(
                directory, entry.commit
            ):
                return git.commit_contains(directory, boundary.commit, entry.commit)
        except GitError:
            pass  # as if the repository lacked them
    return entry.at is not None and entry.at <= boundary.at
