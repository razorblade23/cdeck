"""Which Queued Runs an act on the board would start or Cancel, asked before it is done.

A blocker both orders work and holds the Runs Queued on the Task it blocks (ADR-0039, ADR-0040).
Removing a link, deleting a Task, putting one in Done or giving one in Done `wontfix` can free such
a Run, which then begins, or Cancel it. `affected` works that out from an `Act` with the rules that
already decide it: `Blockers.holding` for what holds a Run, `queue_wait.waiting_runs` for the Runs
that may wait, and `Blockers.dropped` for a blocker whose waiting Runs are Cancelled. A Task you put
in Done asks only where it overrides the Unmerged rule, or drops a blocker as `wontfix`: one with no
branch of its own, or whose work is merged, frees its Runs as it always did.

A request of yours that would affect one is refused with `queued_runs` until it names every such
Run in `runs_answered` (`check_answered`). The caller holds the write lock and does the act in the
same transaction, so that the act, the freeing and any Cancel are saved together. An act that
changes the board on its way, as a move that finishes Child Tasks or makes a Swap, takes a
`Snapshot` first and asks once it knows all it does, before it is committed.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session, col

from cdeck.board.blockers import Blockers, unmerged_once_done
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.workflows import queue_wait
from cdeck.workflows.models import Run

QUEUED_RUNS = "queued_runs"  # the reason of the refusal


@dataclass(frozen=True)
class Act:
    """What is about to change, as far as blockers go. `links_removed` are (task id, blocker id).
    `done_by_you` are Tasks that go to Done, marked as moved by you, so never Unmerged: by a move,
    a Swap or a finish of yours, with any Child Tasks finished as `wontfix` alongside, which are in
    `wontfix_added` too.
    """

    links_removed: tuple[tuple[int, int], ...] = ()
    tasks_deleted: tuple[int, ...] = ()
    done_by_you: tuple[int, ...] = ()
    wontfix_added: tuple[int, ...] = ()


class QueuedRun(BaseModel):
    """A Queued Run an act would start or Cancel, on the Task it is Queued on."""

    id: int
    task_id: int
    task_number: int
    task_title: str
    effect: Literal["start", "cancel"]


class Snapshot:
    """The blockers and waiting Runs of some Projects as they are before an act, read once, so
    that an act that changes the board as it goes can be asked about against how it was.
    """

    def __init__(
        self,
        before: Blockers,
        waiting: list[tuple[int, int, int, str]],
        unmerged_once_done: set[int],
    ) -> None:
        self._before = before
        self._waiting = (
            waiting  # (run id, task id, task number, task title), in the order the Runs were made
        )
        self._unmerged_once_done = unmerged_once_done

    @classmethod
    def load(cls, db: Session, project_ids: Iterable[int]) -> "Snapshot":
        ids = set(project_ids)
        waiting = db.exec(
            queue_wait.waiting_runs(Run.id, Run.task_id, Task.number, Task.title)
            .join(Task, col(Task.id) == col(Run.task_id))
            .where(col(Task.project_id).in_(ids))
            .order_by(col(Run.id))
        )
        return cls(
            Blockers.load(db, ids),
            [(run_id, task_id, number, title) for run_id, task_id, number, title in waiting],
            set(unmerged_once_done(db, ids)),
        )

    def affected(self, act: Act) -> list[QueuedRun]:
        """The waiting Runs the act would start or Cancel. Start: held before it and by nothing
        after, and not freed anyway by a Task going to Done that has no branch of its own or
        whose work is merged, which frees them without asking (ADR-0040). Cancel: waiting for a
        blocker the act drops as `wontfix`, whatever else holds them. One both freed and
        Cancelled is Cancelled. The Runs of a Task the act puts in Done or deletes are its own
        business, and Child Runs and Parent Runs of Run children never wait, so neither is named.
        In the order the Runs were made.
        """
        before = self._before
        after = before.after(
            links_removed=act.links_removed,
            tasks_deleted=act.tasks_deleted,
            done_by_you=act.done_by_you,
            wontfix_added=act.wontfix_added,
        )
        # What would free Runs without asking: a Task in Done that is not Unmerged, whoever put it
        # there. Your own act overrides only the Unmerged rule, and that is what is asked.
        baseline = before.after(
            done_by_you=[t for t in act.done_by_you if t not in self._unmerged_once_done]
        )
        cancelled: set[int] = set()
        for task_id in {*act.done_by_you, *act.wontfix_added}:
            if after.dropped(task_id) and not before.dropped(task_id):
                cancelled |= {b.id for b in after.blocks(task_id)}
        own = {*act.done_by_you, *act.tasks_deleted}
        found: list[QueuedRun] = []
        for run_id, task_id, number, title in self._waiting:
            if task_id in own:
                continue
            if task_id in cancelled:
                effect: Literal["start", "cancel"] = "cancel"
            elif baseline.holding(task_id) and not after.holding(task_id):
                effect = "start"
            else:
                continue
            found.append(
                QueuedRun(
                    id=run_id,
                    task_id=task_id,
                    task_number=number,
                    task_title=title,
                    effect=effect,
                )
            )
        return found


def affected(db: Session, project_id: int, act: Act) -> list[QueuedRun]:
    """The waiting Runs of the Project the act would start or Cancel, as `Snapshot.affected`
    says, read now.
    """
    return Snapshot.load(db, [project_id]).affected(act)


def effects(runs: list[QueuedRun]) -> str:
    """What the act would do to the Runs, as words: "start Run 114 on T-690 and Cancel ..."."""
    parts = []
    for effect, verb in (("start", "start"), ("cancel", "Cancel")):
        named = [f"Run {r.id} on T-{r.task_number}" for r in runs if r.effect == effect]
        if named:
            parts.append(f"{verb} {', '.join(named)}")
    return " and ".join(parts)


def as_data(runs: list[QueuedRun]) -> list[dict]:
    """The Runs as a refusal carries them in `runs`."""
    return [r.model_dump() for r in runs]


def check_answered(runs: list[QueuedRun], answered: list[int] | None, doing: str) -> None:
    """Refuse with `queued_runs` unless every Run is in your answer. `doing` names the act, as
    "Removing T-700 as a blocker of T-690". A Run no longer affected needs no answer.
    """
    missing = [r for r in runs if r.id not in set(answered or [])]
    if missing:
        raise RuleViolation(
            QUEUED_RUNS,
            f"{doing} would {effects(runs)}, Queued and waiting for its blockers. "
            "Confirm to go ahead.",
            runs=as_data(runs),
        )
