"""The Starting points cdeck ships, which a new Workflow file can begin as a copy of (ADR-0060)."""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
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


@router.get(
    "/{starting_point_id}", response_class=Response, responses={200: {"content": {"text/yaml": {}}}}
)
def read_starting_point(starting_point_id: str):
    """One Starting point's file text, the bytes of the single reference file."""
    if starting_point_id not in starting_points.IDS:
        raise HTTPException(status_code=404, detail="No such Starting point")
    path = starting_points.TEMPLATES / f"{starting_point_id}.yaml"
    return Response(path.read_bytes(), media_type="text/yaml; charset=utf-8")
