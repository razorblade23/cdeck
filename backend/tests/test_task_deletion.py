"""Deleting a Task leaves no row behind that refers to it or to its Runs, except where it is kept
on purpose.

The tables and columns come from the models. A new column that is a foreign key, or whose name
ends in `_id`, fails here until it is classed below, and one classed as `CLEANED` or `KEPT` fails
until `_seed` has a row holding the deleted Task's id, or one of its Runs' (see `docs/testing.md`).
"""

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest
from migrated_database import fill_migrated
from sqlalchemy import Column, Engine, ForeignKey, Integer, MetaData, Table, inspect, select
from sqlmodel import Session, SQLModel

from cdeck.board import tasks
from cdeck.board.blockers import TaskBlocker
from cdeck.board.claims import TaskClaim
from cdeck.board.label_table import TaskLabel
from cdeck.board.models import Note, Project, Task, TaskAlias, utcnow
from cdeck.board.pending_links import PendingLink
from cdeck.board.project_drafts import ProjectDraft
from cdeck.db import make_engine
from cdeck.workflows.created_tasks import CreatedTask
from cdeck.workflows.drafts import WorkflowDraft
from cdeck.workflows.finding_task_table import FindingTask
from cdeck.workflows.models import (
    Attempt,
    Run,
    Step,
    StoppingAgent,
    TriggerFiring,
    TriggerNote,
)
from cdeck.workflows.run_blockers import RunBlocker

# Ids in ranges of their own, so that a value tells whose it is.
DELETED, OTHER, CHILD = 101, 102, 103
# The deleted Task's Runs and their Step.
RUN, LATER_RUN, STEP = 201, 203, 301
# The other Task's.
OTHER_RUN, OTHER_STEP = 202, 302
GONE = {DELETED, RUN, LATER_RUN, STEP}

# No row holds the deleted Task's id, or one of its Runs', in these afterwards.
CLEANED = {
    "attempt.step_id",  # a Run's Step, which goes with it
    "createdtask.run_id",
    "createdtask.task_id",
    "findingtask.run_id",
    "findingtask.task_id",
    "note.run_id",
    "note.superseded_by_task_id",
    "note.task_id",
    "pendinglink.task_id",
    "projectdraft.task_id",
    "run.carried_from_run_id",
    "run.follow_on_run_id",
    "run.parent_run_id",
    "run.task_id",
    "runblocker.blocked_by_run_id",
    "runblocker.run_id",
    "step.run_id",
    "task.assessment_run_id",
    "task.parent_id",
    "taskblocker.blocker_id",
    "taskblocker.task_id",
    "taskclaim.holder_task_id",
    "taskclaim.task_id",
    "tasklabel.task_id",
    "triggerfiring.task_id",
    "triggernote.task_id",
    "workflowdraft.task_id",
}
# Something of these stays on purpose.
KEPT = {
    "task_alias.task_id": "The alias stays reserved, pointing at no Task, so that an old number "
    "never leads to another Task.",
    "stoppingagent.task_id": "The record of an Agent still stopping stays, pointing at no Task, "
    "so that it goes on counting as running and the limits hold.",
    "run.dropped_blocker_id": "Another Task's Run keeps the note of a dropped blocker, so that "
    "you still see why it was Cancelled.",
    "run.blocked_by_run_id": "Another Task's Child Run keeps the id of a first blocking Run that "
    "is gone, by which a Parent's Retry knows that it builds on a deleted Task.",
    "tasklabel.run_id": "A Label that a Run gave a Task that stays keeps the Run's id, by which "
    "Sync knows that a `wontfix` isn't its own.",
}
NOT_A_TASK_OR_RUN_ID = {
    "attempt.conversation_id",
    "dismissal.project_id",
    "idea.project_id",
    "note.superseded_by_note_id",  # a Note's id
    "projectdraft.project_id",
    "run.workflow_id",
    "starterskill.project_id",
    "stoppingagent.project_id",
    "task.conversation_id",
    "task.project_id",
    "task.source_idea_id",
    "task_alias.project_id",
    "triggerfiring.project_id",
    "triggerfiring.workflow_id",
    "workflowdraft.file_id",
}


def _id_columns(metadata: MetaData) -> Iterator[Column]:
    for table in metadata.sorted_tables:
        for column in table.columns:
            if column.foreign_keys or column.name.endswith("_id"):
                yield column


def _problems(
    metadata: MetaData, engine: Engine, classed: Iterable[str], not_ids: Iterable[str]
) -> list[str]:
    """What keeps the deletion test from vouching for every column, with the Task still there."""
    found = []
    with engine.connect() as connection:
        for column in _id_columns(metadata):
            name = f"{column.table.name}.{column.name}"
            if name in not_ids:
                continue
            if name not in classed:
                found.append(f"{name} is not classed")
            elif not GONE & set(connection.execute(select(column)).scalars()):
                found.append(f"{name} has no row with the deleted Task's ids")
    return found


