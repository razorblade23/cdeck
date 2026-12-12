"""The Desk: what waits on you across all Projects (ADR-0031). So far its Needs you section."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import Session as Db
from sqlmodel import col, select

from cdeck.board import sessions
from cdeck.board.models import Project, Task, Track
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.session_host import SessionState
from cdeck.workflows import cancelling
from cdeck.workflows.models import Run, Step
from cdeck.workflows.runs import asking_attempt

router = APIRouter(tags=["desk"])

WAITING_SESSION_STATES: tuple[SessionState, ...] = ("needs_input", "ready")


class NeedsYouRun(BaseModel):
    """A Task whose latest Run needs you."""

    kind: Literal["run"] = "run"
    project_id: int
    project_name: str
    task_id: int
    task_title: str
    run_id: int
    state: str
    track: Track | None
    step_key: str | None  # the Step it has reached last
    has_questions: bool  # the Run is Asking
    # Of a Child Run, the Run that began it and that Run's Task, to label it by.
    parent_run_id: int | None
    parent_task_title: str | None


class NeedsYouSession(BaseModel):
    """A Task whose Session waits on you."""

    kind: Literal["session"] = "session"
    project_id: int
    project_name: str
    task_id: int
    task_title: str
    session_state: SessionState


class DeskRead(BaseModel):
    needs_you: list[NeedsYouRun | NeedsYouSession]


def needs_you(run: Run) -> bool:
    """Whether a Run is At a Gate, Asking, Failed, or Cancelled by something other than you
    (a Child Run cancelled for its blocker's sake is no news beside the blocker). The
    one place that decides; the frontend only shows the list.
    """
    if run.state == "cancelled":
        return run.cancelled_by not in (cancelling.USER, cancelling.BLOCKER_CANCELLED)
    return run.state in ("at_gate", "asking", "failed")


def _runs_needing_you(db: Db) -> list[NeedsYouRun]:
    """Each Task's latest Run, if it needs you, with its Project's being not archived."""
    rows = db.exec(
        select(Run, Task, Project)
        .join(Task, col(Task.id) == col(Run.task_id))
        .join(Project, col(Project.id) == col(Task.project_id))
        .where(col(Project.archived).is_(False))
        .order_by(col(Run.id))
    )
    latest = {run.task_id: (run, task, project) for run, task, project in rows}
    items = []
    for run, task, project in latest.values():
        if not needs_you(run):
            continue
        step = db.exec(
            select(Step).where(Step.run_id == run.id).order_by(col(Step.position).desc())
        ).first()
        parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
        items.append(
            NeedsYouRun(
                project_id=project.id,
                project_name=project.name,
                task_id=task.id,
                task_title=run.task_title,
                run_id=run.id,
                state=run.state,
                track=run.track,
                step_key=step.key if step else None,
                has_questions=asking_attempt(db, run) is not None,
                parent_run_id=run.parent_run_id,
                parent_task_title=parent.task_title if parent else None,
            )
        )
    return items


@router.get("/desk", response_model=DeskRead)
def read_desk(session: SessionDep, host: SessionHostDep):
    """The Needs you section: the Runs that need you, then the Sessions waiting on you."""
    waiting = [
        NeedsYouSession(
            project_id=live.project_id,
            project_name=live.project_name,
            task_id=live.task_id,
            task_title=live.task_title,
            session_state=live.session_state,
        )
        for live in sessions.list_live(session, host)
        if live.session_state in WAITING_SESSION_STATES
    ]
    return DeskRead(needs_you=[*_runs_needing_you(session), *waiting])
