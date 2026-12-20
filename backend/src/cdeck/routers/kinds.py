from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import kinds
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(prefix="/kinds", tags=["kinds"])


class KindRead(BaseModel):
    name: str
    description: str  # what it is for, which Triage reads
    built_in: bool  # technical or human: only the description can change


class KindAdd(BaseModel):
    name: str
    description: str


class KindEdit(BaseModel):
    description: str


def _read(kind: kinds.KindEntry) -> KindRead:
    return KindRead(name=kind.name, description=kind.description, built_in=kind.built_in)


@router.get("", response_model=list[KindRead])
def list_kinds(session: SessionDep) -> list[KindRead]:
    """Every Kind: the built-in ones first, then those you added."""
    return [_read(kind) for kind in kinds.list_kinds(session)]


@router.post("", response_model=KindRead, status_code=201, dependencies=[user_only("change Kinds")])
def add_kind(body: KindAdd, session: SessionDep) -> KindRead:
    return _read(kinds.add_kind(session, kinds.KindEntry(body.name, body.description)))


@router.put("/{name}", response_model=KindRead, dependencies=[user_only("change Kinds")])
def edit_kind(name: str, body: KindEdit, session: SessionDep) -> KindRead:
    """Change the description."""
    return _read(kinds.edit_kind(session, name, body.description))


@router.delete("/{name}", status_code=204, dependencies=[user_only("change Kinds")])
def remove_kind(name: str, session: SessionDep) -> None:
    """Refused while anything uses it."""
    kinds.remove_kind(session, name)
