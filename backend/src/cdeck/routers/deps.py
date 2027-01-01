from collections.abc import Callable, Mapping
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.agents.registry import Agent
from cdeck.board.continue_fresh import ContinueFreshes
from cdeck.db import get_session
from cdeck.git import Git
from cdeck.github import GitHub
from cdeck.push_sender import PushSender
from cdeck.session_host import SessionHost
from cdeck.workflows.draft_notifications import DraftNotifier
from cdeck.workflows.read_ahead import ReadAhead
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.runs import Runs
from cdeck.workflows.take_ons import TakeOns, note_seen


def get_github(request: Request) -> GitHub:
    return request.app.state.github


def get_session_host(request: Request) -> SessionHost:
    return request.app.state.session_host


def get_launcher(request: Request) -> Launcher:
    return request.app.state.launcher


def get_agents(request: Request) -> Mapping[str, Agent]:
    return request.app.state.agents


def get_git(request: Request) -> Git:
    return request.app.state.git


def get_changed(request: Request) -> Callable[[], object]:
    """What tells open pages of a change made after, or apart from, the request."""
    return request.app.state.changes.publish


def get_push_sender(request: Request) -> PushSender:
    return request.app.state.push_sender


def get_continue_freshes(request: Request) -> ContinueFreshes:
    return request.app.state.continue_freshes


def get_wip_limit(request: Request) -> int:
    """How many Tasks Now may hold at once."""
    return request.app.state.wip_limit


def get_read_paths(request: Request) -> ReadPathPolicy:
    return request.app.state.read_paths


def get_draft_notifier(request: Request) -> DraftNotifier:
    return request.app.state.draft_notifier


def get_runs(request: Request) -> Runs:
    return request.app.state.runs


def get_take_ons(request: Request) -> TakeOns:
    return request.app.state.take_ons


def get_read_ahead(request: Request) -> ReadAhead:
    return request.app.state.read_ahead


def get_request_session(
    session: Annotated[Session, Depends(get_session)],
    take_ons: Annotated[TakeOns, Depends(get_take_ons)],
) -> Session:
    """The request's database session, which first notes where each Take on stands."""
    note_seen(session, take_ons)
    return session


# SessionDep is a database session; SessionHostDep runs the Sessions of the Agent, and
# LauncherDep is that Agent's adapter for launching it.
SessionDep = Annotated[Session, Depends(get_request_session)]
GitHubDep = Annotated[GitHub, Depends(get_github)]
SessionHostDep = Annotated[SessionHost, Depends(get_session_host)]
LauncherDep = Annotated[Launcher, Depends(get_launcher)]
AgentsDep = Annotated[Mapping[str, Agent], Depends(get_agents)]
GitDep = Annotated[Git, Depends(get_git)]
ChangedDep = Annotated[Callable[[], object], Depends(get_changed)]
PushSenderDep = Annotated[PushSender, Depends(get_push_sender)]
RunsDep = Annotated[Runs, Depends(get_runs)]
TakeOnsDep = Annotated[TakeOns, Depends(get_take_ons)]
ContinueFreshesDep = Annotated[ContinueFreshes, Depends(get_continue_freshes)]
WipLimitDep = Annotated[int, Depends(get_wip_limit)]
DraftNotifierDep = Annotated[DraftNotifier, Depends(get_draft_notifier)]
ReadPathsDep = Annotated[ReadPathPolicy, Depends(get_read_paths)]
ReadAheadDep = Annotated[ReadAhead, Depends(get_read_ahead)]
