"""What an Agent step may learn of the Project's other Tasks (ADR-0089): `{{ tasks_folder }}`, a
read-only folder with one file for each, and `{{ blocked_by }}`, the Task's open blockers.

cdeck only gathers the text of the files. The supervisor makes the folder, in the Attempt's private
temporary directory, and puts its path where the prompt names it: no database lock is held then, and
the folder goes with the directory.
"""

from collections.abc import MutableMapping
from datetime import timedelta
from typing import Any
from uuid import uuid4

from sqlmodel import Session, col, or_, select

from cdeck.board import blockers, task_numbers, task_source
from cdeck.board.label_table import WONTFIX, TaskLabel
from cdeck.board.models import Note, Task, utcnow
from cdeck.board.task_tree import TaskTree
from cdeck.workflows import rendering
from cdeck.workflows.files import REFERENCE

FOLDER_REFERENCE = "tasks_folder"
FINISHED_WITHIN = timedelta(days=90)
MAX_FILES = 2000


def blocked_by(db: Session, task_id: int) -> str:
    """The Task's open blockers, one `T-<number> <title>` to a line, as they were added."""
    lines = [
        f"{task_numbers.name(b.number)} {_one_line(b.title)}"
        for b in blockers.open_blockers(db, task_id)
    ]
    return "\n".join(lines) or "(no open blockers)"


def folder_request(
    db: Session, task: Task, prompt: str, values: MutableMapping[str, Any]
) -> dict[str, Any]:
    """What an Attempt's request holds for the folder, nothing unless the step's `prompt` names it.
    Its path is not known yet, so `values` is given a stand-in that no Task's text can guess, which
    the supervisor replaces.
    """
    if all(match.group(1).strip() != FOLDER_REFERENCE for match in REFERENCE.finditer(prompt)):
        return {}
    placeholder = f"cdeck-tasks-folder-{uuid4().hex}"
    values[FOLDER_REFERENCE] = placeholder
    return {"other_tasks": {"placeholder": placeholder, "files": folder_files(db, task)}}


def folder_files(db: Session, task: Task) -> dict[str, str]:
    """The folder's files, each name with its text: the Project's other Tasks that are not in Done,
    that have `wontfix`, or that were finished lately; those not in Done first, then the latest
    finished.
    """
    wontfix = select(TaskLabel.task_id).where(col(TaskLabel.key) == WONTFIX)
    query = (
        select(Task)
        .where(
            Task.project_id == task.project_id,
            Task.id != task.id,
            or_(
                Task.column != "done",
                col(Task.finished_at) >= utcnow() - FINISHED_WITHIN,
                col(Task.id).in_(wontfix),
            ),
        )
        .order_by(col(Task.column) == "done", col(Task.finished_at).desc(), col(Task.number).desc())
        .limit(MAX_FILES)
    )
    found = list(db.exec(query))
    tree = TaskTree.load(db, [task.project_id])
    dropped = set(db.exec(wontfix.where(col(TaskLabel.task_id).in_([t.id for t in found]))))
    # A stranger wrote the text of an Issue's Task that was never taken on: only its title goes in.
    # One Unlinked since has no Issue any more, but no Agent or finding it came from either.
    waiting = [t for t in found if t.taken_on_at is None]
    source = task_source.of(db, waiting)
    unread = {t.id for t in waiting if t.issue_number is not None or t.id not in source}
    notes = _current_notes(db, [t.id for t in found if t.id not in unread])
    files = {}
    for other in found:
        assert other.id is not None
        if other.column == "done":
            state = "wontfix" if other.id in dropped else "done"
        else:
            state = "intake" if tree.intake_holder(other.id) is not None else "open"
        name = task_numbers.name(other.number)
        files[f"{name}.md"] = rendering.task_text(
            name,
            _one_line(other.title),
            None if other.id in unread else other.body,
            notes.get(other.id),
            None,
            assessment=f"state: {state}",
        )
    return files


def _current_notes(db: Session, task_ids: list[int | None]) -> dict[int, list[dict[str, Any]]]:
    """The Notes of the Tasks that are not Superseded, oldest first, as `task_text` takes them."""
    query = (
        select(Note)
        .where(
            col(Note.task_id).in_(task_ids),
            col(Note.superseded_by_note_id).is_(None),
            col(Note.superseded_by_task_id).is_(None),
        )
        .order_by(col(Note.created_at), col(Note.id))
    )
    notes: dict[int, list[dict[str, Any]]] = {}
    for note in db.exec(query):
        notes.setdefault(note.task_id, []).append(note.model_dump())
    return notes


def _one_line(title: str) -> str:
    return " ".join(title.split())
