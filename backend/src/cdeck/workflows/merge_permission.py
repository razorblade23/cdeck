"""Whether a Task's work may merge without you (ADR-0088): the one answer, which the Merge step,
Run children and the sheets all ask. Nothing is stored: it is worked out from the Project's switch
and rules as they are now.

The Task must be on a Track that allows it, and so must every Task whose work its branch took in,
at any depth: what a Combine step of any of its Runs combined, and what a Child Run of it was
stacked on. An untriaged Task is on no Track, so it does not merge. One exception: an untriaged
Child Task that a Run of its Parent Task made counts as the Parent Task.

Where something can't be told, such as the Track of a Task that is gone, the answer is no.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.board import task_numbers, track_workflow
from cdeck.board.models import Project, Task
from cdeck.workflows.combining import entries
from cdeck.workflows.created_tasks import CreatedTask
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_blockers import RunBlocker


@dataclass(frozen=True)
class Refusal:
    code: str  # no_repo, switch_off or track_off
    why: str = ""  # of track_off: which Task, and why its Track does not allow it


def refusal(
    db: Session,
    project: Project,
    task: Task,
    *,
    also: Iterable[int] = (),
    will_assess: bool = False,
) -> Refusal | None:
    """Why the Task's work may not merge without you, None if it may. `also` are Tasks whose work
    is to be taken into its branch. `will_assess` says that the Workflow asked about gives the
    Task an Assessment first: untriaged, it may then merge if any Track allows it.
    """
    if project.github_repo is None:
        return Refusal("no_repo")
    if not project.merge_without_you:
        return Refusal("switch_off")
    assert task.id is not None
    pending: list[int | None] = [task.id, *also]
    seen: set[int] = set()
    for task_id in pending:  # which grows as it is gone through
        if task_id in seen:
            continue
        found = None if task_id is None else db.get(Task, task_id)
        if found is None:
            return Refusal(
                "track_off",
                "The branch holds the work of a Task that is gone, so its Track can't be told.",
            )
        seen.add(found.id)  # type: ignore[arg-type]
        if not (will_assess and found.id == task.id and found.assessment is None):
            why = _why_not(db, project, found)
        elif any(rule.merge_without_you for rule in project.track_rules):
            why = None
        else:
            why = "No Track of this Project may merge without you."
        if why is not None:
            return Refusal("track_off", why)
        pending.extend(_taken_in(db, found.id))  # type: ignore[arg-type]
    return None


def _why_not(db: Session, project: Project, task: Task) -> str | None:
    judged = _judged_as(db, task)
    name = task_numbers.name(task.number)
    if judged is not task:
        name += f" is untriaged and counts as {task_numbers.name(judged.number)}, which"
    found = track_workflow.routed(judged, project)
    if found is None:
        return f"{name} is untriaged, so no Track lets it merge without you."
    if found.track.merge_without_you:
        return None
    return f"{name} is on the {found.track.name} Track, which may not merge without you."


def _judged_as(db: Session, task: Task) -> Task:
    """The Task whose Track counts for this one: itself, unless it is an untriaged Child Task that
    a Run of its Parent Task made, and so on up.
    """
    while task.assessment is None and task.parent_id is not None:
        made = db.exec(
            select(CreatedTask.id)
            .join(Run, col(Run.id) == col(CreatedTask.run_id))
            .where(CreatedTask.task_id == task.id, Run.task_id == task.parent_id)
        ).first()
        parent = None if made is None else db.get(Task, task.parent_id)
        if parent is None:
            break
        task = parent
    return task


def _taken_in(db: Session, task_id: int) -> list[int | None]:
    """The Tasks whose work the Task's Runs put on its branch, None for one that can't be told."""
    runs = db.exec(select(Run.id, Run.blocked_by_run_id).where(Run.task_id == task_id)).all()
    run_ids = [run_id for run_id, _ in runs]
    found: list[int | None] = []
    for output, combining in db.exec(
        select(Step.output, Step.combining).where(
            col(Step.run_id).in_(run_ids), Step.type == "combine"
        )
    ):
        for record in (output, combining):
            if isinstance(record, dict):
                # `held`: of a step whose merges may have stayed on a branch not put back.
                for key in ("combined", "held"):
                    found += [entry.get("task_id") for entry in entries(record.get(key))]
    rows = db.exec(
        select(RunBlocker.run_id, RunBlocker.blocked_by_run_id).where(
            col(RunBlocker.run_id).in_(run_ids)
        )
    ).all()
    for blocker_id in sorted({blocker_id for _, blocker_id in rows}):
        blocker = db.get(Run, blocker_id)  # None for one that is `run_blockers.GONE`
        found.append(None if blocker is None else blocker.task_id)
    # A first blocker with no row was deleted before `GONE` was kept: its id may be another Run's.
    if any(first is not None and (run_id, first) not in rows for run_id, first in runs):
        found.append(None)
    return found
