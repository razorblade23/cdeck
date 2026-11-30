from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from cdeck.board import starter_skills
from cdeck.changes import publishes_itself
from cdeck.routers.deps import SessionDep, SkillListerDep

router = APIRouter(tags=["skills"])


class SkillRead(BaseModel):
    name: str
    description: str


class StarterSkillRead(BaseModel):
    project_id: int | None  # None for a global one
    name: str


class StarterSkillSet(BaseModel):
    project_id: int | None  # None to switch it globally
    name: str = Field(min_length=1)
    on: bool


# The listings are POSTs: they run Claude Code and can remove Starter skills, so no other website
# may ask for one. Most remove nothing, so they publish a change only when they do.
@router.post("/skills", response_model=list[SkillRead], dependencies=[Depends(publishes_itself)])
def list_global_skills(request: Request, session: SessionDep, lister: SkillListerDep):
    """The skills Claude Code lists regardless of Project, asked of it now."""
    state = request.app.state
    return starter_skills.list_global_skills(session, lister, state.changes.publish, state.stopping)


@router.post(
    "/projects/{project_id}/skills",
    response_model=list[SkillRead],
    dependencies=[Depends(publishes_itself)],
)
def list_project_skills(
    project_id: int, request: Request, session: SessionDep, lister: SkillListerDep
):
    """The skills Claude Code lists only in the Project's directory, asked of it now."""
    state = request.app.state
    return starter_skills.list_project_skills(
        session, lister, project_id, state.changes.publish, state.stopping
    )


@router.get("/starter-skills", response_model=list[StarterSkillRead])
def list_starter_skills(session: SessionDep):
    """The Starter skills as saved; Claude Code is not asked."""
    return starter_skills.list_starter_skills(session)


@router.put("/starter-skills", status_code=204)
def set_starter_skill(body: StarterSkillSet, session: SessionDep) -> None:
    starter_skills.set_starter_skill(session, body.project_id, body.name, body.on)
