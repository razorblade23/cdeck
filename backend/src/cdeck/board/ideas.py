from typing import Any

from sqlmodel import Session, col, func, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Idea, Project, utcnow
from cdeck.board.projects import get_project


def _clean_text(text: str) -> str:
    if not text.strip():
        raise InvalidInput("text_empty", "An Idea needs some text.")
    return text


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
    idea = get_idea(session, idea_id)
    if idea.state != "open":
        raise RuleViolation("idea_not_open", f"Idea {idea_id} is already {idea.state}.")
    idea.state = "dropped"
    idea.updated_at = utcnow()
    session.add(idea)
    session.commit()
    session.refresh(idea)
    return idea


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
