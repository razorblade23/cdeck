"""Claiming a Task for a Session, and letting go (ADR-0036). Anyone may; an Agent only for or from
its own Session.
"""

from fastapi import APIRouter

from cdeck.board import claims, sessions, task_lookup
from cdeck.board.authors import RequestAuthor
from cdeck.board.caller_session import CallerSession
from cdeck.routers.agent_rules import agent_may
from cdeck.routers.deps import SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_tasks

router = APIRouter(tags=["claims"])


@router.post(
    "/tasks/{task_id}/claim",
    response_model=TaskRead,
    dependencies=[agent_may("it may Claim a Task for its own Session")],
)
def claim_task(
    task_id: int, session: SessionDep, host: SessionHostDep, caller_session: CallerSession
):
    """Claim the Task for the Session the request comes from (`X-Cdeck-Session`). Refused from
    outside a Session, or from one that is not live, and where another Session holds it.
    """
    claims.claim_task(session, host, task_id, caller_session)
    return _read(session, host, task_id)


@router.delete(
    "/tasks/{task_id}/claim",
    response_model=TaskRead,
    dependencies=[agent_may("it may release its own Session's Claim")],
)
def release_claim(
    task_id: int,
    session: SessionDep,
    host: SessionHostDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """Let go of the Claim. You may release any; an Agent only its own Session's."""
    claims.release_task(session, host, task_id, author=author, caller_session=caller_session)
    return _read(session, host, task_id)


def _read(session: SessionDep, host: SessionHostDep, task_id: int) -> TaskRead:
    task = task_lookup.get_task(session, task_id)
    return read_tasks([task], sessions.read_states(host))[0]
