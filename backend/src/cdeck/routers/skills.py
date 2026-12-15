from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from cdeck.agents.registry import CLAUDE_CODE
from cdeck.agents.skill_lister import SkillLister
from cdeck.board import starter_skills
from cdeck.board.errors import InvalidInput
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import agent_may, user_only
from cdeck.routers.deps import AgentsDep, SessionDep

router = APIRouter(tags=["skills"])


class SkillRead(BaseModel):
    name: str
    description: str


class StarterSkillRead(BaseModel):
    project_id: int | None  # None for a global one
    agent: str  # the key of the Agent whose skill it is
    name: str


class StarterSkillSet(BaseModel):
    project_id: int | None  # None to switch it globally
    name: str = Field(min_length=1)
    on: bool
    agent: str = CLAUDE_CODE  # the key of the Agent whose skill it is


def _lister(agents: AgentsDep, key: str) -> SkillLister:
    """The skill lister of the Agent of this key: InvalidInput `unknown_agent` if there is none
    such, and AgentLacks if it has no lister.
    """
    agent = agents.get(key)
    if agent is None:
        raise InvalidInput("unknown_agent", f"There is no Agent {key!r}.", agent=key)
    return agent.require_skill_lister()


# The listings are POSTs: they run the Agent and can remove Starter skills, so no other website
# may ask for one. Most remove nothing, so they publish a change only when they do.
@router.post(
    "/skills",
    response_model=list[SkillRead],
    dependencies=[Depends(publishes_itself), agent_may("it only reads")],
)
def list_global_skills(
    request: Request, session: SessionDep, agents: AgentsDep, agent: str = CLAUDE_CODE
):
    """The skills the Agent (Claude Code unless `agent` says another) lists regardless of
    Project, asked of it now.
    """
    state = request.app.state
    lister = _lister(agents, agent)
    return starter_skills.list_global_skills(
        session, lister, state.changes.publish, state.stopping, agent
    )


@router.post(
    "/projects/{project_id}/skills",
    response_model=list[SkillRead],
    dependencies=[Depends(publishes_itself), agent_may("it only reads")],
)
def list_project_skills(
    project_id: int,
    request: Request,
    session: SessionDep,
    agents: AgentsDep,
    agent: str = CLAUDE_CODE,
):
    """The skills the Agent lists only in the Project's directory, asked of it now."""
    state = request.app.state
    lister = _lister(agents, agent)
    return starter_skills.list_project_skills(
        session, lister, project_id, state.changes.publish, state.stopping, agent
    )


@router.get("/starter-skills", response_model=list[StarterSkillRead])
def list_starter_skills(session: SessionDep):
    """The Starter skills of every Agent as saved; no Agent is asked."""
    return starter_skills.list_starter_skills(session)


@router.put("/starter-skills", status_code=204, dependencies=[user_only("choose a starter skill")])
def set_starter_skill(body: StarterSkillSet, session: SessionDep) -> None:
    starter_skills.set_starter_skill(session, body.project_id, body.name, body.on, body.agent)
