"""Project Drafts, the Kinds, Areas and Tracks an Agent proposes for you to look over
(ADR-0065). Saving one is the ordinary `PATCH /projects/{id}`.
"""

from datetime import datetime

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from cdeck.board import project_draft_summary, project_drafts, projects, routing
from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.built_in_kinds import with_built_ins
from cdeck.board.caller_session import CallerSession
from cdeck.board.errors import Forbidden, InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Task, as_utc
from cdeck.board.project_drafts import ProjectDraft
from cdeck.board.task_numbers import with_task_numbers
from cdeck.db import lock_out_other_changes
from cdeck.routers.agent_rules import agent_may, user_only
from cdeck.routers.deps import DraftNotifierDep, ReadPathsDep, SessionDep
from cdeck.routers.projects import (
    AreaBody,
    KindBody,
    KindRead,
    NeverMatchesRead,
    TrackBody,
    TrackRead,
)

router = APIRouter(prefix="/project-drafts", tags=["project drafts"])


# A Draft refuses a field it doesn't know, so that a typo (`area` for `areas` in a Track) doesn't
# silently make a wider rule.
class DraftKind(KindBody):
    model_config = ConfigDict(extra="forbid")
    built_in: bool | None = None  # ignored: it is how a Kind is read


class DraftArea(AreaBody):
    model_config = ConfigDict(extra="forbid")


class DraftTrack(TrackBody):
    model_config = ConfigDict(extra="forbid")


class ProjectDraftSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: int
    # Each list whole; one left out (or null) is kept as the Project has it.
    kinds: list[DraftKind] | None = None
    areas: list[DraftArea] | None = None
    tracks: list[DraftTrack] | None = None
    # The `lists_version` of the Project as it was read; left out, the current one.
    version: str | None = None
    reason: str


class ProjectDraftRead(BaseModel):
    project_id: int
    kinds: list[KindRead]
    areas: list[AreaBody]
    tracks: list[TrackRead]
    version: str
    task_id: int | None  # the Task whose Session wrote it
    task_number: int | None = None  # None without one, or for a Task that is gone
    reason: str
    created_at: datetime


class ListChangesRead(BaseModel):
    """Names of entries. `moved` is the fewest, among those in both lists, whose move explains the
    new order.
    """

    added: list[str]
    removed: list[str]
    changed: list[str]
    moved: list[str]


class TaskMoveRead(BaseModel):
    task_id: int
    task_number: int
    title: str
    from_track: str
    from_workflow: str
    to_track: str
    to_workflow: str


class ProjectDraftSummaryRead(BaseModel):
    kinds: ListChangesRead
    areas: ListChangesRead
    tracks: ListChangesRead
    blocks_save: list[str]  # why a save of these lists would be refused now, in the save's words
    never_match: list[NeverMatchesRead]  # places in the Draft's Tracks
    moves: list[TaskMoveRead]  # the waiting Tasks whose Track or Workflow would change
    stale: bool  # the lists have changed since the Draft was written
    # The names of the Tracks whose Start when taken on a save would turn on, or off.
    starts_on: list[str]
    starts_off: list[str]
    merges_on: list[str]
    merges_off: list[str]
    priorities_changed: list[str]  # the names of the Tracks whose Priority a save would change


def _read(db: SessionDep, draft: ProjectDraft) -> ProjectDraftRead:
    return ProjectDraftRead.model_validate(
        with_task_numbers(db, {**draft.model_dump(), "kinds": with_built_ins(draft.kinds)})
    )


def _draft_of(session: SessionDep, project_id: int) -> ProjectDraft:
    draft = project_drafts.get(session, project_id)
    if draft is None:
        raise NotFound("no_project_draft", f"There is no Draft for Project {project_id}.")
    return draft


@router.get("", response_model=list[ProjectDraftRead])
def list_project_drafts(session: SessionDep):
    """The Drafts, newest first."""
    return [_read(session, draft) for draft in project_drafts.all_newest_first(session)]


@router.get("/{project_id}", response_model=ProjectDraftRead)
def read_project_draft(project_id: int, session: SessionDep):
    """The Draft of the Project's lists, or `no_project_draft` (404)."""
    return _read(session, _draft_of(session, project_id))


@router.get("/{project_id}/summary", response_model=ProjectDraftSummaryRead)
def summarise_project_draft(project_id: int, session: SessionDep, read_paths: ReadPathsDep):
    """What the Draft changes in the Project as it is now, what blocks its save, and the waiting
    Tasks it would move. `no_project_draft` (404) if there is none.
    """
    draft = _draft_of(session, project_id)
    project = projects.get_project(session, project_id)
    return ProjectDraftSummaryRead.model_validate(
        project_draft_summary.summarise(session, project, draft, read_paths), from_attributes=True
    )


@router.delete("/{project_id}", status_code=204, dependencies=[user_only("discard a Draft")])
def discard_project_draft(project_id: int, session: SessionDep, submitted: datetime | None = None):
    """Discard the Draft. Only you can; `no_project_draft` (404) if there is none. With
    `submitted`, the `created_at` of the Draft as it was read, a Draft that is newer is kept and
    `draft_replaced` (409) says so.
    """
    lock_out_other_changes(session)  # no newer Draft may arrive before this one is gone
    draft = _draft_of(session, project_id)
    if submitted is not None and as_utc(draft.created_at) > as_utc(submitted):
        raise RuleViolation(
            "draft_replaced", "The Draft was replaced by a newer one meanwhile, so it was kept."
        )
    session.delete(draft)
    session.commit()
    return Response(status_code=204)


@router.post(
    "",
    response_model=ProjectDraftRead,
    status_code=201,
    dependencies=[agent_may("it only proposes, and nothing changes until the user saves it")],
)
def submit_project_draft(
    body: ProjectDraftSubmit,
    session: SessionDep,
    author: RequestAuthor,
    caller_session: CallerSession,
    notifier: DraftNotifierDep,
):
    """Keep the lists as the Draft of the Project, replacing the one it had; the Project is not
    changed. Only an Agent in a Session may, for the Project of its Session's Task
    (`agent_forbidden`). Lists that could not be saved together are refused as a save refuses
    them. A Track's Workflow that can't be picked, and a dropped Kind or Area that Tasks use, are
    not refused here: the summary says that they block the save.
    """
    lock_out_other_changes(session)  # the Project must be as it was checked when this is stored
    task = None if caller_session is None else session.get(Task, caller_session)
    if author is not Author.AGENT or task is None or task.project_id != body.project_id:
        raise Forbidden(
            "agent_forbidden",
            "Only an Agent in a Session may submit a Draft, and only for the Project of its "
            "Session's Task.",
        )
    changes = {
        name: [item.model_dump(exclude={"built_in"}) for item in items]
        for name in ("kinds", "areas", "tracks")
        if (items := getattr(body, name)) is not None
    }
    if not changes:
        raise InvalidInput(
            "project_draft_empty", "A Draft needs at least one of kinds, areas and tracks."
        )
    reason = body.reason.strip()
    if not reason:
        raise InvalidInput("draft_reason_empty", "Say why you are drafting this.")
    project = projects.get_project(session, body.project_id)
    projects.ensure_not_archived(project)
    lists = projects.checked_lists(project, changes)
    draft = project_drafts.store(
        session,
        ProjectDraft(
            project_id=body.project_id,
            kinds=lists.kinds,
            areas=lists.areas,
            tracks=routing.rules_to_json(lists.tracks),
            version=project.lists_version if body.version is None else body.version,
            task_id=task.id,
            reason=reason,
        ),
    )
    notifier.send_project_draft(draft)
    return _read(session, draft)
