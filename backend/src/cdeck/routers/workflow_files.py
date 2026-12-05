"""One Workflow file's text, read and written (ADR-0022). Listing the files is in `workflows`."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from cdeck.board import workflow_listing
from cdeck.changes import publishes_itself
from cdeck.routers.deps import ReadPathsDep, SessionDep
from cdeck.workflows import editing

router = APIRouter(prefix="/workflow-files", tags=["workflow files"])


class WorkflowFileRead(BaseModel):
    id: str  # the file name without `.yaml` or `.yml`
    file_name: str
    version: str  # of the file's content, which a save must give back
    text: str | None  # None where the file isn't UTF-8
    error: str | None  # the file's error, as the listing gives it
    unsaveable_reason: str | None  # why the web can't save the file, if it can't


class WorkflowText(BaseModel):
    text: str


class WorkflowSave(BaseModel):
    text: str
    version: str  # the version of the file that was read
    overwrite: bool = False  # save though the file has changed on disk since
    save_anyway: bool = False  # save though the text is not a valid Workflow
    confirm_widening: bool = False  # save though it widens a Grant or a Trigger


class WorkflowCheckRead(BaseModel):
    error: str | None  # what the listing would say of a file holding the text


@router.get("/{file_id}", response_model=WorkflowFileRead)
def read_workflow_file(file_id: str, session: SessionDep, read_paths: ReadPathsDep):
    """The raw text of a Workflow file and a version of its content, read now."""
    return editing.read(file_id, workflow_listing.project_names(session), read_paths)


@router.put("/{file_id}", response_model=WorkflowFileRead)
def save_workflow_file(
    file_id: str, body: WorkflowSave, session: SessionDep, read_paths: ReadPathsDep
):
    """Write a Workflow file that is there. Refused with `file_changed` where it has changed on
    disk since the version given, and with `invalid_workflow`, giving the `error`, where the text
    is not valid; the same request may say to `overwrite` or to `save_anyway`. Refused with
    `unconfirmed_widening`, listing the `changes`, where it widens a Grant or a Trigger of the
    file on disk, unless it says to `confirm_widening`.
    """
    return editing.save(
        file_id,
        body.text,
        body.version,
        overwrite=body.overwrite,
        save_anyway=body.save_anyway,
        confirm_widening=body.confirm_widening,
        project_names=workflow_listing.project_names(session),
        read_paths=read_paths,
    )


# Publishing nothing: it changes nothing, and is asked again and again as one types.
@router.post(
    "/{file_id}/validate",
    response_model=WorkflowCheckRead,
    dependencies=[Depends(publishes_itself)],
)
def validate_workflow_file(
    file_id: str, body: WorkflowText, session: SessionDep, read_paths: ReadPathsDep
):
    """Check unsaved text as the file with this id would be checked. Nothing is written."""
    names = workflow_listing.project_names(session)
    return WorkflowCheckRead(error=editing.validate(file_id, body.text, names, read_paths))
