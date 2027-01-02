from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, model_validator
from sqlmodel import col, select

from cdeck.board import (
    merging,
    opening_worktrees,
    projects,
    routing,
    sync,
    track_workflow,
    workflow_listing,
)
from cdeck.board.models import Task
from cdeck.board.priority import DEFAULT, Priority
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    ChangedDep,
    GitDep,
    GitHubDep,
    ReadPathsDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
)
from cdeck.workflows import files

router = APIRouter(prefix="/projects", tags=["projects"])


class KindBody(BaseModel):
    name: str
    description: str  # what it is for, which Triage reads


class KindRead(KindBody):
    built_in: bool  # technical or human: only the description can change


class AreaBody(BaseModel):
    name: str
    description: str


class TrackBody(BaseModel):
    """One Track of a Project's list (ADR-0061). A part left out (null) matches anything; the
    Areas match a Task that has any one of them. `workflow` is a Workflow file's id, or `human`.
    """

    name: str
    workflow: str
    kinds: list[str] | None = None
    efforts: list[str] | None = None
    areas: list[str] | None = None
    # Whether the Workflow begins once Triage, begun by a Take on, gives a Task this Track
    # (ADR-0082). Left out it is off, and `human` never has it.
    start_when_taken_on: bool | None = None
    # Whether a Run on a Task of this Track may merge without you, where the Project's
    # `merge_without_you` is on too (ADR-0088). Left out it is off, and `human` never has it.
    merge_without_you: bool | None = None
    # A level of Priority (ADR-0087). Left out it is Normal. The fixed first Track has none. A
    # plain string here, so that an unknown one is refused at its Track's place.
    priority: str | None = None


class TrackRead(TrackBody):
    start_when_taken_on: bool = False
    merge_without_you: bool = False
    priority: Priority | None = None  # None only for the fixed first Track

    @model_validator(mode="after")
    def _say_the_default(self) -> "TrackRead":
        """A stored list leaves Normal out."""
        if self.name != routing.HUMAN and self.priority is None:
            self.priority = DEFAULT
        return self


class NeverMatchesRead(BaseModel):
    """The Track at `place` can never match: the one at `caught_by`, above it, matches all it
    would. A warning, not a refusal.
    """

    place: int
    caught_by: int


class ProjectRead(BaseModel):
    id: int
    name: str
    working_dir: str
    github_repo: str | None
    archived: bool
    parallel_sessions: bool
    merge_method: str
    merge_without_you: bool
    wait_for_checks: bool
    colour: str | None
    triage_workflow: str | None  # the Workflow picked for Triage
    kinds: list[KindRead]  # the Project's own, in order: the built-in ones first
    areas: list[AreaBody]  # the Project's own, in order
    tracks: list[TrackRead]  # the rules, in order: the first match is a Task's Track
    tracks_never_match: list[NeverMatchesRead]
    # Of the Kinds, Areas and Tracks: a Draft of them written against another one is stale.
    lists_version: str
    # Why a pick was emptied (a Workflow file renamed or deleted); until the picks are next saved.
    track_pick_warning: str | None
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    name: str
    working_dir: str
    github_repo: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    working_dir: str | None = None
    github_repo: str | None = None
    parallel_sessions: bool | None = None
    merge_method: str | None = None  # merge, squash or rebase; needs a GitHub repo
    # Whether a Merge step of a Run may merge; turning it on needs a GitHub repo.
    merge_without_you: bool | None = None
    # Whether a Merge step, and your Merge, wait for checks; needs a GitHub repo to be changed.
    wait_for_checks: bool | None = None
    colour: str | None = None
    # The Workflow picked for Triage; null clears it, and leaving it out keeps it.
    triage_workflow: str | None = None
    # The Project's Tracks, saved whole in the given order; null leaves them as they are.
    tracks: list[TrackBody] | None = None
    # The Project's Kinds, saved whole in the given order, the built-in ones put first; null
    # leaves them as they are.
    kinds: list[KindBody] | None = None
    # The Project's Areas, saved whole in the given order; null leaves them as they are.
    areas: list[AreaBody] | None = None


class MergeMethodsRead(BaseModel):
    """The ways the Project's repository lets a Pull request be merged, as far as GitHub says."""

    available: bool  # False for a Project with no GitHub repo
    unavailable_reason: str | None
    methods: list[str]  # all three where GitHub could not be asked
    asked: bool  # False: GitHub could not be asked, and decides at the merge


class TrackPickRead(BaseModel):
    """What `▷ Run` does for a Task: the Workflow it begins, or why it begins none."""

    task_id: int
    task_number: int
    workflow_id: str | None
    workflow_name: str | None
    refusal_reason: str | None


class ParallelSessionsRead(BaseModel):
    """Whether a Project's Parallel Sessions switch can be turned on."""

    available: bool
    unavailable_reason: str | None


class OpeningWorktreeRead(BaseModel):
    """A Worktree made for an opening still under way, which its Task doesn't have yet."""

    project_id: int
    path: str


