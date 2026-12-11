"""What a board change asks of the Session host, so that no Session is stopped or orphaned by
accident, and what the board keeps of a Session before it is gone.

It sits apart from the rules for Sessions, which build on the rules for Tasks and Projects.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.errors import UpstreamFailure
from cdeck.board.models import Task
from cdeck.session_host import LiveSession, SessionHost, SessionHostError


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
    first. There can be several, as with Parallel Sessions, or after it was switched off.
    """
    query = select(Task).where(Task.project_id == project_id, col(Task.id).in_(live))
    return list(db.exec(query.order_by(col(Task.id))))


def holder_data(holder: Task) -> dict[str, Any]:
    """What a refusal carries about one Task whose Session stands in its way."""
    return {
        "project_id": holder.project_id,
        "holding_task_id": holder.id,
        "holding_task_title": holder.title,
    }


@dataclass(frozen=True)
class ReportedConversation:
    """The prompted conversation a Session reports, with the model the Session was launched with,
    which the Task keeps along with it.
    """

    id: str
    model: str | None


def reported_conversations(live: Collection[LiveSession]) -> dict[int, ReportedConversation]:
    """The prompted conversation each of these Sessions reports, by Task id."""
    return {
        s.task_id: ReportedConversation(s.conversation_id, s.model)
        for s in live
        if s.conversation_id is not None
    }


def read_reported_conversations(host: SessionHost) -> dict[int, ReportedConversation]:
    """`reported_conversations` of what the host says now; none if it can't be queried, for what
    is to be done all the same. Ask while holding the database's write lock, so that no newer
    conversation is stored before these are.
    """
    try:
        return reported_conversations(host.live_sessions())
    except SessionHostError:
        return {}


def tasks_behind(db: Session, reported: Mapping[int, ReportedConversation]) -> list[Task]:
    """The Tasks whose stored conversation is not the one reported for them."""
    if not reported:
        return []
    tasks = db.exec(select(Task).where(col(Task.id).in_(reported)))
    return [task for task in tasks if task.conversation_id != reported[task.id].id]


def store_conversations(db: Session, reported: Mapping[int, ReportedConversation]) -> None:
    """Store on each Task the conversation reported for it, which Resume is then to continue, and
    the model its Session was launched with, which Resume is to run with. The caller holds the
    database's write lock and owns the transaction.
    """
    for task in tasks_behind(db, reported):
        task.conversation_id = reported[task.id].id
        task.model = reported[task.id].model
        db.add(task)


def end_session_storing_conversation(db: Session, host: SessionHost, task_id: int) -> None:
    """Stop the Task's Session, having first stored the conversation it reports, while it can
    still tell. The Session is stopped even if it can't be asked.

    The caller holds the database's write lock, and commits once this returns.
    """
    store_conversations(db, read_reported_conversations(host))
    db.flush()  # nothing may be left to fail in the database once the Agent is stopped
    end_session(host, task_id)


def end_session(host: SessionHost, task_id: int) -> None:
    """Stop the Task's Session; one that has already ended is not an error."""
    try:
        host.stop(task_id)
    except SessionHostError as error:
        raise UpstreamFailure("stop_failed", f"Could not stop the Session: {error}") from error
