"""What a board change asks of the Session host, so that no Session is killed or orphaned by
accident.

It sits apart from the rules for Sessions, which build on the rules for Tasks and Projects.
"""

from cdeck.board.errors import UpstreamFailure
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


def end_session(host: SessionHost, task_id: int) -> None:
    """Stop the Task's Session; one that has already ended is not an error."""
    try:
        host.stop(task_id)
    except SessionHostError as error:
        raise UpstreamFailure("stop_failed", f"Could not stop the Session: {error}") from error
