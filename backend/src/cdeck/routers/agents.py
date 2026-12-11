from fastapi import APIRouter, Request
from pydantic import BaseModel

from cdeck.agents.registry import CLAUDE_CODE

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


@router.get("/agents", response_model=AgentsRead)
def list_agents(request: Request) -> AgentsRead:
    """The Agents cdeck knows, and which one is the default."""
    return AgentsRead(
        default=CLAUDE_CODE,
        agents=[
            AgentRead(
                key=agent.key,
                display_name=agent.display_name,
                newline_keys=list(agent.newline_keys),
                skill_prefix=agent.skill_prefix,
                installed=agent.installed,
            )
            for agent in request.app.state.agents.values()
        ],
    )
