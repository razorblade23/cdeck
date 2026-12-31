"""What the Dispatch sheet and the Card show of Runs, beyond what the Runs themselves hold."""

from collections import Counter
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import col, select

from cdeck.board import blockers, task_lookup, workflow_listing
from cdeck.board.errors import NotFound
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.board.task_numbers import numbers_of
from cdeck.routers.deps import GitHubDep, ReadPathsDep, SessionDep
from cdeck.routers.outline import OutlineStep, outline
from cdeck.routers.runs import ApprovedText
from cdeck.workflows import files, keeping_model, queue_wait, task_text
from cdeck.workflows.models import Run, RunState, Step, WaitingFor
from cdeck.workflows.queue_wait import HeldBy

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
    # Merge step, and the Project has a GitHub repo and lets Runs merge without you. What an
    # Approval then covers.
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


def merges_without_you(project: Project, document: dict[str, Any]) -> bool:
    """Whether a Run of this Workflow may merge the Task's branch without you (ADR-0042)."""
    return (
        project.merge_without_you
        and project.github_repo is not None
        and any(step["type"] == "merge" for step in files.walk(document["steps"]))
    )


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
        merges_without_you=merges_without_you(project, workflow.document),
    )


@router.get("/projects/{project_id}/run-summaries", response_model=list[RunSummary])
def read_run_summaries(project_id: int, session: SessionDep):
    """The latest Run of each Task of the Project that has had one."""
    get_project(session, project_id)
    runs = session.exec(
        select(Run)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Task.project_id == project_id)
        .order_by(col(Run.id))
    )
    latest = {run.task_id: run for run in runs}  # the highest id of each Task wins
    child_counts = Counter(
        session.exec(
            select(Run.parent_run_id).where(
                col(Run.parent_run_id).in_([run.id for run in latest.values()])
            )
        )
    )
    loaded = blockers.Blockers.load(session, [project_id])
    numbers = numbers_of(session, latest)
    summaries = []
    for run in latest.values():
        step = session.exec(
            select(Step).where(Step.run_id == run.id).order_by(col(Step.position).desc())
        ).first()
        held = queue_wait.held_by(run, step is not None, loaded)
        summaries.append(
            RunSummary(
                task_id=run.task_id,
                task_number=numbers[run.task_id],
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
                child_run_count=child_counts[run.id],
                issue_edit_note=run.issue_edit_note,
            )
        )
    return summaries
