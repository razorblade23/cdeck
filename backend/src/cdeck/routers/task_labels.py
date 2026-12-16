"""Adding and removing cdeck's own Labels on a Task (ADR-0036)."""

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel

from cdeck.board import labels
from cdeck.board.authors import RequestAuthor
from cdeck.board.task_lookup import get_task
from cdeck.board.workflow_listing import validation_context
from cdeck.routers.agent_rules import agent_may
from cdeck.routers.deps import ReadPathsDep, RunsDep, SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_task_by_id
from cdeck.workflows import label_triggers

router = APIRouter(tags=["labels"])


class LabelAdd(BaseModel):
    name: str


@router.post(
    "/tasks/{task_id}/labels",
    response_model=TaskRead,
    dependencies=[agent_may("it may set Labels")],
)
def add_label(
    task_id: int,
    body: LabelAdd,
    author: RequestAuthor,
    session: SessionDep,
    host: SessionHostDep,
    runs: RunsDep,
    read_paths: ReadPathsDep,
    background: BackgroundTasks,
):
    """Your adding of a Label is what fires a Trigger (ADR-0036): a new one, or one an Agent,
    cdeck or the Issue's copy had set, which this makes yours. Nobody else's fires.
    """
    project_id = label_triggers.add_and_fire(
        session, task_id, body.name, author, validation_context(session, read_paths)
    )
    if project_id is not None:
        background.add_task(runs.begin_triggered, project_id)  # the firing is saved already
    return read_task_by_id(session, host, task_id)


class LabelTrigger(BaseModel):
    label: str  # as the Workflow's file spells it
    workflow_name: str


@router.get("/tasks/{task_id}/label-triggers", response_model=list[LabelTrigger])
def label_triggers_of(task_id: int, session: SessionDep, read_paths: ReadPathsDep):
    """The Labels that would begin a Run of a Workflow if you added them to the Task now."""
    task = get_task(session, task_id)
    live = label_triggers.live_for(session, task, validation_context(session, read_paths))
    return [
        LabelTrigger(label=w.trigger_label or key, workflow_name=w.name) for key, w in live.items()
    ]


@router.delete(
    "/tasks/{task_id}/labels",
    response_model=TaskRead,
    dependencies=[agent_may("it may remove Labels")],
)
def remove_label(task_id: int, name: str, session: SessionDep, host: SessionHostDep):
    labels.remove_label(session, task_id, name)
    return read_task_by_id(session, host, task_id)
