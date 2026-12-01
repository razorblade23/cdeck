from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import task_lookup, workflow_listing
from cdeck.routers.deps import SessionDep
from cdeck.workflows import files

router = APIRouter(tags=["workflows"])


class WorkflowRead(BaseModel):
    id: str  # the file name without `.yaml`
    name: str
    description: str | None
    usable: bool
    unusable_reason: str | None


@router.get("/tasks/{task_id}/workflows", response_model=list[WorkflowRead])
def list_workflows(task_id: int, session: SessionDep):
    """The Workflows the Task's `▷ Workflow` menu lists, read from their files now."""
    task = task_lookup.get_task(session, task_id)
    return [
        WorkflowRead(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            usable=reason is None,
            unusable_reason=reason,
        )
        for workflow, reason in workflow_listing.workflows_for(session, task)
    ]


@router.get("/workflow-schema")
def workflow_schema() -> dict[str, Any]:
    """The JSON Schema that Workflow files are checked against."""
    return files.schema()
