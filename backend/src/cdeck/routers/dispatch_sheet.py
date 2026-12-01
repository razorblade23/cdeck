"""What the Dispatch sheet and the Card show of Runs, beyond what the Runs themselves hold."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import col, select

from cdeck.board import task_lookup, workflow_listing
from cdeck.board.errors import NotFound
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project, require_repo
from cdeck.routers.deps import GitHubDep, SessionDep
from cdeck.routers.runs import ApprovedComment, ApprovedIssue
from cdeck.workflows import approval, files
from cdeck.workflows.models import Run, Step

router = APIRouter(tags=["runs"])


class OutlineBranch(BaseModel):
    name: str
    steps: list["OutlineStep"]


class OutlineStep(BaseModel):
    key: str
    type: str
    detail: str | None  # what the Step is about, in a few words
    branches: list[OutlineBranch]  # a Condition's, in file order, then `otherwise`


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
    finished_at: datetime | None


def _detail(step: dict[str, Any]) -> str | None:
    match step["type"]:
        case "agent":
            return step.get("skill")
        case "condition":
            return step["value"]
        case "gate" | "notify":
            return step["message"]
        case "issue":
            changes = [f"+{label}" for label in step.get("add", [])]
            changes += [f"-{label}" for label in step.get("remove", [])]
            if "comment" in step:
                changes.append("comment")
            return " ".join(changes) or None
    return None


def outline(steps: list[dict[str, Any]]) -> list[OutlineStep]:
    found = []
    for step in steps:
        branches = []
        if step["type"] == "condition":
            branches = [
                OutlineBranch(name=name, steps=outline(inner))
                for name, inner in (*step["cases"].items(), ("otherwise", step["otherwise"]))
            ]
        found.append(
            OutlineStep(key=step["id"], type=step["type"], detail=_detail(step), branches=branches)
        )
    return found


@router.get("/tasks/{task_id}/workflows/{workflow_id}/sheet", response_model=SheetRead)
def read_sheet(task_id: int, workflow_id: str, session: SessionDep, github: GitHubDep):
    """The Step outline of a Workflow and the Issue text that Dispatching it would approve."""
    task = task_lookup.get_task(session, task_id)
    project = get_project(session, task.project_id)
    workflow = files.read(workflow_id, workflow_listing.project_names(session))
    if workflow is None or not workflow.names_project(project.name) or workflow.document is None:
        raise NotFound("workflow_not_found", f"There is no Workflow {workflow_id!r} here.")
    approved = None
    if (
        task.issue_number is not None
        and workflow_listing.unusable_reason(workflow, task, project) is None
    ):
        repo, number = require_repo(project), task.issue_number
        session.commit()  # no transaction stays open while GitHub is read
        read = approval.read_issue(github, repo, number)
        approved = ApprovedIssue(
            title=read.title,
            body=read.body,
            comments=[ApprovedComment(author=a, text=t) for a, t in read.comments],
        )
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
                finished_at=run.finished_at,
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
    """Whether a Run is At a Gate, Failed, or (once Runs record who cancelled them) Cancelled by
    something other than you. The one place that decides; the frontend only shows the list.
    """
    return run.state in ("at_gate", "failed")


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
