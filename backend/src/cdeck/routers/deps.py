from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from cdeck.db import get_session
from cdeck.github import GitHub


def get_github(request: Request) -> GitHub:
    return request.app.state.github


SessionDep = Annotated[Session, Depends(get_session)]
GitHubDep = Annotated[GitHub, Depends(get_github)]
