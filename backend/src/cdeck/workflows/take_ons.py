"""Every Take on of this run of the app (ADR-0082), from the press to its end. A press is answered
at once and `taking_on.take_on` is carried out in a thread of its own, up to `AT_ONCE` at a time.
Until the move is saved the Task stays in Intake, marked, and if it is refused the reason stays on
it. The Tasks below it that it takes along are marked too, which is worked out where they are read.
What follows the save, such as starting the Run's first step, is the same thread's, but is no longer
the Task's Take on.

While the database is busy the whole attempt is repeated from its start, reading GitHub again, for
`KEEP_TRYING_SECONDS` from when a thread takes it up. Nothing else is tried again.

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
from dataclasses import dataclass, replace
from functools import partial
from threading import Lock, Thread
from time import monotonic, sleep
from typing import Literal

from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from cdeck.board import task_numbers
from cdeck.board.errors import DomainError, RuleViolation
from cdeck.board.models import Task
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import TaskTree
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
# The refusals that say there is no longer a Task in Intake to take on, so there is none to mark.
_NOTHING_TO_TAKE_ON = frozenset({"task_not_found", "project_not_found", "not_in_intake"})
_SEEN = "take_ons"  # the key in a session's `info`
# The state of each Take on, by Task id, with the stay in Intake it was pressed in.
type Seen = dict[int, tuple[taking_on.Stay, "TakeOnState"]]


class _Stopped(Exception):
    """The app stopped before the Take on was saved."""


@dataclass(frozen=True)
class TakeOnState:
    """Where the Take on of a Task in Intake stands."""

    state: Literal["taking_on", "not_taken_on"]
    reason: str | None = None  # the code of why it was not taken on
    message: str | None = None  # and the reason in words
    # The number of the Parent Task it is taken along with; None for a Take on of its own.
    with_number: int | None = None


TAKING_ON = TakeOnState("taking_on")


@dataclass
class _Record:
    """The latest Take on of one Task, for the stay in Intake it was pressed in."""

    task_id: int
    stay: taking_on.Stay
    approved: approval.Approved
    triage: bool
    state: TakeOnState = TAKING_ON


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
        below = TaskTree.load(db, [task.project_id]).descendants(task_id)
        # A Parent Task's Take on begins nothing, as you were told before you pressed, also if its
        # last Child Task is deleted before it is carried out.
        record = _Record(task_id, taking_on.stay_of(task), approved, triage and not below)
        with self._lock:
            before = self._records.get(task_id)
            under_way = before is not None and before.stay == record.stay
            if under_way and before.state == TAKING_ON:
                raise _being_taken_on(task)
            self._records[task_id] = record
            # They now go with this one, so why one was not taken on by itself is done with.
            for one in below:
                if (old := self._records.get(one)) is not None and old.state != TAKING_ON:
                    del self._records[one]
            self._waiting.append(record)
            if self._carrying < AT_ONCE:
                Thread(target=self._work, name=THREAD_NAME, daemon=True).start()
                self._carrying += 1
        self._changed()
        return record.state

    def seen(self) -> Seen:
        """The state of each Task that has one, by its id, as it is now."""
        with self._lock:
            return {i: (r.stay, r.state) for i, r in self._records.items()}

    def refuse_while_taking_on(self, db: Session, task_id: int) -> None:
        """Refuse what may not be done to a Task that is being taken on, or taken along. To be
        called once other changes are locked out, so that no Take on moves the Task after it.

        Raises NotFound for an unknown Task, and RuleViolation (`already_taking_on`).
        """
        task = get_task(db, task_id)
        found = _state(db, task, self.seen())
        if found is not None and found.state == "taking_on":
            raise _being_taken_on(task, found.with_number)

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._waiting:
                    self._carrying -= 1
                    return
                record = self._waiting.popleft()
            self._carry_out(record)

    def _carry_out(self, record: _Record) -> None:
        refused = self._take_on(record)
        with self._lock:
            if self._records.get(record.task_id) is record:
                if refused is None:
                    del self._records[record.task_id]
                else:
                    record.state = refused
        self._changed()

    def _save(self, record: _Record, db: Session) -> None:
        """Commit the Take on's move, unless the app has stopped, and end its mark."""
        with self._saving:
            with self._lock:
                if self._records.get(record.task_id) is not record:
                    raise _Stopped
            db.commit()
            with self._lock:
                if self._records.get(record.task_id) is record:
                    del self._records[record.task_id]
        self._changed()

    def _is_under_way(self, record: _Record) -> bool:
        """Whether the Take on is still to be saved: not saved yet, nor dropped by a stop."""
        with self._lock:
            return self._records.get(record.task_id) is record

    def _take_on(self, record: _Record) -> TakeOnState | None:
        """Take the Task on, and return why it was not, for the Task to say."""
        give_up_at = monotonic() + KEEP_TRYING_SECONDS
        while self._is_under_way(record):
            try:
                with Session(self._engine) as db:
                    taking_on.take_on(
                        self._runs,
                        db,
                        self._github,
                        record.task_id,
                        record.stay,
                        record.approved,
                        triage=record.triage,
                        save=partial(self._save, record),
                    )
                return None
            except _Stopped:
                return None
            except DomainError as error:
                if error.reason in _NOTHING_TO_TAKE_ON:
                    return None
                return TakeOnState("not_taken_on", error.reason, error.message)
            except Exception as error:
                if isinstance(error, OperationalError) and "database is locked" in str(error):
                    # Once it is saved, or the app has stopped, there is nothing to try again.
                    if self._is_under_way(record) and monotonic() < give_up_at:
                        sleep(PAUSE_SECONDS)
                        continue
                    logger.warning("The database was busy at a Take on: %s", error)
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


def note_seen(db: Session, register: TakeOns) -> None:
    """Have the session keep the state of each Take on as it is now, which `state_of` then gives.
    To be called before the session reads anything.
    """
    db.info[_SEEN] = register.seen()


def state_of(db: Session, task: Task) -> TakeOnState | None:
    """The state of the Task's Take on, for a Task in Intake that has one of its own or is taken
    along by one.
    """
    return _state(db, task, db.info.get(_SEEN, {}))


def _state(db: Session, task: Task, seen: Seen) -> TakeOnState | None:
    if task.column != "intake" or not seen:
        return None
    if (above := _takes_along(db, task, seen)) is not None:
        return replace(TAKING_ON, with_number=above.number)
    return _own(task, seen)


def _own(task: Task, seen: Seen) -> TakeOnState | None:
    assert task.id is not None
    found = seen.get(task.id)
    if found is None or found[0] != taking_on.stay_of(task):
        return None
    return found[1]


def _takes_along(db: Session, task: Task, seen: Seen) -> Task | None:
    """The topmost Parent Task of `task` that is being taken on, if any.

    Its Column is not asked for, but for Done: a Take on that has just moved both may be read with
    the Task still in Intake, which is then to be marked.
    """
    found = None
    parent_id = task.parent_id
    while parent_id is not None and (parent := db.get(Task, parent_id)) is not None:
        if parent.column != "done" and _own(parent, seen) == TAKING_ON:
            found = parent
        parent_id = parent.parent_id
    return found


def _being_taken_on(task: Task, with_number: int | None = None) -> RuleViolation:
    name = task_numbers.name(task.number)
    if with_number is None:
        message = f"{name} is already being taken on."
    else:
        message = f"{name} is being taken on with its Parent Task {task_numbers.name(with_number)}."
    return RuleViolation("already_taking_on", message, task_id=task.id)
