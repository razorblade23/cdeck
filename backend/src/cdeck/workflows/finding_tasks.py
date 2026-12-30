"""The Task cdeck makes of each finding a step deferred, when its Run ends (ADR-0070, ADR-0075).

`make` is the one way such a Task is made. It takes what `findings.of_run` calls `deferred`, so
whatever is laid on the lists there counts. It is not a step: a session event calls it in the
transaction that ends a Run, however it ends, so the Run ends and every Task of its findings is
saved together, or none of it is.

A row records each finding dealt with, by Run, step and number. It outlives the Task made, so that
deleting that Task doesn't make it again. A Run's rows go with the Run.
"""

import re

from sqlalchemy import Index, event, inspect
from sqlalchemy.orm import Session as SASession
from sqlalchemy.orm import SessionTransaction
from sqlmodel import Field, Session, SQLModel, col, delete, select

from cdeck.board import blockers, labels, task_numbers
from cdeck.board.errors import NotFound
from cdeck.board.models import Project, Task
from cdeck.board.task_lookup import get_task_by_number
from cdeck.workflows import findings
from cdeck.workflows.models import Run

_ENDED = ("completed", "failed", "cancelled")
# The key in a database session's `info` under which it notes the Runs that ended.
_JUST_ENDED = "runs_that_ended"
# What names a Task in `covered_by`: `T-12` or a bare number, short enough for the database.
_TASK_NAME = re.compile(r"\s*(?:T-)?([0-9]{1,15})\s*", re.IGNORECASE)


