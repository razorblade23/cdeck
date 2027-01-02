"""Take on and Turn down (ADR-0082): the two ways you take a Task out of Intake, both for you
only. Also reading ahead, which the page asks for as Intake is opened.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from cdeck.board import blockers, finishing, kept_issues, task_lookup
from cdeck.board.caller_session import CallerSession
from cdeck.board.parent_rules import ChildrenAnswer
from cdeck.board.projects import get_project
from cdeck.board.task_numbers import numbers_of
from cdeck.changes import publishes_itself
from cdeck.db import lock_out_other_changes
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    ChangedDep,
    GitDep,
    GitHubDep,
    ReadAheadDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
    TakeOnsDep,
)
from cdeck.routers.dispatch_sheet import merges_without_you
from cdeck.routers.runs import ApprovedText
from cdeck.routers.tasks import CommentsRead, TaskRead, read_task_by_id
from cdeck.workflows import approval, queue_wait, taking_on, task_text
from cdeck.workflows.queue_wait import HeldBy
from cdeck.workflows.take_ons import TakeOnState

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
    # Whether the Issue and its Comments are as read before, and GitHub was not asked.
    kept: bool


class TakeOn(BaseModel):
    # The text you were shown, without which nothing is taken on.
    approved: ApprovedText | None = None
    triage: bool = True  # False: Take on without Triage, which only moves the Task


class TakeOnRead(BaseModel):
    """A Take on that was accepted, and is carried out from here on."""

    take_on: TakeOnState  # what the Task now says of it


class TurnDown(BaseModel):
    # What to do with open Child Tasks, as at a finish.
    children: ChildrenAnswer | None = None
    # The Queued Runs you agreed to start or Cancel, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


@router.post(
    "/projects/{project_id}/intake/read-ahead",
    status_code=204,
    dependencies=[Depends(publishes_itself), user_only("have Intake read ahead")],
)
def read_intake_ahead(project_id: int, session: SessionDep, read_ahead: ReadAheadDep):
    """What the page asks as Intake is opened: have the text of each Linked Task with a Card there
    that has none kept be read, so that `GET .../take-on` answers without waiting for GitHub. It is
    read in the background, and a read that fails is only logged. No page is told of a change.
    """
    read_ahead.ask(session, project_id)


@router.get("/tasks/{task_id}/take-on", response_model=TakeOnSheetRead)
def read_take_on(
    task_id: int,
    session: SessionDep,
    github: GitHubDep,
    runs: RunsDep,
    check: bool = False,
):
    """Refused for a Task that can't be taken on by itself, and for a Linked Task whose Issue is
    not open or can't be read. A Linked Task's Issue and Comments are answered as read before if
    they are kept (`kept`), and with `check` are read from GitHub again.
    """
    since = kept_issues.of(session).mark()
    task = task_lookup.get_task(session, task_id)
    taking_on.check_in_intake(session, task)
    text, kept = task_text.read_in_intake(session, github, task, since, from_kept=not check)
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
        and merges_without_you(session, project, task, workflow.id, workflow.document),
        kept=kept,
    )


@router.post(
    "/tasks/{task_id}/take-on",
    response_model=TakeOnRead,
    status_code=202,
    dependencies=[user_only("take on a Task")],
)
def take_on(task_id: int, body: TakeOn, session: SessionDep, take_ons: TakeOnsDep):
    """Accept the press, which approves what `GET .../take-on` says. The Task is then moved from
    Intake to Later, or to Open under its Parent Task, and what follows is begun, in the
    background: until then it says it is being taken on, and if it can't be, why not. Text that
    changed since you were shown it (`issue_changed`) or an Issue that is not open
    (`issue_not_open`) are such reasons. Refused at once: a Task not in Intake by itself, one
    already being taken on (`already_taking_on`), a missing approved text, and any press once cdeck
    is stopping (`cdeck_stopping`).
    """
    state = take_ons.press(
        session, task_id, approval.Approved.from_issue(body.approved), triage=body.triage
    )
    return TakeOnRead(take_on=state)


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
    take_ons: TakeOnsDep,
):
    """Finish a Task in Intake as `wontfix`. Nothing is written to GitHub. Refused for a Task that
    is being taken on, by itself or with its Parent Task (`already_taking_on`).
    """
    lock_out_other_changes(session)  # no Take on may move the Task from here on
    take_ons.refuse_while_taking_on(session, task_id)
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
