"""What each merge by your press is doing, and the claim that it holds on its Task (ADR-0042).

All of it is kept in memory, per database: a restart forgets it, and a merge GitHub made is then
finished by the next Sync. While a merge is working, its Task takes no second merge, no draft, no
Resolution, and no Run: a check before each flush refuses any Run that would become unfinished,
whichever path made it. Finishing the Task moves it to Done, which would Cancel that Run.

The claim is taken with the database's write lock held (`background_merge.accept`), and a Run
begins only with it held, so one of the two always sees the other.
"""

import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from sqlalchemy import event
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session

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
    mode: str | None = None  # finish, merge-local, merge-open or merge-new; None until assessed
    draft: bool = False
    target_branch: str | None = None  # of a Local merge
    pushes: bool = False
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

    def claim(self, task: Task) -> Progress | None:
        """Claim the Task for a merge, in place of what an earlier one left, which is returned.
        Refused while one is working.
        """
        assert task.id is not None
        with self._changed:
            found = self._by_task.get(task.id)
            if found is not None and found.state == "working":
                raise _in_progress(task.id)
            self._by_task[task.id] = Progress(
                "working", task.created_at, task.left_done_at, time.monotonic()
            )
        return found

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


def _in_progress(task_id: int) -> RuleViolation:
    return RuleViolation(
        IN_PROGRESS, "This Task is being merged: wait for the merge to finish.", task_id=task_id
    )


@event.listens_for(BaseSession, "before_flush")
def _no_run_while_merging(session: BaseSession, context: object, instances: object) -> None:
    for run in (*session.new, *session.dirty):
        if (
            isinstance(run, Run)
            and run.state in UNFINISHED_RUN_STATES
            and of(session.get_bind()).working(run.task_id)
        ):
            raise _in_progress(run.task_id)
