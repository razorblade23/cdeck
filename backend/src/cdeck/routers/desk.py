"""The Desk: what waits on you, what is in progress and what is to review, across all Projects
(ADR-0031).
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import Session as Db
from sqlmodel import col, select

from cdeck.board import blockers, sessions
from cdeck.board.models import Project, Task, Track
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.session_host import SessionState
from cdeck.workflows import activity, cancelling, extending, queue_wait
from cdeck.workflows.models import AGENT_STEP_TYPES, Attempt, Run, RunState, Step, WaitingFor
from cdeck.workflows.queue_wait import HeldBy
from cdeck.workflows.run_lookup import TRACK_GATE_KEY
from cdeck.workflows.runs import asking_attempt, reached_file_changing_step

router = APIRouter(tags=["desk"])

WAITING_SESSION_STATES: tuple[SessionState, ...] = ("needs_input", "ready")


class NeedsYouSession(BaseModel):
    """A Task whose Session waits on you."""

    kind: Literal["session"] = "session"
    project_id: int
    project_name: str
    task_id: int
    task_title: str
    parent_title: str | None = None  # the title of the Task's Parent Task, if it has one
    session_state: SessionState


class ChildRunItem(BaseModel):
    """A Child Run, nested under its Parent Run's item."""

    run_id: int
    task_id: int
    task_title: str
    state: RunState
    step_key: str | None
    queued_for: WaitingFor | None  # what it waits for while Queued


class RunItem(BaseModel):
    """A Task's latest Run, with its Child Runs."""

    project_id: int
    project_name: str
    task_id: int
    task_title: str
    parent_title: str | None = None  # the title of the Task's Parent Task, if it has one
    run_id: int
    state: RunState
    track: Track | None
    step_key: str | None  # the Step it has reached last
    children: list[ChildRunItem]


class NeedsYouRun(RunItem):
    """A Task whose latest Run needs you."""

    kind: Literal["run"] = "run"
    has_questions: bool  # the Run is Asking
    # Of a Child Run, the Run that began it and that Run's Task, to label it by.
    parent_run_id: int | None
    parent_task_title: str | None
    # Of a Run At the Gate for a Track change, the Track it would leave and the one it would move
    # to; None for any other.
    track_from: Track | None
    track_to: Track | None
    # Of a Run Cancelled because a blocker was dropped: that blocker's Task and title.
    dropped_blocker_id: int | None = None
    dropped_blocker_title: str | None = None


class InProgressRun(RunItem):
    # Of a Queued Run, what it waits for, and for a Plan limit when that resets.
    queued_for: WaitingFor | None
    queued_reset: str | None
    # Of a Run with `queued_for` `task_blocked`: the Tasks it waits for.
    held_by: list[HeldBy]
    # The Activity line of the Run's running Agent step (ADR-0034) and when it was made (UTC), or
    # else the newest of its Child Runs' lines, and then the Child Run that one is of.
    activity_line: str | None = None
    activity_at: str | None = None
    activity_run_id: int | None = None
    # Of the Run's own running Agent step (ADR-0044): when its Attempt started (UTC) and its time
    # limit in minutes. None where it has none, as for a Parent Run whose Child Runs run.
    attempt_started_at: datetime | None = None
    time_limit_minutes: float | None = None


class ToReviewRun(RunItem):
    # The Pull request last known for the Task's branch, as cdeck keeps it: None if none is open.
    pull_request_url: str | None


class DeskRead(BaseModel):
    needs_you: list[NeedsYouRun | NeedsYouSession]
    in_progress: list[InProgressRun]
    to_review: list[ToReviewRun]


def needs_you(run: Run, task: Task) -> bool:
    """Whether a Run is At a Gate, Asking, Failed, or Cancelled by something other than you
    (a Child Run cancelled for its blocker's sake is no news beside the blocker). A Failed or
    Cancelled one does not while its own Task is in Done. The one place that decides; the
    frontend only shows the list.
    """
    if run.state in ("at_gate", "asking"):
        return True
    if task.column == "done":
        return False
    if run.state == "cancelled":
        return run.cancelled_by not in (
            cancelling.USER,
            cancelling.BLOCKER_CANCELLED,
            cancelling.PARENT_CANCELLED,
        )
    return run.state == "failed"


