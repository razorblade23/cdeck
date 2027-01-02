"""What each merge by your press is doing, and the claim that it holds on its Task (ADR-0042).

All of it is kept in memory, per database: a restart forgets it, and a merge GitHub made is then
finished by the next Sync. While a merge is working, its Task takes no second merge, no draft, no
Resolution, and no Run: a check before each flush refuses any Run that would become unfinished,
whichever path made it. Finishing the Task moves it to Done, which would Cancel that Run. The same
holds for the Child Tasks combined into its branch, which the merge finishes too; but a Run that was
unfinished on one of them at the press goes on.

The claim is taken with the database's write lock held (`background_merge.accept`), and a Run
begins only with it held, so one of the two always sees the other.
"""

import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from sqlalchemy import event
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session, select

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run

if TYPE_CHECKING:
    from cdeck.board.merging import MergeOutcome

IN_PROGRESS = "merge_in_progress"


@dataclass(frozen=True)
class Progress:
    """Where the latest merge of a Task stands."""

    state: str  # working, failed or merged
    created_at: datetime  # of the Task, whose id another Task may be given once it is deleted
    left_done_at: datetime | None  # of the Task, which changes once it is taken up again
    began: float  # `time.monotonic` as it began
    finishes: frozenset[int] = frozenset()  # the Child Tasks it may finish too
    mode: str | None = None  # finish, merge-local, merge-open or merge-new; None until assessed
    draft: bool = False
    target_branch: str | None = None  # of a Local merge
    pushes: bool = False
    waiting_since: float | None = None  # `time.monotonic` as the wait for checks began
    stop_asked: bool = False  # **Stop waiting** was pressed
    wake: threading.Event = field(default_factory=threading.Event)  # ends a pause of the wait
    reason: str | None = None  # of a failure: a stable code
    message: str | None = None  # and the words for it
    result: "MergeOutcome | None" = None


class Merges:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._by_task: dict[int, Progress] = {}

    def get(self, task: Task) -> Progress | None:
        """The progress of the Task's merge; None where it has none, or one that is out of date."""
        assert task.id is not None
        with self._changed:
            found = self._by_task.get(task.id)
        if found is None or found.created_at != task.created_at:
            return None
        if found.state == "merged" and found.left_done_at != task.left_done_at:
            return None
        return found

    def working(self, task_id: int) -> bool:
        with self._changed:
            found = self._by_task.get(task_id)
        return found is not None and found.state == "working"

    def finishing(self, task_id: int) -> bool:
        """Whether a working merge of its Parent Task may finish the Task."""
        with self._changed:
            return any(
                p.state == "working" and task_id in p.finishes for p in self._by_task.values()
            )

    def claim(self, task: Task, finishes: Iterable[int] = ()) -> Progress | None:
        """Claim the Task for a merge, in place of what an earlier one left, which is returned.
        Refused while one is working. `finishes` are the Child Tasks the merge may finish with it.
        """
        assert task.id is not None
        with self._changed:
            found = self._by_task.get(task.id)
            if found is not None and found.state == "working":
                raise _in_progress(task.id)
            self._by_task[task.id] = Progress(
                "working",
                task.created_at,
                task.left_done_at,
                time.monotonic(),
                finishes=frozenset(finishes),
            )
        return found

    def claimed(self, task_id: int) -> Progress:
        """The Progress of a Task that is claimed."""
        with self._changed:
            return self._by_task[task_id]

    def start_waiting(self, task_id: int) -> Progress:
        """The merge waits for checks from now on, and may be stopped."""
        with self._changed:
            found = replace(self._by_task[task_id], waiting_since=time.monotonic())
            self._by_task[task_id] = found
        return found

    def start_merging(self, task_id: int) -> bool:
        """End the wait to merge; False if it was asked to stop. From now on it can't be."""
        with self._changed:
            found = self._by_task[task_id]
            if found.stop_asked:
                return False
            # Nothing is pushed or opened any more: what is left is the merge itself.
            self._by_task[task_id] = replace(
                found, waiting_since=None, mode="merge-open", draft=False
            )
        return True

    def stop(self, task_id: int) -> bool:
        """Ask a waiting merge to end without merging; False if none is waiting."""
        with self._changed:
            found = self._by_task.get(task_id)
            if found is None or found.state != "working" or found.waiting_since is None:
                return False
            self._by_task[task_id] = replace(found, stop_asked=True)
        found.wake.set()
        return True

    def wake(self, task_id: int) -> None:
        """Have a waiting merge look now."""
        with self._changed:
            found = self._by_task.get(task_id)
        if found is not None:
            found.wake.set()

    def update(self, task_id: int, **changes: Any) -> None:
        with self._changed:
            if (found := self._by_task.get(task_id)) is not None:
                self._by_task[task_id] = replace(found, **changes)
            self._changed.notify_all()

    def release(self, task_id: int, earlier: Progress | None = None) -> None:
        """Give up a claim whose press was refused. What an earlier merge left of a Task it did
        not finish is kept; an earlier failure goes.
        """
        with self._changed:
            self._by_task.pop(task_id, None)
            if earlier is not None and earlier.state == "merged":
                self._by_task[task_id] = earlier
            self._changed.notify_all()

    def wait_until_idle(self, timeout: float) -> bool:
        """Wait for every working merge to end; False if one is still working after `timeout`."""
        with self._changed:
            return self._changed.wait_for(
                lambda: all(p.state != "working" for p in self._by_task.values()), timeout
            )


