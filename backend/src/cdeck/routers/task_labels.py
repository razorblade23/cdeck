"""Adding and removing cdeck's own Labels on a Task (ADR-0036)."""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import labels
from cdeck.board.authors import RequestAuthor
from cdeck.routers.agent_rules import agent_may
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_task_by_id

router = APIRouter(tags=["labels"])


class LabelAdd(BaseModel):
    name: str


@router.post(
    "/tasks/{task_id}/labels",
    response_model=TaskRead,
    dependencies=[agent_may("it may set Labels")],
)
def add_label(
    task_id: int, body: LabelAdd, author: RequestAuthor, session: SessionDep, host: SessionHostDep
):
    labels.add_label(session, task_id, body.name, author)
    return read_task_by_id(session, host, task_id)


@router.delete(
    "/tasks/{task_id}/labels",
    response_model=TaskRead,
    dependencies=[agent_may("it may remove Labels")],
)
def remove_label(task_id: int, name: str, session: SessionDep, host: SessionHostDep):
    labels.remove_label(session, task_id, name)
    return read_task_by_id(session, host, task_id)
