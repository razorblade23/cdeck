"""Workflow Drafts, submitted for you to look over (ADR-0060). A router of its own: a Draft is not
a Workflow file and is never one until you save it.
"""

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Response
from pydantic import BaseModel

from cdeck.board import workflow_listing
from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.caller_session import CallerSession
from cdeck.board.errors import Forbidden, InvalidInput, NotFound, RuleViolation
from cdeck.board.models import as_utc
from cdeck.board.task_numbers import numbers_of
from cdeck.db import lock_out_other_changes
from cdeck.routers.agent_rules import agent_may, user_only
from cdeck.routers.deps import DraftNotifierDep, ReadPathsDep, SessionDep
from cdeck.routers.workflow_files import check_text
from cdeck.workflows import draft_summary, drafts, editing, files, widening
from cdeck.workflows.validation_context import ValidationContext

router = APIRouter(prefix="/workflow-drafts", tags=["workflow drafts"])


class WorkflowDraftSubmit(BaseModel):
    id: str  # the file name without its extension
    text: str  # the whole text of the file
    # The version of the file (as `GET /workflow-files/{id}` gives it) that the text changes; None
    # for a new file, which must have no file yet.
    version: str | None = None
    reason: str


class WorkflowDraftRead(BaseModel):
    file_id: str
    is_new: bool
    text: str
    version: str | None
    task_id: int | None  # the Task whose Session wrote it, if an Agent did
    task_number: int | None = None  # None without one, or for a Task that is gone
    reason: str
    created_at: datetime


class WorkflowDraftSummaryRead(BaseModel):
    steps_added: list[str]
    steps_removed: list[str]
    steps_changed: list[str]
    projects_added: list[str]
    projects_removed: list[str]
    widens: list[str]  # the Grants, MCP servers and Triggers the Draft adds, in words
    stale: bool  # the file is not as it was when the Draft was written


def _read(db: SessionDep, draft: drafts.WorkflowDraft) -> WorkflowDraftRead:
    number = numbers_of(db, [draft.task_id]).get(draft.task_id)
    return WorkflowDraftRead.model_validate({**draft.model_dump(), "task_number": number})


def _no_such_draft(file_id: str) -> NotFound:
    return NotFound("no_workflow_draft", f"There is no Draft of the Workflow file {file_id!r}.")


def _seen_by(
    draft: drafts.WorkflowDraft, agent_project: str | None, context: ValidationContext
) -> bool:
    """Whether the reader may see the Draft: anyone but an Agent in a Session sees all. That Agent
    sees the Drafts of files naming its Project, and of a new file whose `projects:` names it.
    """
    if agent_project is None:
        return True
    if draft.is_new:
        projects = files.check(draft.file_id, draft.text, context).projects
        return projects is not None and agent_project in projects
    path = files.listed_paths().get(draft.file_id)
    return path is not None and workflow_listing.names_project(
        files.read_path(path, context), agent_project
    )


def _reader_project(
    session: SessionDep, author: RequestAuthor, caller_session: CallerSession
) -> str | None:
    if author is not Author.AGENT:
        return None
    return workflow_listing.agent_project_name(session, caller_session)


def _visible_draft(
    file_id: str,
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
) -> drafts.WorkflowDraft:
    """The Draft, or `no_workflow_draft` where there is none or the reader may not see it."""
    draft = drafts.get(session, file_id)
    context = workflow_listing.validation_context(session, read_paths)
    if draft is None or not _seen_by(
        draft, _reader_project(session, author, caller_session), context
    ):
        raise _no_such_draft(file_id)
    return draft


