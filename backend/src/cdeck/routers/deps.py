from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from cdeck.db import get_session
from cdeck.github import GitHub
from cdeck.session_host import SessionHost


def get_github(request: Request) -> GitHub:
    return request.app.state.github


def get_session_host(request: Request) -> SessionHost:
    return request.app.state.session_host


# SessionDep is a database session; SessionHostDep runs the Sessions of Claude Code.
SessionDep = Annotated[Session, Depends(get_session)]
GitHubDep = Annotated[GitHub, Depends(get_github)]
SessionHostDep = Annotated[SessionHost, Depends(get_session_host)]
