"""The watch on the Session host, which notices what changes there by itself, such as a Session
ending or switching to another conversation. The host has to be asked again and again.
"""

import logging
from collections.abc import Callable, Collection
from threading import Event

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.session_guards import keep_conversations
from cdeck.session_host import LiveSession, SessionHost, SessionHostError

logger = logging.getLogger(__name__)


def run_watch(
    engine: Engine,
    host: SessionHost,
    interval_seconds: float,
    changed: Callable[[], object],
    stop: Event,
) -> None:
    """Ask the host about its Sessions now and again `interval_seconds` after each answer, until
    `stop` is set. The conversations an answer reports are stored on their Tasks, and then
    `changed` is called if the answer differs from the one before.
    """
    seen = _look(host)
    _keep(engine, host, seen)
    while not stop.wait(interval_seconds):
        found = _look(host)
        # Every time, so that what could not be stored, or was overwritten by a Start as it
        # finished, is stored by a later look.
        _keep(engine, host, found)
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


def _keep(engine: Engine, host: SessionHost, found: Collection[LiveSession] | None) -> None:
    """Store the conversations the Sessions report, if the host could be queried."""
    if found is None:
        return
    try:
        with Session(engine) as db:
            keep_conversations(db, host, found)
    except Exception:  # the watch must go on
        logger.exception("Could not store the Sessions' conversations")
