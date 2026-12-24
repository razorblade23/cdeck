"""The notes a dropped label gain leaves on a Task's Card, until they are dismissed (ADR-0018)."""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlmodel import col, select

from cdeck.board import task_lookup
from cdeck.board.errors import NotFound
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_numbers import numbers_of
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import ChangedDep, SessionDep
from cdeck.workflows.models import TriggerNote

router = APIRouter(tags=["trigger notes"])


class TriggerNoteRead(BaseModel):
    id: int
    task_id: int
    task_number: int
    workflow_name: str
    label: str
    reason: str  # a code
    message: str
    created_at: datetime


def _read(db: SessionDep, found: list[TriggerNote]) -> list[TriggerNoteRead]:
    numbers = numbers_of(db, [note.task_id for note in found])
    return [
        TriggerNoteRead(**note.model_dump(), task_number=numbers[note.task_id]) for note in found
    ]


@router.get("/tasks/{task_id}/trigger-notes", response_model=list[TriggerNoteRead])
def list_trigger_notes(task_id: int, session: SessionDep):
    task_lookup.get_task(session, task_id)
    query = select(TriggerNote).where(TriggerNote.task_id == task_id).order_by(col(TriggerNote.id))
    return _read(session, list(session.exec(query)))


@router.get("/projects/{project_id}/trigger-notes", response_model=list[TriggerNoteRead])
def list_project_trigger_notes(project_id: int, session: SessionDep):
    """The notes on every Task of the Project, so the Board reads them at once."""
    get_project(session, project_id)
    query = (
        select(TriggerNote)
        .join(Task, col(Task.id) == col(TriggerNote.task_id))
        .where(Task.project_id == project_id)
        .order_by(col(TriggerNote.id))
    )
    return _read(session, list(session.exec(query)))


@router.delete(
    "/trigger-notes/{note_id}", status_code=204, dependencies=[user_only("Dismiss a note")]
)
def dismiss_trigger_note(note_id: int, session: SessionDep, changed: ChangedDep):
    note = session.get(TriggerNote, note_id)
    if note is None:
        raise NotFound("trigger_note_not_found", f"Trigger note {note_id} does not exist.")
    session.delete(note)
    session.commit()
    changed()
