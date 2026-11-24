from typing import Any

from sqlmodel import Session, col, func, select

from cdeck.board.errors import InvalidInput, NotFound
from cdeck.board.models import Task, utcnow
from cdeck.board.projects import ensure_not_archived, get_project

COLUMNS = ("now", "next", "later", "done")


def _clean_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise InvalidInput("title_empty", "A Task needs a title.")
    return title


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFound("task_not_found", f"Task {task_id} does not exist.")
    return task


def read_board(session: Session, project_id: int) -> dict[str, list[Task]]:
    """The Project's Tasks grouped by Column, each in position order."""
    get_project(session, project_id)
    query = (
        select(Task).where(Task.project_id == project_id).order_by(col(Task.position), col(Task.id))
    )
    board: dict[str, list[Task]] = {column: [] for column in COLUMNS}
    for task in session.exec(query):
        board[task.column].append(task)
    return board


def create_task(
    session: Session, project_id: int, title: str, body: str | None, column: str
) -> Task:
    """Create a Task at the bottom of its Column."""
    ensure_not_archived(get_project(session, project_id))
    title = _clean_title(title)
    top = session.exec(
        select(func.max(Task.position)).where(Task.project_id == project_id, Task.column == column)
    ).one()
    task = Task(
        project_id=project_id,
        title=title,
        body=body,
        column=column,
        position=0 if top is None else top + 1,
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def update_task(session: Session, task_id: int, changes: dict[str, Any]) -> Task:
    """Apply only the fields present in `changes` (title, body). The Project never changes."""
    task = get_task(session, task_id)
    if "title" in changes:
        task.title = _clean_title(changes["title"])
    if "body" in changes:
        task.body = changes["body"]
    task.updated_at = utcnow()
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def delete_task(session: Session, task_id: int) -> None:
    session.delete(get_task(session, task_id))
    session.commit()


def _column_tasks(session: Session, project_id: int, column: str) -> list[Task]:
    """A Column's Tasks in position order; Now spans all Projects, the others are per Project."""
    query = select(Task).where(Task.column == column)
    if column != "now":
        query = query.where(Task.project_id == project_id)
    return list(session.exec(query.order_by(col(Task.position), col(Task.id))))


def _renumber(session: Session, tasks: list[Task]) -> None:
    for index, task in enumerate(tasks):
        if task.position != index:
            task.position = index
            session.add(task)


def move_task(session: Session, task_id: int, column: str, position: int) -> Task:
    """Move a Task to `column` at `position` (past the end means the bottom).

    The source and target Columns are renumbered in the same transaction.
    """
    task = get_task(session, task_id)
    if column not in COLUMNS:
        raise InvalidInput("column_unknown", f"Unknown Column {column!r}.")
    if position < 0:
        raise InvalidInput("position_negative", "Position cannot be negative.")
    source = task.column
    if source != column:
        _renumber(
            session, [t for t in _column_tasks(session, task.project_id, source) if t.id != task.id]
        )
    target = [t for t in _column_tasks(session, task.project_id, column) if t.id != task.id]
    target.insert(min(position, len(target)), task)
    task.column = column
    task.updated_at = utcnow()
    session.add(task)
    _renumber(session, target)
    session.commit()
    session.refresh(task)
    return task
