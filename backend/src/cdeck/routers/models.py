from fastapi import APIRouter, Request
from pydantic import BaseModel

from cdeck.board import default_model
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep

router = APIRouter(tags=["models"])


class ModelRead(BaseModel):
    id: str
    label: str


class AgentModelsRead(BaseModel):
    key: str  # the Agent's key, such as `claude-code`
    agent: str  # the Agent's display name
    models: list[ModelRead]
    # Its Default model as stored, None while unset. It may be one the Agent no longer lists.
    default_model: str | None


class ModelsRead(BaseModel):
    agents: list[AgentModelsRead]  # every installed Agent that can be launched


class DefaultModelSet(BaseModel):
    agent: str  # the key of an installed Agent
    model: str | None  # None to unset it


@router.get("/models", response_model=ModelsRead)
def list_models(request: Request, session: SessionDep) -> ModelsRead:
    """The models each installed Agent offers, and each Agent's Default model."""
    return ModelsRead(
        agents=[
            AgentModelsRead(
                key=agent.key,
                agent=agent.display_name,
                models=[
                    ModelRead(id=choice.id, label=choice.label) for choice in agent.launcher.models
                ],
                default_model=default_model.get_default_model(session, agent.key),
            )
            for agent in request.app.state.agents.values()
            if agent.launcher is not None and agent.is_installed()
        ]
    )


@router.put("/default-model", status_code=204, dependencies=[user_only("choose the default model")])
def set_default_model(body: DefaultModelSet, request: Request, session: SessionDep) -> None:
    """Set the Default model of one Agent, or with null unset it. A model the Agent doesn't offer
    is refused with `unknown_model`.
    """
    default_model.set_default_model(session, request.app.state.agents, body.agent, body.model)
