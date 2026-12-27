from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, StrictBool, WithJsonSchema

from cdeck.board import continue_fresh_offer
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(prefix="/continue-fresh-offer", tags=["continue-fresh-offer"])


class ContinueFreshOfferRead(BaseModel):
    shown: bool  # whether a page offers Continue fresh beside the Context figure
    percentage: int  # the Context use it offers it from


class ContinueFreshOfferShownSet(BaseModel):
    shown: StrictBool


class ContinueFreshOfferPercentageSet(BaseModel):
    # Taken as it comes, so that the board refuses all that is no whole number in its own words.
    percentage: Annotated[Any, WithJsonSchema({"type": "integer", "minimum": 1, "maximum": 100})]


_CHANGE = [user_only("change the offer of Continue fresh")]


@router.get("", response_model=ContinueFreshOfferRead)
def get_offer(session: SessionDep) -> ContinueFreshOfferRead:
    return ContinueFreshOfferRead(**vars(continue_fresh_offer.get_offer(session)))


@router.put("/shown", status_code=204, dependencies=_CHANGE)
def set_shown(body: ContinueFreshOfferShownSet, session: SessionDep) -> None:
    continue_fresh_offer.set_shown(session, body.shown)


@router.put("/percentage", status_code=204, dependencies=_CHANGE)
def set_percentage(body: ContinueFreshOfferPercentageSet, session: SessionDep) -> None:
    """Refused with `percentage_invalid` unless it is a whole number from 1 to 100."""
    continue_fresh_offer.set_percentage(session, body.percentage)
