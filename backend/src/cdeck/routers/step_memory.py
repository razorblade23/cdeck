from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, StrictBool, WithJsonSchema

from cdeck.agents import step_scope
from cdeck.board import step_memory
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(prefix="/step-memory", tags=["step-memory"])


class StepMemoryRead(BaseModel):
    limited: bool  # whether each step of a Run gets a memory limit
    gigabytes: int  # the limit, kept while it is off
    problem: str | None  # why no limit can be put on steps on this machine, None if one can


class StepMemoryLimitedSet(BaseModel):
    limited: StrictBool


class StepMemoryGigabytesSet(BaseModel):
    # Taken as it comes, so that the board refuses all that is no whole number in its own words.
    gigabytes: Annotated[Any, WithJsonSchema({"type": "integer", "minimum": 1, "maximum": 1024})]


_CHANGE = [user_only("change the memory limit of steps")]


@router.get("", response_model=StepMemoryRead)
def get_setting(session: SessionDep) -> StepMemoryRead:
    return StepMemoryRead(**vars(step_memory.get_setting(session)), problem=step_scope.problem())


@router.put("/limited", status_code=204, dependencies=_CHANGE)
def set_limited(body: StepMemoryLimitedSet, session: SessionDep) -> None:
    step_memory.set_limited(session, body.limited)


@router.put("/gigabytes", status_code=204, dependencies=_CHANGE)
def set_gigabytes(body: StepMemoryGigabytesSet, session: SessionDep) -> None:
    """Refused with `gigabytes_invalid` unless it is a whole number from 1 to 1024."""
    step_memory.set_gigabytes(session, body.gigabytes)
