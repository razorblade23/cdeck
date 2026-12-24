"""Adding and removing the blockers of a Task (ADR-0036). Anyone may, an Agent too, except a
removal that would start a Queued Run, which is yours to answer.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import blockers
from cdeck.board.authors import RequestAuthor
from cdeck.board.task_lookup import get_task
from cdeck.board.task_numbers import name_of
from cdeck.db import lock_out_other_changes
from cdeck.routers.agent_rules import agent_may, refuse_agent_affecting_runs
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_task_by_id
from cdeck.workflows import queued_runs

router = APIRouter(tags=["blockers"])


class BlockerAdd(BaseModel):
    blocker_id: int


class BlockerRemove(BaseModel):
    # The Runs you agreed to start, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


@router.post(
    "/tasks/{task_id}/blockers",
    response_model=TaskRead,
    dependencies=[agent_may("it may set blockers")],
)
def add_blocker(task_id: int, body: BlockerAdd, session: SessionDep, host: SessionHostDep):
    """Refused with the reason for a blocker that is the Task, of another Project, above or below
    it in the tree, or that already waits on it.
    """
    blockers.add_blocker(session, task_id, body.blocker_id)
    return read_task_by_id(session, host, task_id)


@router.delete(
    "/tasks/{task_id}/blockers/{blocker_id}",
    response_model=TaskRead,
    dependencies=[agent_may("it may remove blockers that hold no Queued Run alone")],
)
def remove_blocker(
    task_id: int,
    blocker_id: int,
    author: RequestAuthor,
    session: SessionDep,
    host: SessionHostDep,
    body: BlockerRemove | None = None,
):
    """A removal that would start a Queued Run is refused with `queued_runs` until you answer
    with every such Run in `runs_answered`, and for an Agent with `agent_forbidden`.
    """
    lock_out_other_changes(session)  # what the Runs wait for must not change before this is saved
    task = get_task(session, task_id)
    act = queued_runs.Act(links_removed=((task_id, blocker_id),))
    runs = queued_runs.affected(session, task.project_id, act)
    removed = f"{name_of(session, blocker_id)} as a blocker of T-{task.number}"
    refuse_agent_affecting_runs(author, f"remove {removed}", runs)
    queued_runs.check_answered(
        runs,
        body.runs_answered if body else None,
        f"Removing {removed}",
    )
    blockers.remove_blocker(session, task_id, blocker_id)
    return read_task_by_id(session, host, task_id)
