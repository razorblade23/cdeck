"""The watch on the Session host, which notices what changes there by itself, such as a Session
ending or switching to another conversation. The host has to be asked again and again.
"""

import logging
from collections.abc import Callable, Collection
from threading import Event

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.session_guards import (
    read_reported_conversations,
    reported_conversations,
    store_conversations,
    tasks_behind,
)
from cdeck.db import lock_out_other_changes
from cdeck.session_host import LiveSession, SessionHost, SessionHostError

logger = logging.getLogger(__name__)


def run_watch(
    engine: Engine,
    host: SessionHost,
    changed: Callable[[], object],
    looked: Callable[[frozenset[LiveSession] | None], object],
    ended: Callable[[int], object],
    follow: Callable[[], object],
    interval_seconds: float,
    stop: Event,
) -> None:
    """Ask the host about its Sessions now and again `interval_seconds` after each answer, until
    `stop` is set. The conversations an answer reports are stored on their Tasks, and then
    `changed` is called if the answer differs from the one before.

    `looked` is given every answer as soon as it comes, while it still holds, the same as the one
    before or not, and None if the host couldn't be queried. It must not raise, nor take long.

    `ended` is given, once, the id of each Task found without the live Session it had when the
    host was last queried successfully; a failed query says nothing of any Session. It must not
    raise, nor take long. A Session that ended before the watch first saw it goes unnoticed.

    `follow` is called at the end of each round, for what else has to be looked at as often. It
    must not raise, and what takes long there delays the next look.
    """
    seen = _look(host)
    looked(seen)
    live = _task_ids(seen) if seen is not None else frozenset()  # when last queried successfully
    _catch_up_conversations(engine, host, seen)
    while not stop.wait(interval_seconds):
        found = _look(host)
        looked(found)  # first, as what follows can take a while
        if found is not None:
            for task_id in sorted(live - _task_ids(found)):
                ended(task_id)
            live = _task_ids(found)
        # Every time, so that what could not be stored, or was overwritten by a Start as it
        # finished, is stored by a later look.
        _catch_up_conversations(engine, host, found)
        if found != seen:
            seen = found
            changed()
        follow()


def _task_ids(found: Collection[LiveSession]) -> frozenset[int]:
    return frozenset(session.task_id for session in found)


def _look(host: SessionHost) -> frozenset[LiveSession] | None:
    """The live Sessions as the host reports them, or None if it can't be queried."""
    try:
        return frozenset(host.live_sessions())
    except SessionHostError:
        return None
    except Exception:  # the watch must go on
        logger.exception("Could not watch the Sessions")
        return None


def _catch_up_conversations(
    engine: Engine, host: SessionHost, found: Collection[LiveSession] | None
) -> None:
    """Store the conversations the Sessions report that are not stored yet, if the host could be
    queried. Never raises.

    `found` is what the host said a moment ago, without the write lock. Only if it holds a
    conversation that isn't stored is the lock taken, and the host asked again.
    """
    if found is None:
        return
    try:
        with Session(engine) as db:
            behind = tasks_behind(db, reported_conversations(found))
            db.rollback()  # what was read is read again under the lock
            if behind:
                lock_out_other_changes(db)
                store_conversations(db, read_reported_conversations(host))
                db.commit()
    except Exception:  # the watch must go on
        logger.exception("Could not store the Sessions' conversations")