@router.get("", response_model=list[WorkflowDraftRead])
def list_workflow_drafts(
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """The Drafts, newest first, each with its whole text. An Agent in a Session sees only those
    of files naming its Project (and of new files that do); outside a Session, all.
    """
    context = workflow_listing.validation_context(session, read_paths)
    project = _reader_project(session, author, caller_session)
    return [
        _read(session, d) for d in drafts.all_newest_first(session) if _seen_by(d, project, context)
    ]


@router.get("/{file_id}", response_model=WorkflowDraftRead)
def read_workflow_draft(
    file_id: str,
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """The Draft of the file with this id, or `no_workflow_draft` (404), which is also what an
    Agent gets for one it may not see.
    """
    return _read(session, _visible_draft(file_id, session, read_paths, author, caller_session))


@router.get("/{file_id}/summary", response_model=WorkflowDraftSummaryRead)
def summarise_workflow_draft(
    file_id: str,
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """What the Draft changes in the file as it is now: the Step ids it adds, removes and changes,
    and the Projects it adds to and removes from `projects:`, what it `widens` (as the save asks you
    to confirm) and whether it is `stale`. A new file has every Step added.
    `no_workflow_draft` (404) if there is none, or none the reader may see.
    """
    draft = _visible_draft(file_id, session, read_paths, author, caller_session)
    context = workflow_listing.validation_context(session, read_paths)
    current = _file_now(file_id, context)
    if draft.is_new:
        stale = current is not None
    else:
        stale = current is None or current.version != draft.version
    on_disk = None if current is None else current.text
    # As the save does: only a valid file says what is already allowed.
    before = None if on_disk is None else files.check(file_id, on_disk, context).document
    return draft_summary.summarise(
        draft.text, on_disk, widens=widening.widenings(before, draft.text), stale=stale
    )


def _file_now(file_id: str, context: ValidationContext) -> editing.FileContent | None:
    try:
        return editing.read(file_id, context)
    except NotFound:
        return None


@router.delete("/{file_id}", status_code=204, dependencies=[user_only("discard a Draft")])
def discard_workflow_draft(file_id: str, session: SessionDep, submitted: datetime | None = None):
    """Discard the Draft of the file. Only you can; `no_workflow_draft` (404) if there is none.
    With `submitted`, the `created_at` of the Draft as it was read, a Draft with any other is
    kept and `draft_replaced` (409) says so.
    """
    lock_out_other_changes(session)  # the Draft checked here must be the one deleted
    draft = drafts.get(session, file_id)
    if draft is None:
        raise _no_such_draft(file_id)
    if submitted is not None and as_utc(draft.created_at) != as_utc(submitted):
        raise RuleViolation(
            "draft_replaced",
            f"The Draft of {file_id!r} was replaced by a newer one meanwhile, so it was kept.",
        )
    session.delete(draft)
    session.commit()
    return Response(status_code=204)


@router.post(
    "",
    response_model=WorkflowDraftRead,
    status_code=201,
    dependencies=[agent_may("it only proposes, and nothing runs until the user saves it")],
)
def submit_workflow_draft(
    body: WorkflowDraftSubmit,
    session: SessionDep,
    read_paths: ReadPathsDep,
    author: RequestAuthor,
    caller_session: CallerSession,
    notifier: DraftNotifierDep,
):
    """Keep the text as the Draft of the file with this id, replacing the one it had. It is not
    saved as a Workflow and never runs. Refused with `invalid_workflow`, giving the `error`, where
    the text is not valid, with `name_taken` for a new file whose id has a file, with
    `no_workflow_file` for a changed file that is not there, and for an Agent with
    `agent_forbidden` where the file does not name the Project it works in. A new file whose
    `projects:` is empty is given the Agent's Project.
    """
    context = workflow_listing.validation_context(session, read_paths)
    agent_project = None
    if author is Author.AGENT:
        agent_project = workflow_listing.agent_project_name(session, caller_session)
        if agent_project is None:
            raise Forbidden(
                "agent_forbidden",
                "An Agent may only submit a Draft from a Session, which works in a Project.",
            )
    text = body.text.replace("\r\n", "\n").replace("\r", "\n")
    is_new = body.version is None
    path = files.listed_paths().get(body.id)
    if is_new:
        if path is not None:
            _refuse_for_agent_unless_named(path, agent_project, context, body.id, author)
            raise RuleViolation(
                "name_taken",
                f"There is already a Workflow file {body.id!r}. To change it, give the version "
                "of the file you read.",
            )
        if agent_project is not None:
            text = drafts.with_default_project(text, agent_project)
    else:
        if path is None:
            raise editing.no_such_file(body.id)
        _refuse_for_agent_unless_named(path, agent_project, context, body.id, author)
    checked = check_text(body.id, text, context)
    if checked.error is not None:
        raise InvalidInput("invalid_workflow", checked.error, error=checked.error)
    draft = drafts.store(
        session,
        file_id=body.id,
        is_new=is_new,
        text=text,
        version=body.version,
        task_id=caller_session if author is Author.AGENT else None,
        reason=body.reason.strip(),
    )
    notifier.send(draft)
    return _read(session, draft)


def _refuse_for_agent_unless_named(
    path: Path, agent_project: str | None, context: ValidationContext, file_id: str, author: Author
) -> None:
    if author is not Author.AGENT:
        return
    if not workflow_listing.names_project(files.read_path(path, context), agent_project):
        raise Forbidden(
            "agent_forbidden",
            f"An Agent may only draft a change to a Workflow file whose `projects:` names the "
            f"Project it works in ({agent_project}), and {file_id!r} does not. It may draft a "
            "new file.",
        )
