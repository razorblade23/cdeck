from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import task_lookup, workflow_listing
from cdeck.routers.deps import SessionDep
from cdeck.workflows import files, triggers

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
def list_workflows(task_id: int, session: SessionDep):
    """The Workflows the Task's `▷ Workflow` menu lists, read from their files now."""
    task = task_lookup.get_task(session, task_id)
    listing = workflow_listing.workflows_for(session, task)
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


@router.get("/workflow-schema")
def workflow_schema() -> dict[str, Any]:
    """The JSON Schema that Workflow files are checked against."""
    return files.schema()
