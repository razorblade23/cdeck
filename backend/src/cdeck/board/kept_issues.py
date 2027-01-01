"""The Issue and Comments of each Linked Task in Intake, as last read from GitHub (ADR-0082), so
that the page can show them again at once. They are kept in memory only, by repo and Issue number.

What is kept for a Task is dropped once a change of its Column, Issue or Parent Task, or its
deletion, is committed, by whatever made it. A read begun before that does not put it back: take a
`mark` before anything is read of the Task, and hand it to `read`.
"""

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from itertools import count
from threading import Lock
from weakref import WeakKeyDictionary

from sqlalchemy import Engine, event, inspect
from sqlalchemy.orm import SessionTransaction
from sqlmodel import Session

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.github import Comments, Issue

Key = tuple[str, int]  # the repo, whose capitalisation GitHub ignores, and the Issue's number
Found = tuple[Issue, Comments]
# The key in a database session's `info` under which it notes the Tasks whose text goes.
_LEAVING = "tasks_whose_kept_text_goes"


@dataclass(eq=False)
class _Read:
    """A read of GitHub under way."""

    begun: int
    found: Future[Found] = field(default_factory=Future)


class KeptIssues:
    def __init__(self) -> None:
        self._lock = Lock()  # never held while GitHub is read
        self._clock = count(1)  # puts marks, reads and drops in order
        self._kept: dict[Key, tuple[int, Found]] = {}  # with when its read began
        self._keys: dict[int, Key] = {}  # by Task id
        self._dropped: dict[int, int] = {}  # by Task id, when it was last dropped
        self._shared: dict[Key, _Read] = {}  # the reads that another request may wait for

    def mark(self) -> int:
        with self._lock:
            return next(self._clock)

    def get(self, repo: str, number: int) -> Found | None:
        with self._lock:
            kept = self._kept.get((repo.casefold(), number))
        return kept[1] if kept else None

    def read(
        self,
        task_id: int,
        repo: str,
        number: int,
        since: int,
        fetch: Callable[[], Found],
        *,
        shared: bool = True,
    ) -> Found:
        """What `fetch` reads of the Task's Issue, which is then kept. With `shared`, a read of the
        Issue that is under way is waited for instead, and what stops it is raised here too. A
        RuleViolation, which says the Issue is not open, drops what is kept.
        """
        key = (repo.casefold(), number)
        with self._lock:
            self._keys[task_id] = key
            under_way = self._shared.get(key) if shared else None
            # Not one begun before what is kept was read: its answer is the older.
            if under_way is None or not self._newest(key, under_way):
                under_way = None
                mine = _Read(next(self._clock))
                if shared:
                    self._shared[key] = mine
        if under_way is not None:
            return under_way.found.result()
        try:
            found = fetch()
        except BaseException as error:
            with self._lock:
                self._end(key, mine)
                if isinstance(error, RuleViolation) and self._newest(key, mine):
                    self._kept.pop(key, None)
            mine.found.set_exception(error)
            raise
        with self._lock:
            self._end(key, mine)
            if self._dropped.get(task_id, 0) < since and self._newest(key, mine):
                self._kept[key] = (mine.begun, found)
        mine.found.set_result(found)
        return found

    def drop(self, task_id: int) -> None:
        with self._lock:
            self._dropped[task_id] = next(self._clock)
            if (key := self._keys.pop(task_id, None)) is not None:
                self._kept.pop(key, None)
                self._shared.pop(key, None)  # a later request reads for itself

    def _end(self, key: Key, read: _Read) -> None:
        if self._shared.get(key) is read:
            del self._shared[key]

    def _newest(self, key: Key, read: _Read) -> bool:
        """Whether nothing is kept from a read begun after this one."""
        kept = self._kept.get(key)
        return kept is None or kept[0] < read.begun


_of_engine: "WeakKeyDictionary[Engine, KeptIssues]" = WeakKeyDictionary()
_of_engine_lock = Lock()


def of(db: Session) -> KeptIssues:
    """Those of the app whose database this is."""
    engine = db.get_bind()
    assert isinstance(engine, Engine)
    with _of_engine_lock:
        return _of_engine.setdefault(engine, KeptIssues())


@event.listens_for(Session, "after_flush")
def _note_leaving(db: Session, _context: object) -> None:
    for row in (*db.dirty, *db.deleted):
        if isinstance(row, Task) and (
            row in db.deleted
            or any(
                inspect(row).attrs[name].history.has_changes()
                for name in ("column", "issue_number", "parent_id")
            )
        ):
            db.info.setdefault(_LEAVING, set()).add(row.id)


@event.listens_for(Session, "after_commit")
def _drop_left(db: Session) -> None:
    for task_id in db.info.pop(_LEAVING, ()):
        of(db).drop(task_id)


@event.listens_for(Session, "after_transaction_end")
def _forget_left(db: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:  # rolled back, so nothing left after all
        db.info.pop(_LEAVING, None)
