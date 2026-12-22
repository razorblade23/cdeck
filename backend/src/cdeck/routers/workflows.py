from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import task_lookup, workflow_listing
from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.caller_session import CallerSession
from cdeck.routers.deps import ReadPathsDep, SessionDep
from cdeck.workflows import files, patterns, triggers, verify_directories

router = APIRouter(tags=["workflows"])


class WorkflowRead(BaseModel):
    id: str  # the file name without `.yaml` or `.yml`
    name: str
    description: str | None
    usable: bool
    unusable_reason: str | None
    trigger_label: str | None  # the label of its Trigger, if the file has one
    # "live", "disabled" or "clashing" (another Workflow of the Project names the label too, so
    # neither fires; Dispatch still works). None without a Trigger, or for an invalid file.
    trigger_state: str | None


@router.get("/tasks/{task_id}/workflows", response_model=list[WorkflowRead])
def list_workflows(task_id: int, session: SessionDep, read_paths: ReadPathsDep):
    """The Workflows the Task's `▷ Workflow` menu lists, read from their files now."""
    task = task_lookup.get_task(session, task_id)
    listing = workflow_listing.workflows_for(session, task, read_paths)
    trigger_states = triggers.states(workflow for workflow, _ in listing)
    return [
        WorkflowRead(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            usable=reason is None,
            unusable_reason=reason,
            trigger_label=workflow.trigger_label,
            trigger_state=trigger_states.get(workflow.id),
        )
        for workflow, reason in listing
    ]


class WorkflowOverviewRead(BaseModel):
    id: str
    file_name: str  # with its extension
    name: str  # the file's `name:`, or else the id
    description: str | None
    projects: list[str] | None  # the Projects the file names; None where it can't be read
    usable: bool  # whether the file is valid; a Task may still lack what a Workflow needs
    unusable_reason: str | None  # the file's error
    trigger_label: str | None
    trigger_state: str | None  # "live", "disabled" or "clashing"; None without a usable Trigger
    warnings: list[str]  # of Verify directories a Project of the file doesn't have


@router.get("/workflows", response_model=list[WorkflowOverviewRead])
def list_all_workflows(
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """Every Workflow file, whatever Project it names, read now. An invalid file is listed with
    its error. For an Agent in a Session, only the files that name its Project.
    """
    context = workflow_listing.validation_context(session, read_paths)
    found = files.read_all(context)
    if author is Author.AGENT:
        project_name = workflow_listing.agent_project_name(session, caller_session)
        found = [w for w in found if workflow_listing.visible_to_agent(w, project_name)]
    trigger_states = triggers.states_across_projects(found, context.project_names)
    working_dirs = workflow_listing.working_dirs(session)
    return [
        WorkflowOverviewRead(
            id=workflow.id,
            file_name=workflow.file_name or f"{workflow.id}{files.EXTENSIONS[0]}",
            name=workflow.name,
            description=workflow.description,
            projects=list(workflow.projects) if workflow.projects is not None else None,
            usable=workflow.error is None,
            unusable_reason=workflow.error,
            trigger_label=workflow.trigger_label,
            trigger_state=trigger_states.get(workflow.id),
            warnings=verify_directories.warnings(workflow, working_dirs),
        )
        for workflow in found
    ]


@router.get("/workflow-schema")
def workflow_schema() -> dict[str, Any]:
    """The JSON Schema that Workflow files are checked against."""
    return files.schema()


@router.get("/workflow-patterns", response_model=list[patterns.Pattern])
def workflow_patterns() -> list[patterns.Pattern]:
    """The Patterns: Steps that go together, with what they wire and what they leave empty."""
    return patterns.patterns()
