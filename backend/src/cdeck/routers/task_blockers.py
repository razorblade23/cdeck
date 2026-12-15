"""Adding and removing the blockers of a Task (ADR-0036). Anyone may, an Agent too."""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import blockers
from cdeck.routers.agent_rules import agent_may
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_task_by_id

router = APIRouter(tags=["blockers"])


class BlockerAdd(BaseModel):
    blocker_id: int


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
    dependencies=[agent_may("it may remove blockers")],
)
def remove_blocker(task_id: int, blocker_id: int, session: SessionDep, host: SessionHostDep):
    blockers.remove_blocker(session, task_id, blocker_id)
    return read_task_by_id(session, host, task_id)