class FindingTask(SQLModel, table=True):
    """What became of deferred finding `number` of step `step_key` of Run `run_id`: the Task made
    for it, or with `covered` the unfinished Task that covered it, so that none was made.
    """

    __table_args__ = (Index("ix_findingtask_finding", "run_id", "step_key", "number", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    step_key: str
    number: int
    # None once the Task made is deleted.
    task_id: int | None = Field(default=None, foreign_key="task.id", index=True)
    covered: bool = False


def make(db: Session, run: Run) -> None:
    """Make a Task of each finding deferred in the latest list of each step of the Run that has
    none yet and that no unfinished Task covers, without committing.
    """
    origin = db.get(Task, run.task_id)
    if origin is None:
        return
    project = db.get(Project, origin.project_id)
    if project is None or project.archived:
        return
    assert run.id is not None
    rows = _rows(db, run.id)
    for listed in findings.of_run(db, run):
        for finding in listed.findings:
            if finding["state"] != "deferred":
                continue
            number = int(finding["number"])
            row = rows.get((listed.key, number))
            if row is not None and not row.covered:
                continue  # made, whether or not that Task is still there
            row = row or FindingTask(run_id=run.id, step_key=listed.key, number=number)
            covering = _named(db, origin, finding["covered_by"])
            row.covered = covering is not None and covering.column != "done"
            task = covering if row.covered else _create(db, run, origin, listed.key, finding)
            assert task is not None
            row.task_id = task.id
            db.add(row)
            rows[listed.key, number] = row


def _rows(db: Session, run_id: int) -> dict[tuple[str, int], FindingTask]:
    query = select(FindingTask).where(FindingTask.run_id == run_id)
    return {(row.step_key, row.number): row for row in db.exec(query)}


def _named(db: Session, origin: Task, name: str) -> Task | None:
    """The Task of the Project that `covered_by` names, or None where it names none, or the Run's
    own Task `origin`: that one ends with this work, and the finding would be lost with it.
    """
    matched = _TASK_NAME.fullmatch(name)
    if matched is None:
        return None
    try:
        task = get_task_by_number(db, origin.project_id, int(matched[1]))
    except NotFound:
        return None
    return None if task.id == origin.id else task


def _create(db: Session, run: Run, origin: Task, step_key: str, finding: dict) -> Task:
    from cdeck.board import tasks  # here: `board.tasks` imports `workflows.runs`, which needs this

    number = int(finding["number"])
    came_from = task_numbers.name(origin.number)
    title = " ".join(finding["title"].split()) or f"Finding #{number} of {came_from}"
    task = tasks.add_task(
        db, origin.project_id, title, _body(run, came_from, step_key, finding), "later"
    )
    assert task.id is not None and origin.id is not None
    labels.put_label(db, task.id, "needs-triage", "cdeck", run.id)
    if not finding["older"]:
        blockers.put_blocker(db, task.id, origin.id)
    return task


def _body(run: Run, came_from: str, step_key: str, finding: dict) -> str:
    parts = [
        f"Deferred from {came_from}, Run R-{run.id}: finding #{int(finding['number'])} of the "
        f"step `{step_key}`."
    ]
    for key, label in (
        ("problem", "Problem"),
        ("where", "Where"),
        ("trigger", "Trigger"),
        ("path", "Path"),
        ("outcome", "Outcome"),
        ("reason", "Why it was deferred"),
    ):
        if said := finding[key].strip():
            parts.append(f"**{label}:** {said}")
    return "\n\n".join(parts)


def links(
    db: Session, run: Run, listed: list[findings.StepFindings]
) -> dict[tuple[str, int], tuple[Task, bool]]:
    """For each deferred finding of the lists that has one, by step and number: its Task, and
    whether that Task covers it rather than was made of it.
    """
    origin = db.get(Task, run.task_id)
    if origin is None:
        return {}
    assert run.id is not None
    rows = _rows(db, run.id)
    found: dict[tuple[str, int], tuple[Task, bool]] = {}
    for one in listed:
        for finding in one.findings:
            if finding["state"] != "deferred":
                continue
            key = one.key, int(finding["number"])
            row = rows.get(key)
            if row is not None and not row.covered:
                task = None if row.task_id is None else db.get(Task, row.task_id)
                if task is not None:
                    found[key] = task, False
                continue
            covering = _named(db, origin, finding["covered_by"])
            if covering is None:
                continue
            # Before the Run has dealt with it, only an unfinished Task covers it.
            if covering.column != "done" or (row is not None and row.task_id == covering.id):
                found[key] = covering, True
    return found


def forget(db: Session, task_id: int) -> None:
    """Let go of a Task that is being deleted, without committing. A finding it was made of stays
    dealt with; one it covered does not.
    """
    for row in db.exec(select(FindingTask).where(FindingTask.task_id == task_id)).all():
        if row.covered:
            db.delete(row)
        else:
            row.task_id = None
            db.add(row)


def forget_runs(db: Session, run_ids: list[int | None]) -> None:
    """Drop the rows of Runs that are being deleted, without committing."""
    ids = [i for i in run_ids if i is not None]
    if ids:
        db.exec(delete(FindingTask).where(col(FindingTask.run_id).in_(ids)))  # type: ignore[call-overload]


@event.listens_for(SASession, "after_flush")
def _note_ended(db: SASession, _context: object) -> None:
    for row in (*db.new, *db.dirty):
        if (
            isinstance(row, Run)
            and row.state in _ENDED
            and inspect(row).attrs.state.history.has_changes()
        ):
            db.info.setdefault(_JUST_ENDED, set()).add(row.id)


@event.listens_for(SASession, "before_commit")
def _make_of_ended(db: SASession) -> None:
    if db.in_nested_transaction():  # a savepoint: the Run may yet go on
        return
    db.flush()  # which notes the Runs ended by what was not flushed yet
    for run_id in sorted(db.info.pop(_JUST_ENDED, ())):
        run = db.get(Run, run_id)  # gone with its Task, which makes none
        if run is not None and run.state in _ENDED:
            assert isinstance(db, Session)
            make(db, run)


@event.listens_for(SASession, "after_transaction_end")
def _forget_ended(db: SASession, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        db.info.pop(_JUST_ENDED, None)
