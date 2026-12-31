"""Run Next: one confirmation Dispatches every Task of a Project's Next Column, in Card order
(ADR-0062).

The plan is worked out here from the board: which Tasks are Dispatched, with the Workflow each
`▷ Run` would begin, and which are left out and why. Confirming is the Approval of one Dispatch
per ticked Task, for the text it showed. Nothing is recorded of the Runs as a group.
"""

import hashlib
import json
from collections.abc import Collection
from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board import blockers as blocker_rules
from cdeck.board import task_numbers, tasks, track_workflow
from cdeck.board.errors import DomainError, InvalidInput, RuleViolation
from cdeck.board.models import Project
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.task_tree import TaskTree
from cdeck.board.workflow_listing import validation_context
from cdeck.github import GitHub
from cdeck.workflows import approval, files, task_text
from cdeck.workflows.occupancy import unfinished_task_ids
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.run_children import LeftOut
from cdeck.workflows.runs import Runs


@dataclass(frozen=True)
class PlannedTask:
    """A Task to Dispatch, with the Workflow its own `▷ Run` would begin and the text it holds."""

    task_id: int
    issue_number: int | None
    title: str
    workflow_id: str
    workflow_name: str
    rule_place: int | None  # the place of the Track rule that matched; None while untriaged
    rule_name: str | None
    waits: bool  # its Run waits in the Queue for its blockers
    text: approval.TaskText
    document: dict | None  # the Workflow file's content, as a Dispatch would hold it


@dataclass(frozen=True)
class Plan:
    tasks: list[PlannedTask]  # in Card order
    left_out: list[LeftOut]  # in Card order
    digest: str


@dataclass(frozen=True)
class Failure:
    task_id: int
    title: str
    reason: str
    message: str


@dataclass(frozen=True)
class Begun:
    run_ids: list[int]  # in the order they began
    failed: Failure | None  # the Task whose Dispatch failed; those after it were not begun


# The codes of a Task left out. Those Run children has for the same reason are spelled as it does.
UNFINISHED_RUN = "unfinished_run"
PARENT_TASK = "parent_task"
ISSUE_UNREADABLE = "issue_unreadable"
# Run Next's own code for a Task on the `human` Track; `▷ Run` itself refuses it `track_human`.
HUMAN_TRACK = "human_track"


def _digest(planned: list[PlannedTask], left_out: list[LeftOut]) -> str:
    shown = {
        "tasks": [
            {
                "task": t.task_id,
                "place": place,
                "workflow": t.workflow_id,
                "waits": t.waits,
                "document": t.document,
                "text": task_text.held_text(t.text),
            }
            for place, t in enumerate(planned)
        ],
        "left_out": [[o.task_id, o.reason] for o in left_out],
    }
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()


def preview(
    db: Session, github: GitHub, read_paths: ReadPathPolicy, project_id: int
) -> tuple[Project, Plan]:
    """The Project and what Run Next would Dispatch now. The Issues of Linked Tasks are read from
    GitHub.
    """
    project = get_project(db, project_id)
    cards = tasks.next_cards(db, project_id)
    running = unfinished_task_ids(db)
    context = validation_context(db, read_paths)
    graph = blocker_rules.Blockers.load(db, [project_id])
    tree = TaskTree.load(db, [project_id])
    cache: dict[str, files.WorkflowFile | None] = {}
    planned: list[PlannedTask] = []
    left_out: list[LeftOut] = []
    for task in cards:
        assert task.id is not None
        if task.id in running:
            left_out.append(
                LeftOut(task.id, task.title, UNFINISHED_RUN, "It has an unfinished Run.")
            )
            continue
        if tree.counted_children(task.id):
            left_out.append(
                LeftOut(
                    task.id,
                    task.title,
                    PARENT_TASK,
                    "It is a Parent Task with Child Tasks: Run children carries those out.",
                )
            )
            continue
        pick = track_workflow.resolve(task, project, context, cache)
        if pick.workflow_id is None:
            assert pick.refusal_code is not None and pick.refusal_reason is not None
            code = HUMAN_TRACK if pick.refusal_code == "track_human" else pick.refusal_code
            left_out.append(LeftOut(task.id, task.title, code, pick.refusal_reason))
            continue
        try:
            text = task_text.read(db, github, task)
        except DomainError as error:
            left_out.append(LeftOut(task.id, task.title, ISSUE_UNREADABLE, error.message))
            continue
        rule = track_workflow.routed(task, project)
        workflow = cache[pick.workflow_id]
        planned.append(
            PlannedTask(
                task_id=task.id,
                issue_number=task.issue_number,
                title=task.title,
                workflow_id=pick.workflow_id,
                workflow_name=pick.workflow_name or pick.workflow_id,
                rule_place=rule.place if rule else None,
                rule_name=rule.track.name if rule else None,
                waits=bool(graph.holding(task.id)),
                text=text,
                document=workflow.document if workflow else None,
            )
        )
    assert project.id == project_id
    return project, Plan(planned, left_out, _digest(planned, left_out))


def begin(
    runs: Runs,
    db: Session,
    github: GitHub,
    read_paths: ReadPathPolicy,
    project_id: int,
    task_ids: Collection[int],
    digest: str,
) -> Begun:
    """Dispatch the ticked Tasks the preview showed with this digest, one after another in Card
    order, each as its own `▷ Run` would, on the text shown.

    Raises RuleViolation `plan_changed` if what was shown is not what is now, and InvalidInput if
    a Task is not among those shown, or none is ticked; nothing is begun then. A Dispatch that
    fails stops the rest: the Runs already begun stay, and the failure names its Task.
    """
    ensure_not_archived(get_project(db, project_id))
    _, plan = preview(db, github, read_paths, project_id)
    if plan.digest != digest:
        raise RuleViolation(
            "plan_changed",
            "Next, its Tasks or their text changed since you were shown them, so nothing was "
            "started. Look at them again.",
        )
    ticked = set(task_ids)
    shown = {t.task_id for t in plan.tasks}
    if unknown := sorted(ticked - shown):
        raise InvalidInput(
            "invalid_input",
            f"{task_numbers.name_of(db, unknown[0])} is not among the Tasks that Run Next "
            "would run.",
        )
    if not ticked:
        raise InvalidInput("invalid_input", "No Task is ticked.")
    begun: list[int] = []
    for planned in (t for t in plan.tasks if t.task_id in ticked):
        approved = approval.Approved(
            planned.text.title,
            planned.text.body,
            planned.text.comments,
            planned.text.notes,
        )
        try:
            begun.append(
                runs.dispatch(db, github, planned.task_id, planned.workflow_id, approved, None)
            )
        except DomainError as error:
            db.rollback()
            return Begun(
                begun, Failure(planned.task_id, planned.title, error.reason, error.message)
            )
    return Begun(begun, None)
