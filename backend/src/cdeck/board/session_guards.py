"""What a board change asks of the Session host, so that no Session is stopped or orphaned by
accident, and what the board keeps of a Session before it is gone.

It sits apart from the rules for Sessions, which build on the rules for Tasks and Projects.
"""

from collections.abc import Collection
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.errors import UpstreamFailure
from cdeck.board.models import Task
from cdeck.db import lock_out_other_changes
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


def readable_sessions(host: SessionHost) -> Collection[LiveSession]:
    """The live Sessions, or none if they can't be queried, for what can be done without them."""
    try:
        return host.live_sessions()
    except SessionHostError:
        return []


def _unstored_conversations(db: Session, live: Collection[LiveSession]) -> list[tuple[Task, str]]:
    """The Tasks whose live Session reports a prompted conversation other than the stored one,
    each with the one reported.
    """
    reported = {s.task_id: s.conversation_id for s in live if s.conversation_id is not None}
    if not reported:
        return []
    tasks = db.exec(select(Task).where(col(Task.id).in_(reported)))
    return [
        (task, reported[task.id]) for task in tasks if task.conversation_id != reported[task.id]
    ]


def store_conversations(db: Session, live: Collection[LiveSession]) -> None:
    """Store on each Task the prompted conversation its live Session reports, which Resume is then
    to continue. Take the database's write lock before asking the host for `live`, so that no
    newer conversation is stored in between. The caller owns the transaction.
    """
    for task, conversation_id in _unstored_conversations(db, live):
        task.conversation_id = conversation_id
        db.add(task)


def keep_conversations(db: Session, host: SessionHost, live: Collection[LiveSession]) -> None:
    """Store the conversations as `store_conversations` does, in a transaction of its own.

    `live` is what the host said a moment ago, without the write lock. Only if it holds a
    conversation that isn't stored is the lock taken, and the host asked again.
    """
    changed = bool(_unstored_conversations(db, live))
    db.rollback()  # what was read is read again under the lock
    if changed:
        lock_out_other_changes(db)
        store_conversations(db, readable_sessions(host))
        db.commit()


def end_session(host: SessionHost, task_id: int) -> None:
    """Stop the Task's Session; one that has already ended is not an error."""
    try:
        host.stop(task_id)
    except SessionHostError as error:
        raise UpstreamFailure("stop_failed", f"Could not stop the Session: {error}") from error
