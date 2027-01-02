"""A Project's Runs, for the Workflows page."""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import col, select

from cdeck.board import blockers, priority
from cdeck.board.models import Task
from cdeck.board.priority import Priority
from cdeck.board.projects import get_project
from cdeck.board.task_numbers import numbers_of
from cdeck.routers.deps import SessionDep
from cdeck.workflows import queue_order, queue_wait
from cdeck.workflows.models import (
    UNFINISHED_RUN_STATES,
    Run,
    RunState,
    Step,
    WaitingFor,
)
from cdeck.workflows.queue_wait import HeldBy

router = APIRouter(tags=["runs"])

# How many finished Runs the list keeps, the most recent.
FINISHED_LIMIT = 20

_UNDER_WAY_ORDER = {state: n for n, state in enumerate(("at_gate", "asking", "at_join", "running"))}


class ProjectRun(BaseModel):
    run_id: int
    task_id: int
    task_number: int
    task_title: str
    workflow_id: str
    workflow_name: str
    state: RunState
    priority: Priority  # its Task's, as the Queue is ordered by it (ADR-0087)
    step_key: str | None  # the Step it has reached last
    created_at: datetime
    finished_at: datetime | None
    # Of a Queued Run: what it waits for, and when a Plan limit that holds it resets.
    queued_for: WaitingFor | None
    queued_reset: str | None
    # Of a Queued Run with `queued_for` `task_blocked`: the Tasks it waits for.
    held_by: list[HeldBy]
    # Of a Queued Run: its place in the Queue, from 1, in the order the Runs will start. The one
    # source of that order; None for a Run that is not Queued.
    queue_position: int | None


@router.get("/projects/{project_id}/runs", response_model=list[ProjectRun])
def list_project_runs(project_id: int, session: SessionDep):
    """The Project's Runs: those At a Gate, Asking, Running, then Queued (in the order they run),
    then the most recent finished ones, newest first.
    """
    get_project(session, project_id)
    task_ids = col(Run.task_id).in_(select(Task.id).where(Task.project_id == project_id))
    unfinished = list(
        session.exec(
            select(Run)
            .where(col(Run.state).in_(UNFINISHED_RUN_STATES), task_ids)
            .order_by(col(Run.id))
        )
    )
    under_way = [run for run in unfinished if run.state != "queued"]
    under_way.sort(key=lambda run: _UNDER_WAY_ORDER[run.state])  # stable: oldest Run first
    queue = queue_order.in_start_order(session, (r for r in unfinished if r.state == "queued"))
    recent = list(
        session.exec(
            select(Run)
            .where(col(Run.state).not_in(UNFINISHED_RUN_STATES), task_ids)
            .order_by(col(Run.id).desc())
            .limit(FINISHED_LIMIT)
        )
    )
    runs = [*under_way, *queue, *recent]
    # The Step a Run has reached last is the one it is on (Steps are recorded in order).
    latest: dict[int, Step] = {}
    for step in session.exec(
        select(Step).where(col(Step.run_id).in_([run.id for run in runs])).order_by(Step.position)
    ):
        latest[step.run_id] = step
    loaded = blockers.Blockers.load(session, [project_id])
    numbers = numbers_of(session, [run.task_id for run in runs])
    given = priority.of_runs(session, runs)
    position = 0
    reads = []
    for run in runs:
        step = latest.get(run.id)
        queued = run.state == "queued"
        position += queued
        held = queue_wait.held_by(run, step is not None, loaded)
        reads.append(
            ProjectRun(
                run_id=run.id,
                task_id=run.task_id,
                task_number=numbers[run.task_id],
                task_title=run.task_title,
                workflow_id=run.workflow_id,
                workflow_name=run.workflow_name,
                state=run.state,
                priority=given[run.id].priority,
                step_key=step.key if step else None,
                created_at=run.created_at,
                finished_at=run.finished_at,
                queued_for=queue_wait.queued_for(
                    held, step.waiting_for if step and queued else None
                ),
                queued_reset=step.waiting_reset if step and queued else None,
                held_by=held,
                queue_position=position if queued else None,
            )
        )
    return reads
