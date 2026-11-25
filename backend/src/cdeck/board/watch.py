"""The watch on the Session host, which notices what changes there by itself, such as a Session
ending. The database holds nothing of this, so the host has to be asked again and again.
"""

import logging
from collections.abc import Callable
from threading import Event

from cdeck.session_host import LiveSession, SessionHost, SessionHostError

logger = logging.getLogger(__name__)


def run_watch(
    host: SessionHost, interval_seconds: float, changed: Callable[[], object], stop: Event
) -> None:
    """Ask the host about its Sessions now and again `interval_seconds` after each answer, until
    `stop` is set. `changed` is called when an answer differs from the one before.
    """
    seen = _look(host)
    while not stop.wait(interval_seconds):
        found = _look(host)
        if found != seen:
            seen = found
            changed()


def _look(host: SessionHost) -> frozenset[LiveSession] | None:
    """The live Sessions as the host reports them, or None if it can't be queried."""
    try:
        return frozenset(host.live_sessions())
    except SessionHostError:
        return None
    except Exception:  # the watch must go on
        logger.exception("Could not watch the Sessions")
        return None
