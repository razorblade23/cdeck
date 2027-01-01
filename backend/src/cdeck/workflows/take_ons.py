"""Every Take on of this run of the app (ADR-0082), from the press to its end. A press is answered
at once and `taking_on.take_on` is carried out in a thread of its own, up to `AT_ONCE` at a time.
Until the move is saved the Task stays in Intake, marked, and if it is refused the reason stays on
it. What follows the save, such as starting the Run's first step, is the same thread's, but is no
longer the Task's Take on.

While the database is busy the whole attempt is repeated from its start, reading GitHub again, for
`KEEP_TRYING_SECONDS` from when a thread takes it up. Nothing else is tried again, and nothing is
once the move is saved.

A Take on that was slow, or failed on a busy database, logs one line saying where its time went.

All of it is kept in memory only. As the app stops the register is emptied, and a Take on that is
not in it saves nothing and is not tried again.

Pages are told of a Task's state by what they read of it. A request's session notes the state as it
begins (`note_seen`), before anything of it is read from the database: a Task that moves meanwhile
is then read either moved or still marked, never in Intake without its mark.
"""

import logging
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from threading import Lock, Thread
from time import monotonic, sleep
from typing import Literal

from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from cdeck import stopwatch
from cdeck.board import task_numbers
from cdeck.board.errors import DomainError, RuleViolation
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import TaskIdentity, get_task, identity_of, is_same_task
from cdeck.github import GitHub
from cdeck.workflows import approval, taking_on
from cdeck.workflows.runs import Runs

logger = logging.getLogger(__name__)

# How many are carried out at once. A further one waits for a place.
AT_ONCE = 4
THREAD_NAME = "take-on"
# How long a stop of the app waits for a move that is being saved just then.
SAVE_WAIT_SECONDS = 5
# How long a Take on is repeated while the database is busy, and the rest before each repeat.
KEEP_TRYING_SECONDS = 120
PAUSE_SECONDS = 1
# A Take on that took longer, from the press to the start of the Run's step, is logged.
SLOW_SECONDS = 3
# The refusals that say there is no longer a Task in Intake to take on, so there is none to mark.
_NOTHING_TO_TAKE_ON = frozenset({"task_not_found", "project_not_found", "not_in_intake"})
_SEEN = "take_ons"  # the key in a session's `info`


class _Stopped(Exception):
    """The app stopped before the Take on was saved."""


@dataclass(frozen=True)
class TakeOnState:
    """Where the Take on of a Task in Intake stands."""

    state: Literal["taking_on", "not_taken_on"]
    reason: str | None = None  # the code of why it was not taken on
    message: str | None = None  # and the reason in words


TAKING_ON = TakeOnState("taking_on")


@dataclass
class _Record:
    """The latest Take on of one Task. A later Task that got its id has none of it."""

    task_id: int
    identity: TaskIdentity
    approved: approval.Approved
    triage: bool
    name: str  # for the log
    state: TakeOnState = TAKING_ON
    watch: stopwatch.Stopwatch = field(default_factory=stopwatch.Stopwatch)
    failed_busy: bool = False


