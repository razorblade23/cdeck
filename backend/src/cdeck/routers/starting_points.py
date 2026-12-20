"""The Starting points cdeck ships, which a new Workflow file can begin as a copy of (ADR-0060)."""

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.workflows import starting_points

router = APIRouter(prefix="/starting-points", tags=["starting points"])


class StartingPointNeedsRead(BaseModel):
    skills: list[str]  # the skills its Steps name
    grants: list[str]  # the Grants the file defines
    parallel_sessions: bool  # a Step changes files or delegates


class StartingPointRead(BaseModel):
    id: str  # the name of the reference file, without `.yaml`
    description: str  # the file's own `description:`
    needs: StartingPointNeedsRead


@router.get("", response_model=list[StartingPointRead])
def list_starting_points():
    """Every Starting point cdeck ships, with its description and what it needs."""
    return [asdict(point) for point in starting_points.listed()]
