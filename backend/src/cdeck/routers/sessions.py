"""Requests about Sessions (not to be confused with database sessions)."""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import sessions
from cdeck.board.continue_fresh import RefusalCode
from cdeck.routers.deps import AgentsDep, SessionDep, SessionHostDep, SessionWatchedDep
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


class ContinueFreshRead(BaseModel):
    available: bool  # whether Continue fresh can be pressed
    refusal: ContinueFreshRefusal | None  # why not; None if it can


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
    session: SessionDep, host: SessionHostDep, agents: AgentsDep, watched: SessionWatchedDep
):
    return sessions.list_live(session, host, agents, watched)