class TakeOns:
    """The register of Take ons. `changed` tells open pages, from any thread."""

    def __init__(
        self, engine: Engine, runs: Runs, github: GitHub, changed: Callable[[], object]
    ) -> None:
        self._engine = engine
        self._runs = runs
        self._github = github
        self._changed = changed
        self._lock = Lock()  # held while a record is looked at or changed, never while one works
        self._saving = Lock()  # held while a move is committed
        self._records: dict[int, _Record] = {}  # by Task id
        self._waiting: deque[_Record] = deque()
        self._carrying = 0  # the threads at work

    @contextmanager
    def running(self) -> Iterator[None]:
        """End the Take ons with the app, as the context ends: none that has not saved does so
        from then on, whatever it waits for, and only one that is saving just then is waited for.
        """
        try:
            yield
        finally:
            with self._lock:
                self._records.clear()
                self._waiting.clear()
            if self._saving.acquire(timeout=SAVE_WAIT_SECONDS):
                self._saving.release()

    def press(
        self, db: Session, task_id: int, approved: approval.Approved | None, *, triage: bool
    ) -> TakeOnState:
        """Accept a Take on of the Task, which is carried out from here on in another thread.
        Nothing but the database is asked, and only read.

        Raises NotFound for an unknown Task, InvalidInput without the approved text, and
        RuleViolation for a Task that is not in Intake by itself or is being taken on already.
        """
        task = get_task(db, task_id)
        taking_on.check_in_intake(db, task)
        if approved is None:
            raise approval.required()
        # Read now, as the database may be busy when the Take on is logged.
        name = f"{task_numbers.name(task.number)} of {get_project(db, task.project_id).name}"
        record = _Record(task_id, identity_of(task), approved, triage, name)
        with self._lock:
            before = self._records.get(task_id)
            under_way = before is not None and before.identity == record.identity
            if under_way and before.state == TAKING_ON:
                raise RuleViolation(
                    "already_taking_on",
                    f"{task_numbers.name(task.number)} is already being taken on.",
                    task_id=task_id,
                )
            self._records[task_id] = record
            self._waiting.append(record)
            if self._carrying < AT_ONCE:
                Thread(target=self._work, name=THREAD_NAME, daemon=True).start()
                self._carrying += 1
        self._changed()
        return record.state

    def seen(self) -> dict[int, tuple[TaskIdentity, TakeOnState]]:
        """The state of each Task that has one, by its id, as it is now."""
        with self._lock:
            return {i: (r.identity, r.state) for i, r in self._records.items()}

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._waiting:
                    self._carrying -= 1
                    return
                record = self._waiting.popleft()
            self._carry_out(record)

    def _carry_out(self, record: _Record) -> None:
        record.watch.turn_to(None)  # it has its place
        with record.watch.on_this_thread():
            refused = self._take_on(record)
        self._log_if_slow(record)
        with self._lock:
            if self._records.get(record.task_id) is record:
                if refused is None:
                    del self._records[record.task_id]
                else:
                    record.state = refused
        self._changed()

    def _log_if_slow(self, record: _Record) -> None:
        total = record.watch.total()
        if total <= SLOW_SECONDS and not record.failed_busy:
            return
        logger.warning(
            "Take on of %s took %.1f s%s: %s.",
            record.name,
            total,
            " and failed on a busy database" if record.failed_busy else "",
            record.watch,
        )

    def _is_held(self, record: _Record) -> bool:
        """Whether the register still has the Take on: it has neither saved nor been dropped."""
        with self._lock:
            return self._records.get(record.task_id) is record

    def _save(self, record: _Record, db: Session) -> None:
        """Commit the Take on's move, unless the app has stopped, and end its mark."""
        with stopwatch.spending(stopwatch.DATABASE), self._saving:
            if not self._is_held(record):
                raise _Stopped
            db.commit()
            with self._lock:
                if self._records.get(record.task_id) is record:
                    del self._records[record.task_id]
        record.watch.turn_to(stopwatch.STEP)  # what is left of the Take on
        self._changed()

    def _take_on(self, record: _Record) -> TakeOnState | None:
        """Take the Task on, and return why it was not, for the Task to say."""
        give_up_at = monotonic() + KEEP_TRYING_SECONDS
        while self._is_held(record):
            unnamed = record.watch.unnamed()
            try:
                with Session(self._engine) as db:
                    taking_on.take_on(
                        self._runs,
                        db,
                        self._github,
                        record.task_id,
                        record.identity,
                        record.approved,
                        triage=record.triage,
                        save=partial(self._save, record),
                    )
                record.watch.turn_to(None)
            except _Stopped:
                return None
            except DomainError as error:
                if error.reason in _NOTHING_TO_TAKE_ON:
                    return None
                return TakeOnState("not_taken_on", error.reason, error.message)
            except Exception as error:
                record.watch.turn_to(None)
                if isinstance(error, OperationalError) and "database is locked" in str(error):
                    # Whatever of the attempt has no name was spent waiting, in whichever statement.
                    waited = record.watch.unnamed() - unnamed
                    record.watch.count(stopwatch.DATABASE, waited)
                    if not self._is_held(record):  # saved already, or the app has stopped
                        record.failed_busy = True
                        logger.warning("The database was busy after a Take on ended: %s", error)
                        return None
                    if monotonic() < give_up_at:
                        with stopwatch.spending(stopwatch.DATABASE):
                            sleep(PAUSE_SECONDS)
                        continue
                    record.failed_busy = True
                    logger.warning("The database stayed busy at a Take on: %s", error)
                    return TakeOnState(
                        "not_taken_on",
                        "database_busy",
                        "The database was busy, so the Task was not taken on. Take it on again.",
                    )
                name = task_numbers.log_name(self._engine, record.task_id)
                logger.exception("Taking on %s", name)
                return TakeOnState(
                    "not_taken_on",
                    "take_on_failed",
                    "cdeck could not take the Task on. Try again.",
                )
            return None
        return None


def note_seen(db: Session, register: TakeOns) -> None:
    """Have the session keep the state of each Take on as it is now, which `state_of` then gives.
    To be called before the session reads anything.
    """
    db.info[_SEEN] = register.seen()


def state_of(db: Session, task: Task) -> TakeOnState | None:
    """The state of the Task's Take on, for a Task in Intake that has one."""
    if task.column != "intake" or task.id is None:
        return None
    found = db.info.get(_SEEN, {}).get(task.id)
    if found is None or not is_same_task(task, found[0]):
        return None
    return found[1]
