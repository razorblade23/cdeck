"""What a board change asks of the Session host, so that no Session is stopped or orphaned by
accident.

It sits apart from the rules for Sessions, which build on the rules for Tasks and Projects.
"""

from collections.abc import Collection
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.errors import UpstreamFailure
from cdeck.board.models import Task
from cdeck.session_host import SessionHost, SessionHostError


def live_task_ids(host: SessionHost) -> frozenset[int]:
    """The ids of the Tasks with a live Session, for a change that must not go ahead without
    knowing them. Ask while holding the database's write lock, so that no Start comes between
    the answer and the change.
    """
    try:
        return frozenset(session.task_id for session in host.live_sessions())
    except SessionHostError as error:
        raise UpstreamFailure(
            "sessions_unreadable",
            f"Could not check for live Sessions, so nothing was changed: {error}",
        ) from error


def session_holders(db: Session, project_id: int, live: Collection[int]) -> list[Task]:
    """The Project's Tasks that have a live Session, given the ids of all that do, oldest id
    first. There is more than one only if cdeck didn't open them all.
    """
    query = select(Task).where(Task.project_id == project_id, col(Task.id).in_(live))
    return list(db.exec(query.order_by(col(Task.id))))


def holder_data(holder: Task) -> dict[str, Any]:
    """What a refusal carries about the Task whose Session keeps its Project busy."""
    return {
        "project_id": holder.project_id,
        "holding_task_id": holder.id,
        "holding_task_title": holder.title,
    }


def end_session(host: SessionHost, task_id: int) -> None:
    """Stop the Task's Session; one that has already ended is not an error."""
    try:
        host.stop(task_id)
    except SessionHostError as error:
        raise UpstreamFailure("stop_failed", f"Could not stop the Session: {error}") from error
