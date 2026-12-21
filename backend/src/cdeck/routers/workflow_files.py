"""One Workflow file's text, read and written (ADR-0022). Listing the files is in `workflows`."""

from collections.abc import Mapping
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from cdeck.board import projects, workflow_listing
from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.caller_session import CallerSession
from cdeck.board.errors import InvalidInput
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import agent_may, user_only
from cdeck.routers.deps import ReadPathsDep, SessionDep
from cdeck.workflows import editing, files, verify_directories
from cdeck.workflows.validation_context import ValidationContext

router = APIRouter(prefix="/workflow-files", tags=["workflow files"])


class WorkflowFileRead(BaseModel):
    id: str  # the file name without `.yaml` or `.yml`
    file_name: str
    name: str | None  # the `name:` of the file as saved, where it is a string
    version: str  # of the file's content, which a save must give back
    text: str | None  # None where the file isn't UTF-8
    error: str | None  # the file's error, as the listing gives it
    unsaveable_reason: str | None  # why the web can't save the file, if it can't


class WorkflowCreate(BaseModel):
    id: str  # the file name without `.yaml`
    projects: list[str] = []  # by name; of no use where the `text` is given
    # The whole text of the file, as for a Draft of a new file saved: instead of the minimal file or
    # a `template`, which it can't be given with.
    text: str | None = None
    # Start from a Starting point (the ids of `GET /api/starting-points`), not the minimal file.
    template: (
        Literal["triage", "triage-local", "trivial", "small", "implement", "breakdown"] | None
    ) = None
    confirm_widening: bool = False  # create though the file has a Grant or a Trigger
    save_anyway: bool = False  # create from `text` though it is not a valid Workflow


class WorkflowRename(BaseModel):
    new_id: str  # the new file name without its extension, which the file keeps
    version: str  # the version of the file that was read


class WorkflowDuplicate(BaseModel):
    new_id: str  # the copy's file name without its extension, which is the original's
    project: str | None = None  # by name: the only one the copy's `projects:` holds
    version: str | None = None  # of the file that was read: refused where it has changed since
    # Copy to a `project` the original doesn't name though the copy has a Grant or a Trigger.
    confirm_widening: bool | None = None


class WorkflowDelete(BaseModel):
    version: str  # the version of the file that was read


class WorkflowText(BaseModel):
    text: str


class WorkflowSave(BaseModel):
    text: str
    version: str  # the version of the file that was read
    overwrite: bool = False  # save though the file has changed on disk since
    save_anyway: bool = False  # save though the text is not a valid Workflow
    confirm_widening: bool = False  # save though it widens a Grant or a Trigger


class ErrorLocationRead(BaseModel):
    """What of the file an error is about."""

    # The Step, as its index in `steps` and then, for each Condition or Repeat on the way, the
    # branch (the place of the case among `cases`, "otherwise", or "steps" for a Repeat body) and
    # the index in it. None for no Step.
    step: list[int | Literal["otherwise", "steps"]] | None
    # The field, from the Step or else from the top of the file; empty for the whole of it. Under
    # `cases`, a case is given as its place among them.
    field: list[int | str]


class WorkflowCheckRead(BaseModel):
    error: str | None  # what the listing would say of a file holding the text
    location: ErrorLocationRead | None  # what the error is about, where that can be told
    # A plain sentence for each Step, nested ones too, by Step id; the kind's general one where
    # the Step is half written. Made from the text even when it has an error.
    sentences: dict[str, str]
    # For each Step, nested ones too, by Step id: the ids of the Steps whose output it takes (a
    # `{{ }}` reference, a Condition's `value`, a Delegate's `tasks` and `approved_by`, a
    # Task step's `create.from`, a Join's `delegate`, a Combine's `join`), and of
    # those that take its own. A name that is no Step of the file is left out.
    reads: dict[str, list[str]]
    used_by: dict[str, list[str]]
    # Of Verify directories a Project of the text doesn't have; none where it has an error.
    warnings: list[str]


@router.post(
    "",
    response_model=WorkflowFileRead,
    status_code=201,
    dependencies=[user_only("change Workflow files")],
)
def create_workflow_file(body: WorkflowCreate, session: SessionDep, read_paths: ReadPathsDep):
    """Make a `.yaml` file with a minimal valid Workflow, or from the `template` named, or with
    the `text` given. Refused with `unusable_name`, `name_taken` (by either extension), where the
    Projects won't do with `invalid_workflow` (which `save_anyway` overrides for a given `text`),
    and with `unconfirmed_widening`, listing the `changes`, where the file has a Grant or a
    Trigger, unless it says to `confirm_widening`.
    """
    if body.text is not None and body.template is not None:
        raise InvalidInput("invalid_request", "Give the text or a template, not both.")
    return editing.create(
        body.id,
        body.projects,
        text=body.text,
        save_anyway=body.save_anyway,
        template=body.template,
        confirm_widening=body.confirm_widening,
        context=workflow_listing.validation_context(session, read_paths),
    )


