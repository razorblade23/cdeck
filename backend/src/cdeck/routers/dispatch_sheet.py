"""What the Dispatch sheet and the Card show of Runs, beyond what the Runs themselves hold."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, col, select

from cdeck.board import blockers, task_lookup, workflow_listing
from cdeck.board.errors import NotFound
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.routers.deps import GitHubDep, ReadPathsDep, SessionDep
from cdeck.routers.outline import OutlineStep, outline
from cdeck.routers.runs import ApprovedText
from cdeck.workflows import files, keeping_model, merge_permission, queue_wait, task_text
from cdeck.workflows.models import Run, RunState, Step, WaitingFor
from cdeck.workflows.queue_wait import HeldBy
from cdeck.workflows.run_lookup import latest_of_each_task

router = APIRouter(tags=["runs"])


class SheetRead(BaseModel):
    workflow_id: str
    name: str
    description: str | None
    steps: list[OutlineStep]
    # The keys of the Agents its Agent steps use, in order of first use: Claude Code where a step
    # names none. A Dispatch model can belong to one of these.
    agents: list[str]
    # The ids of the steps with `keep_model`, which a Dispatch model doesn't reach (ADR-0078).
    keeps_model: list[str]
    # The Task's text as it is now, Notes included, which Dispatch will be held to; None where the
    # Workflow can't be Dispatched on the Task.
    approved: ApprovedText | None
    # The Tasks a Run Dispatched now would wait for, its blockers that hold it; none if free.
    held_by: list[HeldBy]
    # Whether a Run of this Workflow may merge the Task's branch without you (ADR-0042): it has a
    # Merge step, the Project has a GitHub repo and lets Runs merge without you, and the Tracks
    # allow it (ADR-0088). What an Approval then covers.
    merges_without_you: bool


class RunSummary(BaseModel):
    """A Task's latest Run, for its Card."""

    task_id: int
    task_number: int
    run_id: int
    workflow_name: str
    state: RunState
    step_key: str | None  # the Step it has reached last
    # Of a Queued Run: stopping, cap, session, worktree, blocker, task_blocked or
    # plan_limit, and when a Plan limit resets.
    queued_for: WaitingFor | None
    queued_reset: str | None
    held_by: list[HeldBy]  # of a Queued Run waiting for its Task, the Tasks it waits for
    finished_at: datetime | None
    # Of a Child Run, the Run that began it; and how many Child Runs this Run began (ADR-0024).
    parent_run_id: int | None
    child_run_count: int
    # Of a Child Run whose Issue was edited after cdeck wrote it, a note saying so; else None.
    issue_edit_note: str | None


def merges_without_you(
    db: Session, project: Project, task: Task, workflow_id: str, document: dict[str, Any]
) -> bool:
    """Whether a Run of this Workflow may merge the Task's branch without you (ADR-0042). Triage,
    which assesses an untriaged Task first, may where any Track allows it. Another Workflow that
    declares `assess` may only Escalate, so the Task is judged as it is.
    """
    if not any(step["type"] == "merge" for step in files.walk(document["steps"])):
        return False
    triage = workflow_id == project.triage_workflow and files.declares_assessment(document)
    return merge_permission.refusal(db, project, task, will_assess=triage) is None


@router.get("/tasks/{task_id}/workflows/{workflow_id}/sheet", response_model=SheetRead)
def read_sheet(
    task_id: int,
    workflow_id: str,
    session: SessionDep,
    github: GitHubDep,
    read_paths: ReadPathsDep,
):
    """The Step outline of a Workflow and the Issue text that Dispatching it would approve."""
    task = task_lookup.get_task(session, task_id)
    project = get_project(session, task.project_id)
    context = workflow_listing.validation_context(session, read_paths)
    workflow = files.read(workflow_id, context)
    if workflow is None or not workflow.names_project(project.name) or workflow.document is None:
        raise NotFound("workflow_not_found", f"There is no Workflow {workflow_id!r} here.")
    approved = None
    if workflow_listing.unusable_reason(workflow, task, project) is None:
        approved = ApprovedText.from_read(task_text.read(session, github, task))
    return SheetRead(
        workflow_id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        steps=outline(workflow.document["steps"]),
        agents=files.agents_used(workflow.document),
        keeps_model=keeping_model.keeping(files.walk(workflow.document["steps"])),
        approved=approved,
        held_by=queue_wait.as_held_by(blockers.holding(session, task_id)),
        merges_without_you=merges_without_you(
            session, project, task, workflow_id, workflow.document
        ),
    )


def _last_steps(session: Session, run_ids: list[int]) -> dict:
    """The Step each of these Runs has reached last, by Run id, in one read: only what a summary
    shows of it.
    """
    # SQLite takes the other columns from the row that has the `max`.
    query = (
        select(
            col(Step.run_id),
            col(Step.key),
            col(Step.waiting_for),
            col(Step.waiting_reset),
            func.max(Step.position),
        )
        .where(col(Step.run_id).in_(run_ids))
        .group_by(col(Step.run_id))
    )
    return {step.run_id: step for step in session.exec(query)}


def _child_counts(session: Session, run_ids: list[int]) -> dict[int, int]:
    query = (
        select(Run.parent_run_id, func.count())
        .where(col(Run.parent_run_id).in_(run_ids))
        .group_by(col(Run.parent_run_id))
    )
    return dict(session.exec(query).all())


@router.get("/projects/{project_id}/run-summaries", response_model=list[RunSummary])
def read_run_summaries(project_id: int, session: SessionDep):
    """The latest Run of each Task of the Project that has had one."""
    get_project(session, project_id)
    latest = latest_of_each_task()
    # Only these columns: a Run keeps its Workflow and the Task's text, which are large.
    runs = session.exec(
        select(
            col(Run.id),
            col(Run.task_id),
            col(Task.number).label("task_number"),
            col(Run.workflow_id),
            col(Run.workflow_name),
            col(Run.state),
            col(Run.parent_run_id),
            col(Run.finished_at),
            col(Run.issue_edit_note),
        )
        .join(latest, latest.c.id == col(Run.id))
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Task.project_id == project_id)
        .order_by(latest.c.first)
    ).all()
    run_ids = [run.id for run in runs]
    child_counts = _child_counts(session, run_ids)
    last_steps = _last_steps(session, run_ids)
    loaded = blockers.Blockers.load(session, [project_id])
    summaries = []
    for run in runs:
        step = last_steps.get(run.id)
        held = queue_wait.held_by(run, step is not None, loaded)
        summaries.append(
            RunSummary(
                task_id=run.task_id,
                task_number=run.task_number,
                run_id=run.id,
                workflow_name=run.workflow_name,
                state=run.state,
                step_key=step.key if step else None,
                queued_for=queue_wait.queued_for(
                    held, step.waiting_for if step and run.state == "queued" else None
                ),
                queued_reset=step.waiting_reset if step and run.state == "queued" else None,
                held_by=held,
                finished_at=run.finished_at,
                parent_run_id=run.parent_run_id,
                child_run_count=child_counts.get(run.id, 0),
                issue_edit_note=run.issue_edit_note,
            )
        )
    return summaries
