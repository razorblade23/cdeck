"""Picking up the exchanges of ended Sessions, from which Handoff notes are written."""

import logging
from collections.abc import Callable
from threading import Event

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board.models import Task, utcnow
from cdeck.db import lock_out_other_changes
from cdeck.session_host import Exchange, SessionHost, SessionHostError

logger = logging.getLogger(__name__)

EXCERPT_LENGTH = 200  # characters


def run_pickup(
    engine: Engine,
    host: SessionHost,
    changed: Callable[[], object],
    interval_seconds: float,
    stop: Event,
) -> None:
    """Pick up the exchanges of ended Sessions now and again `interval_seconds` after each time,
    until `stop` is set. `changed` is called after each Handoff note saved.
    """
    while True:
        _pick_up(engine, host, changed)
        if stop.wait(interval_seconds):
            return


def _pick_up(engine: Engine, host: SessionHost, changed: Callable[[], object]) -> None:
    """Deal with every exchange of an ended Session: save its excerpt, where precedence allows,
    and discard it. One that fails is tried again at the next pickup. Never raises.
    """
    try:
        ended = host.ended_exchanges()
    except SessionHostError:
        return
    except Exception:  # pickup must go on
        logger.exception("Could not read the exchanges of ended Sessions")
        return
    for exchange in ended:
        try:
            if _save_excerpt(engine, exchange):
                changed()
            host.discard_exchange(exchange)
        except Exception:  # nor may one exchange keep the others waiting
            logger.exception("Could not pick up an exchange of Task %s", exchange.task_id)


def _excerpt(reply: str) -> str:
    """The start of the reply, as one line."""
    one_line = " ".join(line.strip() for line in reply.splitlines() if line.strip())
    return one_line[:EXCERPT_LENGTH].rstrip()


def _save_excerpt(engine: Engine, exchange: Exchange) -> bool:
    """Make an excerpt of the reply the Task's Handoff note, unless the Task is gone or its note
    is as new as the exchange's turn. Returns whether it was saved.
    """
    with Session(engine) as db:
        lock_out_other_changes(db)  # the note must not change before this one is saved
        task = db.get(Task, exchange.task_id)
        # A Task created after the Session was launched has only been given the id of its Task.
        if task is None or task.created_at > exchange.session_launched_at:
            return False
        # The time of the note is that of the user's edit, a clearing included, or of the turn an
        # automatic note was made from.
        if task.handoff_at is not None and exchange.finished_at <= task.handoff_at:
            return False
        task.sqlmodel_update(
            {
                "handoff_text": _excerpt(exchange.reply),
                "handoff_is_excerpt": True,
                "handoff_by_user": False,
                "handoff_at": exchange.finished_at,
                "updated_at": utcnow(),
            }
        )
        db.add(task)
        db.commit()
    return True
