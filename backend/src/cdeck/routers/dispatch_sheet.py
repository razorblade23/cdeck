"""What the Dispatch sheet and the Card show of Runs, beyond what the Runs themselves hold."""

from collections import Counter
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import col, select

from cdeck.board import backends, task_lookup, workflow_listing
from cdeck.board.errors import NotFound
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project, require_repo
from cdeck.routers.deps import GitHubDep, ReadPathsDep, SessionDep
from cdeck.routers.outline import OutlineStep, outline
from cdeck.routers.runs import ApprovedIssue
from cdeck.workflows import approval, cancelling, files
from cdeck.workflows.models import Run, Step, WaitingFor

router = APIRouter(tags=["runs"])


class SheetRead(BaseModel):
    workflow_id: str
    name: str
    description: str | None
    steps: list[OutlineStep]
    # The text of the Issue as it is now, which Dispatch will be held to; None for a Local Task.
    approved: ApprovedIssue | None


class RunSummary(BaseModel):
    """A Task's latest Run, for its Card."""

    task_id: int
    run_id: int
    workflow_name: str
    state: str
    step_key: str | None  # the Step it has reached last
    # Of a Queued Run: stopping, cap, session, worktree, blocker or
    # plan_limit, and when a Plan limit resets.
    queued_for: WaitingFor | None
    queued_reset: str | None
    finished_at: datetime | None
    # Of a Child Run, the Run that began it; and how many Child Runs this Run began (ADR-0024).
    parent_run_id: int | None
    child_run_count: int
    # Of a Child Run whose Issue was edited after cdeck wrote it, a note saying so; else None.
    issue_edit_note: str | None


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
    names = workflow_listing.project_names(session)
    workflow = files.read(workflow_id, names, backends.backend_names(session), read_paths)
    if workflow is None or not workflow.names_project(project.name) or workflow.document is None:
        raise NotFound("workflow_not_found", f"There is no Workflow {workflow_id!r} here.")
    approved = None
    if (
        task.issue_number is not None
        and workflow_listing.unusable_reason(workflow, task, project) is None
    ):
        repo, number = require_repo(project), task.issue_number
        session.commit()  # no transaction stays open while GitHub is read
        approved = ApprovedIssue.from_read(approval.read_issue(github, repo, number))
    return SheetRead(
        workflow_id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        steps=outline(workflow.document["steps"]),
        approved=approved,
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
    summaries = []
    for run in latest.values():
        step = session.exec(
            select(Step).where(Step.run_id == run.id).order_by(col(Step.position).desc())
        ).first()
        summaries.append(
            RunSummary(
                task_id=run.task_id,
                run_id=run.id,
                workflow_name=run.workflow_name,
                state=run.state,
                step_key=step.key if step else None,
                queued_for=step.waiting_for if step and run.state == "queued" else None,
                queued_reset=step.waiting_reset if step and run.state == "queued" else None,
                finished_at=run.finished_at,
                parent_run_id=run.parent_run_id,
                child_run_count=child_counts[run.id],
                issue_edit_note=run.issue_edit_note,
            )
        )
    return summaries


class RunNeedingYou(BaseModel):
    """A Run that needs you, for the header's `◆ n` and the list it opens."""

    run_id: int
    task_id: int
    project_id: int
    task_title: str
    workflow_name: str
    state: str


def needs_you(run: Run) -> bool:
    """Whether a Run is At a Gate, Asking, Failed, or Cancelled by something other than you
    (a Child Run cancelled for its blocker's sake is no news beside the blocker). The
    one place that decides; the frontend only shows the list.
    """
    if run.state == "cancelled":
        return run.cancelled_by not in (cancelling.USER, cancelling.BLOCKER_CANCELLED)
    return run.state in ("at_gate", "asking", "failed")


@router.get("/runs-needing-you", response_model=list[RunNeedingYou])
def read_runs_needing_you(session: SessionDep):
    """The Runs that need you, across all Projects: each Task's latest Run, if it needs you."""
    rows = session.exec(
        select(Run, Task, Project)
        .join(Task, col(Task.id) == col(Run.task_id))
        .join(Project, col(Project.id) == col(Task.project_id))
        .where(col(Project.archived).is_(False))
        .order_by(col(Run.id))
    )
    latest = {run.task_id: (run, task) for run, task, _ in rows}  # the highest id of each Task wins
    return [
        RunNeedingYou(
            run_id=run.id,
            task_id=task.id,
            project_id=task.project_id,
            task_title=run.task_title,
            workflow_name=run.workflow_name,
            state=run.state,
        )
        for run, task in latest.values()
        if needs_you(run)
    ]
