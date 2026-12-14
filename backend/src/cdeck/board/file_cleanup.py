"""Removing the files uploaded into Sessions once they are no longer wanted: the images of ended
Sessions, and the files of a Task that is gone, or is in Done with no live Session. A Session can
end by itself, so the host has to be told to look again and again.
"""

import logging
from collections.abc import Collection
from functools import partial
from threading import Event

from sqlalchemy import Engine
from sqlmodel import Session, col, or_, select

from cdeck.board.models import Task
from cdeck.board.uploaded_files import owner_of, scope_of
from cdeck.session_host import SessionHost, SessionHostError

logger = logging.getLogger(__name__)


def run_cleanup(engine: Engine, host: SessionHost, interval_seconds: float, stop: Event) -> None:
    """Have the host remove what is no longer wanted now and again `interval_seconds` after each
    time, until `stop` is set.
    """
    removals = (
        host.remove_ended_images,
        partial(host.remove_task_files, scope_of(engine), partial(_kept_owners, engine)),
    )
    while True:
        for remove in removals:
            try:
                remove()
            except SessionHostError:
                pass  # tried again next time
            except Exception:  # the cleanup must go on
                logger.exception("Could not remove uploaded files")
        if stop.wait(interval_seconds):
            break


def _kept_owners(engine: Engine, live_task_ids: Collection[int]) -> set[str]:
    """What names the files of the Tasks that keep them: those not in Done, and those with a live
    Session.
    """
    wanted = or_(col(Task.column) != "done", col(Task.id).in_(live_task_ids))
    with Session(engine) as db:
        scope = scope_of(engine)
        return {owner_of(task, scope) for task in db.exec(select(Task).where(wanted))}