def _run(id: int, task_id: int, **fields: Any) -> Run:
    return Run(
        id=id,
        task_id=task_id,
        workflow_id="triage",
        workflow_name="triage",
        workflow={},
        task_title="t",
        **{"state": "completed", **fields},
    )


def _attempt(step_id: int, directory: Path) -> Attempt:
    return Attempt(
        step_id=step_id, number=1, state="succeeded", directory=str(directory), limits={}
    )


def _seed(engine: Engine, tmp_path: Path) -> list[SQLModel]:
    """A row referring to the deleted Task in every table that can, beside the rows of other Tasks.
    Returns those of them that the deletion must leave as they are.
    """
    projects = [Project(id=i, name=f"p{i}", working_dir=str(tmp_path)) for i in (1, 2)]
    draft = {"text": "", "is_new": True, "version": None, "reason": ""}
    lists = {"kinds": [], "areas": [], "tracks": [], "version": "", "reason": ""}
    firing = {"project_id": 1, "label": "l", "workflow_id": "w", "title": "t", "body": ""}
    note = {"workflow_name": "w", "label": "l", "reason": "r", "message": "m"}
    stopping = {"project_id": 1, "supervisor_pid": 1}

    gone: list[SQLModel] = [
        Task(id=DELETED, project_id=1, title="deleted", position=2, assessment_run_id=RUN),
        _run(RUN, DELETED, follow_on_run_id=LATER_RUN),
        _run(LATER_RUN, DELETED, carried_from_run_id=RUN),
        Step(id=STEP, run_id=RUN, key="s", position=0, type="agent", state="succeeded"),
        _attempt(STEP, tmp_path / "gone"),
        Note(task_id=DELETED, author="cdeck", text="n", run_id=RUN),
        TaskLabel(task_id=DELETED, name="a", key="a", origin="user"),
        PendingLink(task_id=DELETED, kind="blocker", other_issue_number=1),
        TaskBlocker(task_id=DELETED, blocker_id=OTHER),
        TaskBlocker(task_id=OTHER, blocker_id=DELETED),
        TaskClaim(task_id=DELETED, holder_task_id=OTHER, session_key="k"),
        TaskClaim(task_id=CHILD, holder_task_id=DELETED, session_key="k"),
        CreatedTask(run_id=RUN, step_key="s", position=0, task_id=CHILD),
        CreatedTask(run_id=OTHER_RUN, step_key="s", position=0, task_id=DELETED),
        FindingTask(run_id=RUN, step_key="s", number=1, task_id=CHILD),
        FindingTask(run_id=OTHER_RUN, step_key="s", number=1, task_id=DELETED, covered=True),
        RunBlocker(run_id=OTHER_RUN, blocked_by_run_id=RUN, position=0),
        RunBlocker(run_id=RUN, blocked_by_run_id=OTHER_RUN, position=0),
        WorkflowDraft(file_id="gone", task_id=DELETED, **draft),
        ProjectDraft(project_id=1, task_id=DELETED, **lists),
        TriggerFiring(task_id=DELETED, detected_at=utcnow(), **firing),
        TriggerNote(task_id=DELETED, **note),
    ]
    # These stay too, but a column that refers to the deleted Task or its Run is emptied.
    changed: list[SQLModel] = [
        Note(
            task_id=OTHER,
            author="agent",
            text="old",
            superseded_by_task_id=DELETED,
            superseded_marked_by="agent",
            superseded_at=utcnow(),
        ),
        Task(id=CHILD, project_id=1, title="child", position=1, parent_id=DELETED),
        _run(
            OTHER_RUN,
            OTHER,
            state="cancelled",
            parent_run_id=RUN,
            blocked_by_run_id=RUN,
            dropped_blocker_id=DELETED,
        ),
        TaskAlias(project_id=1, number=900, task_id=DELETED),
        StoppingAgent(task_id=DELETED, directory="gone", **stopping),
        # Made of a finding: it stays, so that the Task is not made again.
        FindingTask(run_id=OTHER_RUN, step_key="s", number=2, task_id=DELETED),
    ]
    untouched: list[SQLModel] = [
        Task(id=OTHER, project_id=1, title="other", position=0),
        Step(id=OTHER_STEP, run_id=OTHER_RUN, key="s", position=0, type="agent"),
        _attempt(OTHER_STEP, tmp_path / "other"),
        Note(task_id=OTHER, author="cdeck", text="n", run_id=OTHER_RUN),
        TaskLabel(task_id=CHILD, name="made", key="made", origin="cdeck", run_id=RUN),
        TaskLabel(task_id=OTHER, name="a", key="a", origin="cdeck", run_id=OTHER_RUN),
        PendingLink(task_id=OTHER, kind="blocker", other_issue_number=1),
        TaskBlocker(task_id=OTHER, blocker_id=CHILD),
        TaskClaim(task_id=OTHER, holder_task_id=OTHER, session_key="k"),
        CreatedTask(run_id=OTHER_RUN, step_key="s", position=1, task_id=OTHER),
        FindingTask(run_id=OTHER_RUN, step_key="s", number=3, task_id=OTHER),
        WorkflowDraft(file_id="other", task_id=OTHER, **draft),
        ProjectDraft(project_id=2, task_id=OTHER, **lists),
        TriggerFiring(task_id=OTHER, detected_at=utcnow(), **firing),
        TriggerNote(task_id=OTHER, **note),
        TaskAlias(project_id=1, number=901, task_id=OTHER),
        StoppingAgent(task_id=OTHER, directory="other", **stopping),
    ]
    with Session(engine, expire_on_commit=False) as db:
        db.add_all(projects)
        db.add_all(gone + changed + untouched)
        db.commit()
    return untouched


