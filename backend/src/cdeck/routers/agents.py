from fastapi import APIRouter, Request
from pydantic import BaseModel

from cdeck.board import default_agent
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(tags=["agents"])


class AgentRead(BaseModel):
    key: str
    display_name: str  # what messages call it
    newline_keys: list[str]  # the tmux keys that type a newline into its prompt
    skill_prefix: str  # what a skill's name follows when invoked
    installed: bool  # whether it can be launched now


class AgentsRead(BaseModel):
    default: str  # the key of the default Agent
    agents: list[AgentRead]


class DefaultAgentSet(BaseModel):
    agent: str  # the key of an installed Agent


@router.get("/agents", response_model=AgentsRead)
def list_agents(request: Request, session: SessionDep) -> AgentsRead:
    """The Agents cdeck knows, and which one is the default."""
    return AgentsRead(
        default=default_agent.get_default_agent(session, request.app.state.agents),
        agents=[
            AgentRead(
                key=agent.key,
                display_name=agent.display_name,
                newline_keys=list(agent.newline_keys),
                skill_prefix=agent.skill_prefix,
                installed=agent.is_installed(),
            )
            for agent in request.app.state.agents.values()
        ],
    )


@router.put("/default-agent", status_code=204, dependencies=[user_only("choose the default Agent")])
def set_default_agent(body: DefaultAgentSet, request: Request, session: SessionDep) -> None:
    default_agent.set_default_agent(session, request.app.state.agents, body.agent)