def _latest_runs(db: Db) -> list[tuple[Run, Task, Project]]:
    """Each Task's latest Run with its Task and Project, the Project being not archived."""
    rows = db.exec(
        select(Run, Task, Project)
        .join(Task, col(Task.id) == col(Run.task_id))
        .join(Project, col(Project.id) == col(Task.project_id))
        .where(col(Project.archived).is_(False))
        .order_by(col(Run.id))
    )
    return list({run.task_id: (run, task, project) for run, task, project in rows}.values())


def _steps(db: Db, run: Run) -> list[Step]:
    return list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))


def _last_step_key(steps: list[Step]) -> str | None:
    """The key of the Step a Run has reached last."""
    return steps[-1].key if steps else None


def _children(db: Db, run: Run) -> list[ChildRunItem]:
    items = []
    for child, task in db.exec(
        select(Run, Task)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Run.parent_run_id == run.id)
        .order_by(col(Run.id))
    ):
        steps = _steps(db, child)
        items.append(
            ChildRunItem(
                run_id=child.id,
                task_id=task.id,
                task_title=child.task_title,
                state=child.state,
                step_key=_last_step_key(steps),
                queued_for=_queued_for(child, steps, [])[0],
            )
        )
    return items


def _runs_needing_you(db: Db, latest: list[tuple[Run, Task, Project]]) -> list[NeedsYouRun]:
    """The latest Runs that need you."""
    items = []
    for run, task, project in latest:
        if not needs_you(run, task):
            continue
        steps = _steps(db, run)
        parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
        change = _track_change(run, steps)
        items.append(
            NeedsYouRun(
                **_run_fields(run, task, project, steps),
                children=_children(db, run),
                has_questions=asking_attempt(db, run) is not None,
                parent_run_id=run.parent_run_id,
                parent_task_title=parent.task_title if parent else None,
                track_from=change["from_track"] if change else None,
                track_to=change["to_track"] if change else None,
                dropped_blocker_id=run.dropped_blocker_id,
                dropped_blocker_title=run.dropped_blocker_title,
            )
        )
    return items


def _track_change(run: Run, steps: list[Step]) -> dict | None:
    """The Track change a Run At a Gate asks you to approve, as the Gate records it."""
    if run.state != "at_gate" or not steps or steps[-1].key != TRACK_GATE_KEY:
        return None
    return steps[-1].definition["track_change"]


def _queued_for(run: Run, steps: list[Step], held: list[HeldBy]) -> tuple[str | None, str | None]:
    """What a Queued Run waits for, and when a Plan limit resets. A Run with no Step yet waits
    for its Task's blockers, or its blocker, or else for a free place under the Agent step cap;
    except a Run of a Task, freed but not yet looked at by the observer, which waits for nothing.
    """
    if run.state != "queued":
        return None, None
    if held:
        return queue_wait.TASK_BLOCKED, None
    waiting = [s for s in steps if s.waiting_for]
    if waiting:
        return waiting[-1].waiting_for, waiting[-1].waiting_reset
    if steps:
        return None, None
    if run.blocked_by_run_id is not None:
        return "blocker", None
    return ("cap" if run.parent_run_id is not None else None), None