@pytest.fixture
def engine() -> Engine:
    engine = make_engine("sqlite://")
    fill_migrated(engine)
    return engine


def _delete(db: Session) -> None:
    task = db.get(Task, DELETED)
    assert task is not None
    tasks.delete_without_dismissing(db, task)


def _values(engine: Engine, rows: list[SQLModel]) -> list[dict[str, Any] | None]:
    """What the database holds now for each of the rows, or None for one that is gone."""
    with Session(engine) as db:
        found = [db.get(type(row), inspect(row).identity) for row in rows]
        return [row.model_dump() if row is not None else None for row in found]


def _everything(engine: Engine) -> dict[str, list[tuple]]:
    with engine.connect() as connection:
        return {
            table.name: sorted(map(tuple, connection.execute(select(table))), key=repr)
            for table in SQLModel.metadata.sorted_tables
        }


def test_deleting_a_task_leaves_nothing_of_it_but_what_is_kept(
    engine: Engine, tmp_path: Path
) -> None:
    untouched = _seed(engine, tmp_path)
    before = _values(engine, untouched)
    assert None not in before
    metadata = SQLModel.metadata
    assert _problems(metadata, engine, CLEANED | KEPT.keys(), NOT_A_TASK_OR_RUN_ID) == []

    with Session(engine) as db:
        _delete(db)
        db.commit()

    with engine.connect() as connection:
        left = [
            f"{column.table.name}.{column.name}"
            for column in _id_columns(metadata)
            if f"{column.table.name}.{column.name}" in CLEANED
            and GONE & set(connection.execute(select(column)).scalars())
        ]
    assert left == []
    assert _values(engine, untouched) == before
    with Session(engine) as db:
        child = db.get(Task, CHILD)
        assert child is not None and child.parent_id is None
        kept = db.get(Run, OTHER_RUN)
        assert kept is not None
        assert kept.parent_run_id is None
        assert (kept.dropped_blocker_id, kept.blocked_by_run_id) == (DELETED, RUN)
        alias = db.get(TaskAlias, (1, 900))
        assert alias is not None and alias.task_id is None
        stopping = {a.directory: a.task_id for a in db.scalars(select(StoppingAgent))}
        assert stopping == {"gone": None, "other": OTHER}


def test_a_rolled_back_deletion_restores_everything(engine: Engine, tmp_path: Path) -> None:
    _seed(engine, tmp_path)
    before = _everything(engine)

    with Session(engine) as db:
        _delete(db)
        db.flush()
        db.rollback()

    assert _everything(engine) == before


@pytest.mark.parametrize(
    ("classed", "complaint"),
    [
        (set(), "new.task_id is not classed"),
        ({"new.task_id"}, "new.task_id has no row with the deleted Task's ids"),
    ],
)
def test_the_deletion_test_fails_for_a_new_table(
    engine: Engine, classed: set[str], complaint: str
) -> None:
    metadata = MetaData()
    Table("task", metadata, Column("id", Integer, primary_key=True))
    new = Table("new", metadata, Column("task_id", Integer))
    new.create(engine)

    assert _problems(metadata, engine, classed, set()) == [complaint]


def test_the_deletion_test_finds_a_foreign_key_of_any_name() -> None:
    metadata = MetaData()
    Table("task", metadata, Column("id", Integer, primary_key=True))
    Table("new", metadata, Column("owner", Integer, ForeignKey("task.id")))

    assert [column.name for column in _id_columns(metadata)] == ["owner"]
