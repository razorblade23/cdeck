"""Picking up the exchanges of ended Sessions, from which Handoff notes are written.

Each leaves an excerpt of its reply at once. It is then condensed into the written note that
replaces the excerpt, which takes a while, so a thread of its own does that.
"""

import logging
from collections.abc import Callable, Mapping
from threading import Event, Thread
from time import monotonic

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.agents.condenser import Condenser
from cdeck.board import task_numbers
from cdeck.board.models import Task
from cdeck.db import lock_out_other_changes
from cdeck.session_errors import CondensingUnfinished, SessionHostError
from cdeck.session_host import Exchange, SessionHost

logger = logging.getLogger(__name__)

EXCERPT_LENGTH = 200  # characters
# For the condensing calls under way to end once told to, which the app must wait out.
CALLS_STOP_SECONDS = 3.0


# What condenses an Agent's exchanges: its condenser, and the model that asks.
Condensing = tuple[Condenser, str]


def run_pickup(
    engine: Engine,
    host: SessionHost,
    condensing: Mapping[str, Condensing],
    changed: Callable[[], object],
    interval_seconds: float,
    stop: Event,
) -> None:
    """Pick up the exchanges of ended Sessions now and again `interval_seconds` after each time,
    until `stop` is set. Each is condensed by the condenser of the Agent of its Task, with that
    Agent's model, as `condensing` has them by the Agent's key; one whose Agent has none is not
    condensed. `changed` is called after each Handoff note saved.

    Setting `stop` also cuts short the calls condensing exchanges, which this waits a moment
    for. An exchange whose call is cut short, or fails once `stop` is set, is left to be picked
    up at the next start.
    """
    pickup = _Pickup(engine, host, condensing, changed, stop)
    while True:
        pickup.pick_up()
        if stop.wait(interval_seconds):
            break
    pickup.wait_for_calls(CALLS_STOP_SECONDS)


class _Pickup:
    """The pickups of one run of the app."""

    def __init__(
        self,
        engine: Engine,
        host: SessionHost,
        condensing: Mapping[str, Condensing],
        changed: Callable[[], object],
        stop: Event,
    ) -> None:
        self._engine = engine
        self._host = host
        self._condensing = condensing
        self._changed = changed
        self._stop = stop
        # The ids of the exchanges ever given to a thread to condense, none of which is to be
        # condensed again, of those whose thread is not done with them, and of those whose call
        # was cut short, which are to be left as they are.
        self._taken: set[str] = set()
        self._in_progress: set[str] = set()
        self._unfinished: set[str] = set()
        self._threads: list[Thread] = []

    def pick_up(self) -> None:
        """Deal with every exchange of an ended Session that no thread is busy with: save its
        excerpt, where precedence allows, then have it condensed, or else discard it. One that
        fails is tried again at the next pickup. Never raises.
        """
        try:
            ended = self._host.ended_exchanges()
        except SessionHostError:
            return
        except Exception:  # pickup must go on
            logger.exception("Could not read the exchanges of ended Sessions")
            return
        for exchange in ended:
            # In this order, as a thread adds to the second before it leaves the first.
            if exchange.id in self._in_progress or exchange.id in self._unfinished:
                continue
            try:
                self._deal_with(exchange)
            except Exception:  # nor may one exchange keep the others waiting
                logger.exception(
                    "Could not pick up an exchange of %s",
                    task_numbers.log_name(self._engine, exchange.task_id),
                )

    def wait_for_calls(self, seconds: float) -> None:
        """Wait up to this long for the threads condensing exchanges to be done."""
        deadline = monotonic() + seconds
        for thread in self._threads:
            thread.join(max(0.0, deadline - monotonic()))

    def _deal_with(self, exchange: Exchange) -> None:
        # One already taken is only left to discard, which failed when its thread tried.
        if exchange.id not in self._taken:
            if _save_note(self._engine, exchange, _excerpt(exchange.reply), is_excerpt=True):
                self._changed()
            # Asked even if no excerpt was saved, as one saved before a restart is still to be
            # replaced.
            agent = _agent_to_condense(self._engine, exchange)
            if agent in self._condensing:
                self._taken.add(exchange.id)
                self._in_progress.add(exchange.id)
                thread = Thread(
                    target=self._condense,
                    args=(exchange, *self._condensing[agent]),
                    name="handoff-note",
                    daemon=True,  # a call that will not end must not keep the process alive
                )
                self._threads = [other for other in self._threads if other.is_alive()]
                thread.start()
                self._threads.append(thread)
                return
        self._host.discard_exchange(exchange)

    def _condense(self, exchange: Exchange, condenser: Condenser, model: str) -> None:
        """Replace the excerpt with the written note, if the call for it succeeds, and discard
        the exchange. One whose call is cut short is left as it is. Never raises.
        """
        try:
            try:
                note = condenser.condense(exchange, model, self._stop)
            except CondensingUnfinished:
                self._unfinished.add(exchange.id)
                return
            except Exception as error:
                if self._stop.is_set():  # which may be why it failed
                    return
                logger.warning(
                    "No Handoff note was written for %s, which keeps what it had: %s",
                    task_numbers.log_name(self._engine, exchange.task_id),
                    error,
                    # What the condenser did not foresee is worth a traceback.
                    exc_info=not isinstance(error, SessionHostError),
                )
            else:
                if _save_note(self._engine, exchange, note, is_excerpt=False):
                    self._changed()
            self._host.discard_exchange(exchange)
        except Exception:
            logger.exception(
                "Could not deal with an exchange of %s",
                task_numbers.log_name(self._engine, exchange.task_id),
            )
        finally:
            self._in_progress.discard(exchange.id)


def _excerpt(reply: str) -> str:
    """The start of the reply, as one line."""
    one_line = " ".join(line.strip() for line in reply.splitlines() if line.strip())
    return one_line[:EXCERPT_LENGTH].rstrip()


def _task_to_note(db: Session, exchange: Exchange, *, is_excerpt: bool) -> Task | None:
    """The exchange's Task, if a note made from the exchange may become its Handoff note; None if
    the Task is gone or its note is to stay.
    """
    task = db.get(Task, exchange.task_id)
    # A Task created after the Session was launched has only been given the id of its Task.
    if task is None or task.created_at > exchange.session_launched_at:
        return None
    # The time of the note is that of the user's edit, a clearing included, or of the turn an
    # automatic note was made from.
    if task.handoff_at is None or exchange.finished_at > task.handoff_at:
        return task
    # A written note also replaces an automatic note of its own turn, such as the excerpt.
    own_turn = exchange.finished_at == task.handoff_at and not task.handoff_by_user
    return task if own_turn and not is_excerpt else None


def _agent_to_condense(engine: Engine, exchange: Exchange) -> str | None:
    """The key of the Agent that condenses the exchange, the Task's own, if a written note of it
    could be saved as things are. If not, it never can be, so there is nothing to condense.
    """
    with Session(engine) as db:
        task = _task_to_note(db, exchange, is_excerpt=False)
        return None if task is None else task.agent


def _save_note(engine: Engine, exchange: Exchange, text: str, *, is_excerpt: bool) -> bool:
    """Make the text, made from the exchange, its Task's Handoff note, where precedence allows.
    Returns whether it was saved.
    """
    with Session(engine) as db:
        lock_out_other_changes(db)  # the note must not change before this one is saved
        task = _task_to_note(db, exchange, is_excerpt=is_excerpt)
        if task is None:
            return False
        task.write_handoff_note(text, is_excerpt=is_excerpt, by_user=False, at=exchange.finished_at)
        db.add(task)
        db.commit()
    return True