def _in_progress(db: Db, latest: list[tuple[Run, Task, Project]]) -> list[InProgressRun]:
    """Queued, Running and At a Join Runs, but never one of a Task whose Effort was `trivial` as the
    Run began, or a Child Run.
    """
    items = []
    loaded: dict[int, blockers.Blockers] = {}
    for run, task, project in latest:
        if (
            run.state not in ("queued", "running", "at_join")
            or (run.assessment or {}).get("effort") == "trivial"
            or run.parent_run_id is not None
        ):
            continue
        steps = _steps(db, run)
        if project.id not in loaded:
            loaded[project.id] = blockers.Blockers.load(db, [project.id])
        held = queue_wait.held_by(run, bool(steps), loaded[project.id])
        queued_for, queued_reset = _queued_for(run, steps, held)
        children = _children(db, run)
        line, line_at, _ = activity.running_line(db, [run.id])
        line_of = None
        if line is None and children:
            line, line_at, line_of = activity.running_line(db, [c.run_id for c in children])
        running = _running_agent_attempt(db, run)
        items.append(
            InProgressRun(
                attempt_started_at=running.started_at if running else None,
                time_limit_minutes=extending.time_limit(running) if running else None,
                activity_line=line,
                activity_at=line_at,
                activity_run_id=line_of,
                **_run_fields(run, task, project, steps),
                children=children,
                queued_for=queued_for,
                queued_reset=queued_reset,
                held_by=held,
            )
        )
    return items


def _running_agent_attempt(db: Db, run: Run) -> Attempt | None:
    query = (
        select(Attempt)
        .join(Step, col(Step.id) == col(Attempt.step_id))
        .where(
            Step.run_id == run.id,
            col(Step.type).in_(AGENT_STEP_TYPES),
            Attempt.state == "running",
        )
    )
    return db.exec(query).first()


def _to_review(db: Db, latest: list[tuple[Run, Task, Project]]) -> list[ToReviewRun]:
    """Latest Runs that Completed after a Step that changes files, whose Task is not Done."""
    items = []
    for run, task, project in latest:
        if run.state != "completed" or task.column == "done" or run.parent_run_id is not None:
            continue
        steps = _steps(db, run)
        if not reached_file_changing_step(db, run, steps):
            continue
        items.append(
            ToReviewRun(
                **_run_fields(run, task, project, steps),
                children=_children(db, run),
                pull_request_url=task.pull_request_url,
            )
        )
    return items


def _run_fields(run: Run, task: Task, project: Project, steps: list[Step]) -> dict:
    return {
        "project_id": project.id,
        "project_name": project.name,
        "task_id": task.id,
        "task_title": run.task_title,
        "run_id": run.id,
        "state": run.state,
        "track": run.track,
        "step_key": _last_step_key(steps),
    }


def _name_parents(db: Db, items: list) -> None:
    """Give each item whose Task has a Parent Task that parent's title, in two reads."""
    parent_of = {
        task_id: parent_id
        for task_id, parent_id in db.exec(
            select(Task.id, Task.parent_id).where(
                col(Task.id).in_({i.task_id for i in items}), col(Task.parent_id).is_not(None)
            )
        )
    }
    titles = {
        task_id: title
        for task_id, title in db.exec(
            select(Task.id, Task.title).where(col(Task.id).in_(set(parent_of.values())))
        )
    }
    for item in items:
        item.parent_title = titles.get(parent_of.get(item.task_id))


@router.get("/desk", response_model=DeskRead)
def read_desk(session: SessionDep, host: SessionHostDep):
    """Needs you (the Runs that need you, then the Sessions waiting on you), In progress and To
    review.
    """
    latest = _latest_runs(session)
    archived = set(session.exec(select(Project.id).where(col(Project.archived).is_(True))))
    waiting = [
        NeedsYouSession(
            project_id=live.project_id,
            project_name=live.project_name,
            task_id=live.task_id,
            task_title=live.task_title,
            session_state=live.session_state,
        )
        for live in sessions.list_live(session, host)
        if live.session_state in WAITING_SESSION_STATES and live.project_id not in archived
    ]
    desk = DeskRead(
        needs_you=[*_runs_needing_you(session, latest), *waiting],
        in_progress=_in_progress(session, latest),
        to_review=_to_review(session, latest),
    )
    _name_parents(session, [*desk.needs_you, *desk.in_progress, *desk.to_review])
    return desk
