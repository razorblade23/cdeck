from fastapi import APIRouter
from pydantic import BaseModel, Field

from cdeck.board import backends
from cdeck.routers.deps import SessionDep

router = APIRouter(prefix="/backends", tags=["backends"])


class BackendRead(BaseModel):
    name: str
    address: str  # the base URL
    model: str
    context_size: int


class BackendWrite(BaseModel):
    name: str
    address: str
    model: str
    context_size: int = backends.DEFAULT_CONTEXT_SIZE


class BackendsRead(BaseModel):
    backends: list[BackendRead]
    local_cap: int  # how many local Attempts may run at once


class LocalCapSet(BaseModel):
    cap: int = Field(description="1 or more")


def _read(backend: backends.Backend) -> BackendRead:
    return BackendRead(**vars(backend))


@router.get("", response_model=BackendsRead)
def list_backends(session: SessionDep) -> BackendsRead:
    """The Backends set in cdeck's settings, and the cap on local Attempts."""
    return BackendsRead(
        backends=[_read(b) for b in backends.list_backends(session)],
        local_cap=backends.get_local_cap(session),
    )


@router.post("", response_model=BackendRead, status_code=201)
def add_backend(body: BackendWrite, session: SessionDep) -> BackendRead:
    return _read(backends.add_backend(session, backends.Backend(**body.model_dump())))


# Before `/{name}`, which would take `local-cap` for a name.
@router.put("/local-cap", status_code=204)
def set_local_cap(body: LocalCapSet, session: SessionDep) -> None:
    backends.set_local_cap(session, body.cap)


@router.put("/{name}", response_model=BackendRead)
def edit_backend(name: str, body: BackendWrite, session: SessionDep) -> BackendRead:
    """Replace the Backend, which may be renamed: Workflows naming the old name become invalid."""
    return _read(backends.edit_backend(session, name, backends.Backend(**body.model_dump())))


@router.delete("/{name}", status_code=204)
def remove_backend(name: str, session: SessionDep) -> None:
    backends.remove_backend(session, name)