class SyncStatusRead(BaseModel):
    last_synced_at: datetime | None
    last_error: str | None


def get_first_sync(
    request: Request,
    background: BackgroundTasks,
    github: GitHubDep,
    host: SessionHostDep,
    git: GitDep,
) -> Callable[[int], None]:
    """Schedules a Project's first Sync to run once the response is sent."""
    state = request.app.state
    syncing = sync.BackgroundSync(
        state.engine,
        github,
        host,
        git,
        state.changes.publish,
        state.runs.begin_triggered,
    )
    return partial(background.add_task, sync.sync_in_background, syncing)


FirstSyncDep = Annotated[Callable[[int], None], Depends(get_first_sync)]


@router.get("", response_model=list[ProjectRead])
def list_projects(session: SessionDep, archived: bool = False):
    return projects.list_projects(session, archived=archived)


@router.get("/opening-worktrees", response_model=list[OpeningWorktreeRead])
def list_opening_worktrees():
    """For `cdeck task`, to tell the Project of a Worktree while its Session is still opening."""
    return [
        OpeningWorktreeRead(project_id=o.project_id, path=o.path)
        for o in opening_worktrees.under_way()
    ]


@router.post(
    "", response_model=ProjectRead, status_code=201, dependencies=[user_only("add a Project")]
)
def create_project(body: ProjectCreate, session: SessionDep, first_sync: FirstSyncDep):
    return projects.create_project(
        session, body.name, body.working_dir, body.github_repo, on_new_repo=first_sync
    )


@router.patch(
    "/{project_id}",
    response_model=ProjectRead,
    dependencies=[user_only("change a Project's settings")],
)
def update_project(
    project_id: int,
    body: ProjectUpdate,
    session: SessionDep,
    git: GitDep,
    first_sync: FirstSyncDep,
    read_paths: ReadPathsDep,
):
    changes = body.model_dump(exclude_unset=True)
    # An explicit null only means something for github_repo and the Triage pick; the other fields
    # can't be empty.
    changes = {
        k: v for k, v in changes.items() if v is not None or k in ("github_repo", "triage_workflow")
    }
    projects.check_picks(session, project_id, changes, read_paths)
    return projects.update_project(session, git, project_id, changes, on_new_repo=first_sync)


@router.get("/{project_id}/track-picks", response_model=list[TrackPickRead])
def read_track_picks(project_id: int, session: SessionDep, read_paths: ReadPathsDep):
    """What `▷ Run` would do for each Task of the Project, read from the picked files now."""
    project = projects.get_project(session, project_id)
    context = workflow_listing.validation_context(session, read_paths)
    cache: dict[str, files.WorkflowFile | None] = {}
    tasks = session.exec(select(Task).where(Task.project_id == project_id).order_by(col(Task.id)))
    found = []
    for task in tasks:
        outcome = track_workflow.resolve(task, project, context, cache)
        found.append(
            TrackPickRead(
                task_id=task.id,
                task_number=task.number,
                workflow_id=outcome.workflow_id,
                workflow_name=outcome.workflow_name,
                refusal_reason=outcome.refusal_reason,
            )
        )
    return found


@router.get("/{project_id}/parallel-sessions", response_model=ParallelSessionsRead)
def read_parallel_sessions(project_id: int, session: SessionDep, git: GitDep):
    reason = projects.parallel_sessions_unavailable(session, git, project_id)
    return ParallelSessionsRead(available=reason is None, unavailable_reason=reason)


@router.get("/{project_id}/merge-methods", response_model=MergeMethodsRead)
def read_merge_methods(project_id: int, session: SessionDep, github: GitHubDep):
    """Asked only while Edit project is open; reading or saving a Project never asks GitHub."""
    found = merging.read_methods(session, github, project_id)
    return MergeMethodsRead(
        available=found.available,
        unavailable_reason=None if found.available else projects.NO_REPO_FOR_MERGING,
        methods=list(found.methods),
        asked=found.asked,
    )


@router.post(
    "/{project_id}/archive",
    response_model=ProjectRead,
    dependencies=[user_only("archive a Project")],
)
def archive_project(project_id: int, session: SessionDep, host: SessionHostDep):
    return projects.archive_project(session, host, project_id)


@router.post(
    "/{project_id}/unarchive",
    response_model=ProjectRead,
    dependencies=[user_only("unarchive a Project")],
)
def unarchive_project(project_id: int, session: SessionDep):
    return projects.unarchive_project(session, project_id)


@router.post(
    "/{project_id}/sync", response_model=SyncStatusRead, dependencies=[user_only("sync a Project")]
)
def sync_project(
    project_id: int,
    session: SessionDep,
    github: GitHubDep,
    host: SessionHostDep,
    git: GitDep,
    changed: ChangedDep,
    runs: RunsDep,
):
    """Sync now. A failed Sync is reported in the returned status, not as an HTTP error."""
    return sync.sync_project(session, github, host, git, changed, project_id, runs.begin_triggered)
