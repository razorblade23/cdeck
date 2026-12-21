from collections.abc import Sequence
from typing import Any

from sqlmodel import Session, col, func, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Idea, Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.tasks import add_task
from cdeck.db import lock_out_other_changes


def _clean_text(text: str) -> str:
    if not text.strip():
        raise InvalidInput("text_empty", "An Idea needs some text.")
    return text


def _ensure_open(idea: Idea) -> None:
    if idea.state != "open":
        raise RuleViolation("idea_not_open", f"Idea {idea.id} is already {idea.state}.")


def get_idea_project(session: Session, idea: Idea) -> Project | None:
    """The Idea's Project (archived or not), or None when it has none."""
    return session.get(Project, idea.project_id) if idea.project_id is not None else None


def get_idea(session: Session, idea_id: int) -> Idea:
    idea = session.get(Idea, idea_id)
    if idea is None:
        raise NotFound("idea_not_found", f"Idea {idea_id} does not exist.")
    return idea


def capture_idea(session: Session, text: str, project_id: int | None = None) -> Idea:
    text = _clean_text(text)
    if project_id is not None:
        get_project(session, project_id)
    idea = Idea(text=text, project_id=project_id)
    session.add(idea)
    session.commit()
    session.refresh(idea)
    return idea


def update_idea(session: Session, idea_id: int, changes: dict[str, Any]) -> Idea:
    """Apply only the fields present in `changes` (text, project_id; null clears the Project)."""
    lock_out_other_changes(session)  # the Idea must not be promoted before the change is saved
    idea = get_idea(session, idea_id)
    if "text" in changes:
        idea.text = _clean_text(changes["text"])
    if "project_id" in changes:
        if changes["project_id"] is not None:
            get_project(session, changes["project_id"])
        idea.project_id = changes["project_id"]
    idea.updated_at = utcnow()
    session.add(idea)
    session.commit()
    session.refresh(idea)
    return idea


def drop_idea(session: Session, idea_id: int) -> Idea:
    lock_out_other_changes(session)  # the Idea must not be promoted before it is dropped
    idea = get_idea(session, idea_id)
    _ensure_open(idea)
    idea.state = "dropped"
    idea.updated_at = utcnow()
    session.add(idea)
    session.commit()
    session.refresh(idea)
    return idea


def promote_idea(
    session: Session,
    idea_id: int,
    project_id: int | None,
    new_tasks: Sequence[dict[str, Any]],
    *,
    agent_name: str,
    wip_limit: int,
) -> tuple[Idea, list[Task]]:
    """Turn an open Idea into Tasks, all or none, in one transaction.

    The target Project defaults to the Idea's own and is required if it has none. Each new Task
    has a `title` and optionally `body`, `column` (Later by default) and `position` (bottom by
    default). Any refusal (WIP limit, archived Project, ...) rolls everything back.
    """
    # Neither the Idea nor the Columns may change before the Tasks are saved.
    lock_out_other_changes(session)
    idea = get_idea(session, idea_id)
    _ensure_open(idea)
    target = project_id if project_id is not None else idea.project_id
    if target is None:
        raise InvalidInput("project_required", "Pick a Project to promote this Idea into.")
    if not new_tasks:
        raise InvalidInput("tasks_empty", "Promoting needs at least one Task.")
    try:
        created = [
            add_task(
                session,
                target,
                spec["title"],
                spec.get("body"),
                spec.get("column", "later"),
                position=spec.get("position"),
                source_idea_id=idea.id,
                agent_name=agent_name,
                wip_limit=wip_limit,
            )
            for spec in new_tasks
        ]
        idea.state = "promoted"
        idea.updated_at = utcnow()
        session.add(idea)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(idea)
    for task in created:
        session.refresh(task)
    return idea, created


def list_inbox(
    session: Session, project_id: int | None = None, no_project: bool = False
) -> list[tuple[Idea, Project | None]]:
    """Open Ideas, newest first, each with its Project (archived or not)."""
    query = (
        select(Idea, Project)
        .join(Project, col(Idea.project_id) == col(Project.id), isouter=True)
        .where(Idea.state == "open")
        .order_by(col(Idea.created_at).desc(), col(Idea.id).desc())
    )
    if no_project:
        query = query.where(col(Idea.project_id).is_(None))
    elif project_id is not None:
        query = query.where(Idea.project_id == project_id)
    return [(idea, project) for idea, project in session.exec(query)]


def count_open(session: Session, project_id: int) -> int:
    return session.exec(
        select(func.count())
        .select_from(Idea)
        .where(Idea.project_id == project_id, Idea.state == "open")
    ).one()
