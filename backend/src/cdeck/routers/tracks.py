from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlmodel import select

from cdeck.board import tracks
from cdeck.board.models import Project
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(prefix="/tracks", tags=["tracks"])


class TrackRead(BaseModel):
    name: str
    description: str  # what it is for, which Triage reads
    built_in: bool  # trivial, small, large or human: only the description can change
    in_order: bool  # in the size order, or apart from it
    # Whether any Project that is not archived has a Workflow picked for it. Always true of a
    # built-in Track, which Triage is offered whatever the picks.
    picked: bool


class TrackPlace(BaseModel):
    in_order: bool = Field(description="In the size order, or apart from it")
    after: str | None = Field(
        default=None,
        description="In the size order: the Track it follows, or null to come first",
    )


class TrackAdd(BaseModel):
    name: str
    description: str
    place: TrackPlace


class TrackEdit(BaseModel):
    description: str
    # An added Track's new place; null, or absent, keeps it. A built-in Track has none.
    place: TrackPlace | None = None


def _picked_names(session: SessionDep) -> set[str]:
    query = select(Project).where(Project.archived == False)  # noqa: E712
    return {name for project in session.exec(query) for name in project.added_track_workflows}


def _read(track: tracks.TrackEntry, picked: set[str]) -> TrackRead:
    return TrackRead(
        name=track.name,
        description=track.description,
        built_in=track.built_in,
        in_order=track.in_order,
        picked=track.built_in or track.name in picked,
    )


@router.get("", response_model=list[TrackRead])
def list_tracks(session: SessionDep) -> list[TrackRead]:
    """Every Track in the order shown: the size order, smallest first, then those apart from it,
    with `human` last.
    """
    picked = _picked_names(session)
    return [_read(track, picked) for track in tracks.list_tracks(session)]


@router.post(
    "", response_model=TrackRead, status_code=201, dependencies=[user_only("change Tracks")]
)
def add_track(body: TrackAdd, session: SessionDep) -> TrackRead:
    entry = tracks.TrackEntry(body.name, body.description, body.place.in_order)
    return _read(tracks.add_track(session, entry, body.place.after), _picked_names(session))


@router.put("/{name}", response_model=TrackRead, dependencies=[user_only("change Tracks")])
def edit_track(name: str, body: TrackEdit, session: SessionDep) -> TrackRead:
    """Change the description, and an added Track's place, which applies to later moves."""
    place = None if body.place is None else (body.place.in_order, body.place.after)
    return _read(tracks.edit_track(session, name, body.description, place), _picked_names(session))


@router.delete("/{name}", status_code=204, dependencies=[user_only("change Tracks")])
def remove_track(name: str, session: SessionDep) -> None:
    """Refused while a Task is on it or an Unfinished Run uses it. Every Project's pick for it
    goes with it.
    """
    tracks.remove_track(session, name)