@router.get("/{file_id}", response_model=WorkflowFileRead)
def read_workflow_file(
    file_id: str,
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """The raw text of a Workflow file and a version of its content, read now. For an Agent, a
    file that does not name the Project of its Session is not found, as an unknown id is not;
    outside a Session, or with its Task gone, it reads any.
    """
    context = workflow_listing.validation_context(session, read_paths)
    if author is Author.AGENT:
        path = files.listed_paths().get(file_id)
        project_name = workflow_listing.agent_project_name(session, caller_session)
        if path is None or not workflow_listing.visible_to_agent(
            files.read_path(path, context), project_name
        ):
            raise editing.no_such_file(file_id)
    return editing.read(file_id, context)


@router.put(
    "/{file_id}", response_model=WorkflowFileRead, dependencies=[user_only("change Workflow files")]
)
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
        context=workflow_listing.validation_context(session, read_paths),
    )


@router.post(
    "/{file_id}/rename",
    response_model=WorkflowFileRead,
    dependencies=[user_only("change Workflow files")],
)
def rename_workflow_file(
    file_id: str, body: WorkflowRename, session: SessionDep, read_paths: ReadPathsDep
):
    """Rename a Workflow file, which changes the Workflow's id. A `name:` that was the old id
    becomes the new one, except through a symlink. Refused with `file_changed`, `unusable_name`
    or `name_taken`.
    """
    context = workflow_listing.validation_context(session, read_paths)
    renamed = editing.rename(file_id, body.new_id, body.version, context)
    projects.forget_picks_of(session, file_id, renamed.id)
    return renamed


@router.post(
    "/{file_id}/duplicate",
    response_model=WorkflowFileRead,
    status_code=201,
    dependencies=[user_only("change Workflow files")],
)
def duplicate_workflow_file(
    file_id: str, body: WorkflowDuplicate, session: SessionDep, read_paths: ReadPathsDep
):
    """Copy a Workflow file, its Trigger `enabled: false` and its `name:`, if it has one, the
    new id. Refused with `unusable_name`, `name_taken`, `not_text` or `trigger_not_switched_off`,
    and, with a `version`, with `file_changed` where the file no longer has it.

    With a `project`, the copy's `projects:` holds only that one. Then refused too with
    `unknown_project`, `projects_not_changed`, and, where the file is not a valid Workflow naming
    the Project, with `unconfirmed_widening`, listing the `changes`, where the copy has a Grant or
    a Trigger, unless it says to `confirm_widening`.
    """
    context = workflow_listing.validation_context(session, read_paths)
    return editing.duplicate(
        file_id,
        body.new_id,
        context,
        project=body.project,
        version=body.version,
        confirm_widening=bool(body.confirm_widening),
    )


@router.delete("/{file_id}", status_code=204, dependencies=[user_only("change Workflow files")])
def delete_workflow_file(file_id: str, body: WorkflowDelete, session: SessionDep):
    """Delete a Workflow file. Refused with `file_changed`."""
    editing.delete(file_id, body.version)
    projects.forget_picks_of(session, file_id, None)


# Publishing nothing: it changes nothing, and is asked again and again as one types.
@router.post(
    "/{file_id}/validate",
    response_model=WorkflowCheckRead,
    dependencies=[Depends(publishes_itself), agent_may("it only checks")],
)
def validate_workflow_file(
    file_id: str, body: WorkflowText, session: SessionDep, read_paths: ReadPathsDep
):
    """Check unsaved text as the file with this id would be checked. Nothing is written."""
    return check_text(
        file_id,
        body.text,
        workflow_listing.validation_context(session, read_paths),
        workflow_listing.working_dirs(session),
    )


def check_text(
    file_id: str,
    text: str,
    context: ValidationContext,
    working_dirs: Mapping[str, str] | None = None,
) -> WorkflowCheckRead:
    """The check of text as the file with this id, with the description of its Steps, and the
    warnings for the Projects whose `working_dirs` are given.
    """
    checked = editing.validate(file_id, text, context)
    location = None if checked.location is None else asdict(checked.location)
    described = editing.describe(text)
    return WorkflowCheckRead(
        error=checked.error,
        location=location,
        sentences=described.sentences,
        reads=described.reads,
        used_by=described.used_by,
        warnings=verify_directories.warnings(checked, working_dirs or {}),
    )