_MERGES: "WeakKeyDictionary[Any, Merges]" = WeakKeyDictionary()  # by database engine
_MERGES_LOCK = threading.Lock()


def of(bind: Any) -> Merges:
    """The merges of the database `bind` is the engine of."""
    with _MERGES_LOCK:
        if (found := _MERGES.get(bind)) is None:
            found = _MERGES[bind] = Merges()
        return found


def working(db: Session, task_id: int) -> bool:
    return of(db.get_bind()).working(task_id)


def refuse_while_merging(db: Session, task_id: int) -> None:
    if working(db, task_id):
        raise _in_progress(task_id)


def run_refusal(db: BaseSession, task_id: int) -> str | None:
    """Why no Run may begin on the Task while a merge works, in words; None if none stands in
    the way.
    """
    merges = of(db.get_bind())
    if merges.working(task_id):
        return "This Task is being merged: wait for the merge to finish."
    if merges.finishing(task_id):
        return (
            "This Task's Parent Task is being merged, which finishes this Task too: wait for the "
            "merge to finish."
        )
    return None


def refuse_run_while_merging(db: BaseSession, task_id: int) -> None:
    if (message := run_refusal(db, task_id)) is not None:
        raise RuleViolation(IN_PROGRESS, message, task_id=task_id)


def _in_progress(task_id: int) -> RuleViolation:
    return RuleViolation(
        IN_PROGRESS, "This Task is being merged: wait for the merge to finish.", task_id=task_id
    )


@event.listens_for(BaseSession, "before_flush")
def _no_run_while_merging(session: BaseSession, context: object, instances: object) -> None:
    for run in (*session.new, *session.dirty):
        if not isinstance(run, Run) or run.state not in UNFINISHED_RUN_STATES:
            continue
        # A claimed Task had no unfinished Run. A Child Task may have one, which goes on.
        if of(session.get_bind()).working(run.task_id) or not _was_unfinished(session, run):
            refuse_run_while_merging(session, run.task_id)


def _was_unfinished(session: BaseSession, run: Run) -> bool:
    """Whether the database has the Run as unfinished, before what is now to be written."""
    if run.id is None:
        return False
    stored = session.connection().execute(select(Run.state).where(Run.id == run.id)).scalar()
    return stored in UNFINISHED_RUN_STATES


# The Tasks a transaction deletes, whose waiting merges look again once it is committed.
_DELETED = "cdeck_merges_of_deleted_tasks"


@event.listens_for(BaseSession, "before_flush")
def _note_deleted_tasks(session: BaseSession, context: object, instances: object) -> None:
    for gone in session.deleted:
        if isinstance(gone, Task):
            session.info.setdefault(_DELETED, set()).add(gone.id)


@event.listens_for(BaseSession, "after_commit")
def _wake_merges_of_deleted_tasks(session: BaseSession) -> None:
    for task_id in session.info.pop(_DELETED, ()):
        of(session.get_bind()).wake(task_id)
