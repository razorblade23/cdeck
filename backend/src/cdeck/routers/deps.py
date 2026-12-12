from collections.abc import Callable, Mapping
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.agents.registry import CLAUDE_CODE, Agent
from cdeck.agents.skill_lister import SkillLister
from cdeck.db import get_session
from cdeck.git import Git
from cdeck.github import GitHub
from cdeck.push_sender import PushSender
from cdeck.session_host import SessionHost
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.runs import Runs


def get_github(request: Request) -> GitHub:
    return request.app.state.github


def get_session_host(request: Request) -> SessionHost:
    return request.app.state.session_host


def get_launcher(request: Request) -> Launcher:
    return request.app.state.launcher


def get_agents(request: Request) -> Mapping[str, Agent]:
    return request.app.state.agents


def get_skill_lister(request: Request) -> SkillLister:
    return request.app.state.agents[CLAUDE_CODE].require_skill_lister()


def get_git(request: Request) -> Git:
    return request.app.state.git


def get_changed(request: Request) -> Callable[[], object]:
    """What tells open pages of a change made after, or apart from, the request."""
    return request.app.state.changes.publish


def get_push_sender(request: Request) -> PushSender:
    return request.app.state.push_sender


def get_read_paths(request: Request) -> ReadPathPolicy:
    return request.app.state.read_paths


def get_runs(request: Request) -> Runs:
    return request.app.state.runs


# SessionDep is a database session; SessionHostDep runs the Sessions of the Agent, and
# LauncherDep is that Agent's adapter for launching it.
SessionDep = Annotated[Session, Depends(get_session)]
GitHubDep = Annotated[GitHub, Depends(get_github)]
SessionHostDep = Annotated[SessionHost, Depends(get_session_host)]
LauncherDep = Annotated[Launcher, Depends(get_launcher)]
AgentsDep = Annotated[Mapping[str, Agent], Depends(get_agents)]
SkillListerDep = Annotated[SkillLister, Depends(get_skill_lister)]
GitDep = Annotated[Git, Depends(get_git)]
ChangedDep = Annotated[Callable[[], object], Depends(get_changed)]
PushSenderDep = Annotated[PushSender, Depends(get_push_sender)]
RunsDep = Annotated[Runs, Depends(get_runs)]
ReadPathsDep = Annotated[ReadPathPolicy, Depends(get_read_paths)]
