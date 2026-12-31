"""Adding and removing cdeck's own Labels on a Task (ADR-0036)."""

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel

from cdeck.board import intake, labels
from cdeck.board.authors import RequestAuthor
from cdeck.board.task_lookup import get_task
from cdeck.board.workflow_listing import validation_context
from cdeck.db import lock_out_other_changes
from cdeck.routers.agent_rules import agent_may, refuse_agent_affecting_runs
from cdeck.routers.deps import ReadPathsDep, RunsDep, SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_task_by_id
from cdeck.workflows import label_triggers, queued_runs

router = APIRouter(tags=["labels"])


class LabelAdd(BaseModel):
    name: str
    # The Runs you agreed to Cancel, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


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

    `wontfix` on a Task in Done Cancels the Runs waiting for it as a blocker (ADR-0039): refused
    with `queued_runs` until you answer with every such Run in `runs_answered`, and for an Agent
    with `agent_forbidden`.
    """
    if labels.fold(body.name.strip()) == labels.WONTFIX:
        lock_out_other_changes(session)  # what the Runs wait for must not change before it's saved
        task = get_task(session, task_id)
        act = queued_runs.Act(wontfix_added=(task_id,))
        affected = queued_runs.affected(session, task.project_id, act)
        refuse_agent_affecting_runs(author, f"give T-{task.number} the wontfix Label", affected)
        queued_runs.check_answered(
            affected, body.runs_answered, f"Giving T-{task.number} the wontfix Label"
        )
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
    if intake.holder(session, task) is not None:
        return []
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
