"""Requests about Sessions (not to be confused with database sessions)."""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import sessions
from cdeck.board.continue_fresh_rules import ProgressState, RefusalCode, StopCode
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import ContinueFreshesDep, SessionDep, SessionHostDep
from cdeck.session_host import SessionState

router = APIRouter(tags=["sessions"])


class LimitUseRead(BaseModel):
    used_percentage: int
    resets_at: datetime  # from then on the figure says nothing
    reported_at: datetime  # when the Session first reported these figures


class UsageRead(BaseModel):
    context_percentage: int | None  # of the context window; None while unknown
    five_hour: LimitUseRead | None  # None while the Session has not reported the window
    seven_day: LimitUseRead | None
    model: str | None = None  # of the Session; None while unknown


class ContinueFreshRefusal(BaseModel):
    code: RefusalCode
    message: str  # plain English, ready to show


class ContinueFreshStop(BaseModel):
    code: StopCode
    message: str  # plain English, ready to show


class ContinueFreshProgress(BaseModel):
    state: ProgressState
    reason: ContinueFreshStop | None  # only if it `stopped` or is `note_not_sent`
    note_id: int | None  # of the Continuation Note, once it is saved
    can_cancel: bool  # whether a Cancel would still keep the conversation
    # When it was pressed: the same until it ends, so it tells it from the one before.
    pressed_at: datetime


class ContinueFreshRead(BaseModel):
    available: bool  # whether Continue fresh can be pressed
    refusal: ContinueFreshRefusal | None  # why not; None if it can
    progress: ContinueFreshProgress | None  # of the last one pressed on this Session, if any


class LiveSessionRead(BaseModel):
    task_id: int
    task_number: int
    task_title: str
    project_id: int
    project_name: str
    started_at: datetime
    attach_command: str | None  # joins the Session from a terminal; None for a shared one
    attach_blocked: str | None  # why there is no attach command or Terminal
    session_state: SessionState | None  # None while the Session has reported nothing
    session_state_since: datetime | None  # when that state began; None without one
    usage: UsageRead | None  # None while the Session has reported none
    agent: str  # the key of the Agent the Session runs
    continue_fresh: ContinueFreshRead


@router.get("/sessions", response_model=list[LiveSessionRead])
def list_live_sessions(
    session: SessionDep, host: SessionHostDep, continue_freshes: ContinueFreshesDep
):
    return sessions.list_live(session, host, continue_freshes)


@router.post(
    "/tasks/{task_id}/continue-fresh",
    status_code=204,
    dependencies=[user_only("continue a Session fresh")],
)
def start_continue_fresh(task_id: int, continue_freshes: ContinueFreshesDep) -> None:
    """Ask the Agent of the Task's live Session for a handoff, save it as a Continuation Note,
    clear the conversation and send the fresh one the Task and the Note. How it goes is in
    `continue_fresh` of the live Sessions. Refused if it can't be pressed now.
    """
    continue_freshes.start(task_id)


@router.delete(
    "/tasks/{task_id}/continue-fresh",
    status_code=204,
    dependencies=[user_only("cancel a Continue fresh")],
)
def cancel_continue_fresh(task_id: int, continue_freshes: ContinueFreshesDep) -> None:
    """Stop waiting for the handoff, and clear nothing. The Agent isn't interrupted. None under way
    is no error, and once the conversation is being cleared nothing changes.
    """
    continue_freshes.cancel(task_id)


@router.post(
    "/tasks/{task_id}/continue-fresh/send-note",
    status_code=204,
    dependencies=[user_only("send a Continuation Note")],
)
def send_continuation_note(task_id: int, continue_freshes: ContinueFreshesDep) -> None:
    """Send the newest Continuation Note to the cleared conversation again. Only while the
    progress is `note_not_sent`.
    """
    continue_freshes.send_note(task_id)
