"""Take on and Turn down (ADR-0082): the two ways you take a Task out of Intake, both for you
only.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import blockers, finishing, task_lookup
from cdeck.board.caller_session import CallerSession
from cdeck.board.parent_rules import ChildrenAnswer
from cdeck.board.projects import get_project
from cdeck.board.task_numbers import numbers_of
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import ChangedDep, GitDep, GitHubDep, RunsDep, SessionDep, SessionHostDep
from cdeck.routers.dispatch_sheet import merges_without_you
from cdeck.routers.runs import ApprovedText, RunRead, read_run
from cdeck.routers.tasks import CommentsRead, TaskRead, read_task_by_id
from cdeck.workflows import approval, queue_wait, taking_on, task_text
from cdeck.workflows.models import Run
from cdeck.workflows.queue_wait import HeldBy

router = APIRouter(tags=["intake"])


class TakeOnSheetRead(BaseModel):
    """What the page reads before you press Take on."""

    # The Task's text as it is now, which Take on will be held to.
    approved: ApprovedText
    # A Linked Task's Comments as the timeline shows them, from the same reading of GitHub as
    # `approved`; None for a Local Task.
    comments: CommentsRead | None
    # The Workflow that taking the Task on, with triage, begins: Triage while it is untriaged,
    # else its Track's. None where no Run will begin, and `no_run_reason` then says why.
    workflow_id: str | None
    workflow_name: str | None
    no_run_reason: str | None
    takes_along: list[int]  # the numbers of the Tasks below it that are taken on with it
    held_by: list[HeldBy]  # the Tasks a Run begun now would wait for; none if free
    # Whether that Workflow may merge the Task's branch without you, which the press then covers.
    merges_without_you: bool


class TakeOn(BaseModel):
    # The text you were shown, without which nothing is taken on.
    approved: ApprovedText | None = None
    triage: bool = True  # False: Take on without Triage, which only moves the Task


class TakeOnRead(BaseModel):
    task: TaskRead
    run: RunRead | None  # the Run that began
    no_run_reason: str | None  # why none did, where you did not ask for that


class TurnDown(BaseModel):
    # What to do with open Child Tasks, as at a finish.
    children: ChildrenAnswer | None = None
    # The Queued Runs you agreed to start or Cancel, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


@router.get("/tasks/{task_id}/take-on", response_model=TakeOnSheetRead)
def read_take_on(task_id: int, session: SessionDep, github: GitHubDep, runs: RunsDep):
    """Refused for a Task that can't be taken on by itself, and for a Linked Task whose Issue is
    not open or can't be read.
    """
    task = task_lookup.get_task(session, task_id)
    taking_on.check_in_intake(session, task)
    text = task_text.read(session, github, task, by_number=True)
    read = text.comments_read
    task = task_lookup.get_task(session, task_id)
    found = taking_on.plan(runs, session, task)
    project = get_project(session, task.project_id)
    numbers = sorted(numbers_of(session, found.takes_along).values())
    workflow = found.workflow
    return TakeOnSheetRead(
        approved=ApprovedText.from_read(text),
        comments=None if read is None else CommentsRead.from_read(read),
        workflow_id=workflow.id if workflow else None,
        workflow_name=workflow.name if workflow else None,
        no_run_reason=found.no_run_reason,
        takes_along=numbers,
        held_by=queue_wait.as_held_by(blockers.holding(session, task_id)),
        merges_without_you=workflow is not None
        and workflow.document is not None
        and merges_without_you(project, workflow.document),
    )


@router.post(
    "/tasks/{task_id}/take-on",
    response_model=TakeOnRead,
    dependencies=[user_only("take on a Task")],
)
def take_on(
    task_id: int,
    body: TakeOn,
    session: SessionDep,
    github: GitHubDep,
    runs: RunsDep,
    host: SessionHostDep,
):
    """Move a Task in Intake to Later, or to Open under its Parent Task, and begin what
    `GET .../take-on` says, approved by this press. Text that changed since you were shown it
    (`issue_changed`) or an Issue that is not open (`issue_not_open`) moves nothing.
    """
    run_id, reason = taking_on.take_on(
        runs,
        session,
        github,
        task_id,
        approval.Approved.from_issue(body.approved),
        triage=body.triage,
    )
    run = None if run_id is None else session.get(Run, run_id)
    return TakeOnRead(
        task=read_task_by_id(session, host, task_id),
        run=None if run is None else read_run(session, run, runs),
        no_run_reason=reason,
    )


@router.post(
    "/tasks/{task_id}/turn-down",
    response_model=TaskRead,
    dependencies=[user_only("turn down a Task")],
)
def turn_down(
    task_id: int,
    body: TurnDown,
    session: SessionDep,
    host: SessionHostDep,
    git: GitDep,
    changed: ChangedDep,
    caller_session: CallerSession,
):
    """Finish a Task in Intake as `wontfix`. Nothing is written to GitHub."""
    finishing.turn_down(
        session,
        host,
        git,
        changed,
        task_id,
        children=body.children,
        caller_session=caller_session,
        runs_answered=body.runs_answered,
    )
    return read_task_by_id(session, host, task_id)
