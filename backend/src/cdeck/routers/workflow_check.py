"""Checking Workflow text that has no file yet, such as a Draft (ADR-0060).

A router of its own, so that its path can never be taken for a Workflow file's id.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from cdeck.board import workflow_listing
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import agent_may
from cdeck.routers.deps import ReadPathsDep, SessionDep
from cdeck.routers.workflow_files import WorkflowCheckRead, check_text

router = APIRouter(prefix="/workflow-check", tags=["workflow check"])


class WorkflowCheck(BaseModel):
    text: str
    id: str  # the id the file would have, which is checked as a name too


# Publishing nothing: it changes nothing, and is asked again and again as one types.
@router.post(
    "",
    response_model=WorkflowCheckRead,
    dependencies=[Depends(publishes_itself), agent_may("it only checks")],
)
def check_workflow_text(body: WorkflowCheck, session: SessionDep, read_paths: ReadPathsDep):
    """Check text as the file with this id would be checked, though no such file need exist. It
    answers as `/workflow-files/{id}/validate` does. Nothing is written.
    """
    return check_text(
        body.id,
        body.text,
        workflow_listing.validation_context(session, read_paths),
        workflow_listing.working_dirs(session),
    )
