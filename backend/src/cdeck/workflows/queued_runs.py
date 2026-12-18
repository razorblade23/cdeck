"""Which Queued Runs an act on the board would start or Cancel, asked before it is done.

A blocker both orders work and holds the Runs Queued on the Task it blocks (ADR-0039, ADR-0040).
Removing a link, deleting a Task, putting one in Done or giving one in Done `wontfix` can free such
a Run, which then begins, or Cancel it. `affected` works that out from an `Act` with the rules that
already decide it: `Blockers.holding` for what holds a Run, `queue_wait.waiting_runs` for the Runs
that may wait, and the `wontfix` Cancel path (`cancelling.runs_waiting_for`) for what is Cancelled.

A request of yours that would affect one is refused with `queued_runs` until it names every such
Run in `runs_answered` (`check_answered`). The caller holds the write lock and does the act in the
same transaction, so that the act, the freeing and any Cancel are saved together.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session, col

from cdeck.board.blockers import Blockers
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.workflows import cancelling, queue_wait
from cdeck.workflows.models import Run

QUEUED_RUNS = "queued_runs"  # the reason of the refusal


@dataclass(frozen=True)
class Act:
    """What is about to change, as far as blockers go. `links_removed` are (task id, blocker id);
    `done_by_you` are Tasks you put in Done, which are never Unmerged.
    """

    links_removed: tuple[tuple[int, int], ...] = ()
    tasks_deleted: tuple[int, ...] = ()
    done_by_you: tuple[int, ...] = ()
    wontfix_added: tuple[int, ...] = ()


class QueuedRun(BaseModel):
    """A Queued Run an act would start or Cancel, on the Task it is Queued on."""

    id: int
    task_id: int
    task_title: str
    effect: Literal["start", "cancel"]


def affected(db: Session, project_id: int, act: Act) -> list[QueuedRun]:
    """The waiting Runs of the Project the act would start, held before it and by nothing after,
    or Cancel, by dropping a blocker of theirs as `wontfix`, whatever else holds them. One both
    freed and Cancelled is Cancelled. Runs on Tasks it deletes are not named. Child Runs and
    Parent Runs of Run children never wait, so are never named. In the order the Runs were made.
    """
    before = Blockers.load(db, [project_id])
    after = before.after(
        links_removed=act.links_removed,
        tasks_deleted=act.tasks_deleted,
        done_by_you=act.done_by_you,
        wontfix_added=act.wontfix_added,
    )
    cancelled: set[int] = set()
    for task_id in {*act.done_by_you, *act.wontfix_added}:
        if after.dropped(task_id) and not before.dropped(task_id):
            still_blocked = {b.id for b in after.blocks(task_id)}
            cancelled |= {
                run.id
                for run in cancelling.runs_waiting_for(db, task_id)
                if run.id is not None and run.task_id in still_blocked
            }
    runs = db.exec(
        queue_wait.waiting_runs(Run.id, Run.task_id, Task.title)
        .join(Task, col(Task.id) == col(Run.task_id))
        .where(Task.project_id == project_id)
        .order_by(col(Run.id))
    )
    found: list[QueuedRun] = []
    for run_id, task_id, title in runs:
        if task_id in act.tasks_deleted:  # what deleting does to them is not the act's to ask
            continue
        if run_id in cancelled:
            effect: Literal["start", "cancel"] = "cancel"
        elif before.holding(task_id) and not after.holding(task_id):
            effect = "start"
        else:
            continue
        found.append(QueuedRun(id=run_id, task_id=task_id, task_title=title, effect=effect))
    return found


def effects(runs: list[QueuedRun]) -> str:
    """What the act would do to the Runs, as words: "start Run 114 on T-690 and Cancel ..."."""
    parts = []
    for effect, verb in (("start", "start"), ("cancel", "Cancel")):
        named = [f"Run {r.id} on T-{r.task_id}" for r in runs if r.effect == effect]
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
