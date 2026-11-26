"""Requests about the Sessions of Claude Code (not to be confused with database sessions)."""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import claude_sessions
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.session_host import SessionState

router = APIRouter(tags=["sessions"])


class LiveSessionRead(BaseModel):
    task_id: int
    task_title: str
    project_id: int
    project_name: str
    started_at: datetime
    attach_command: str  # joins the Session from a terminal
    session_state: SessionState | None  # None while the Session has reported nothing
    session_state_since: datetime | None  # when that state began; None without one


@router.get("/sessions", response_model=list[LiveSessionRead])
def list_live_sessions(session: SessionDep, host: SessionHostDep):
    return claude_sessions.list_live(session, host)
