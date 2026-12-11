from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import default_model
from cdeck.routers.deps import LauncherDep, SessionDep

router = APIRouter(tags=["models"])


class ModelRead(BaseModel):
    id: str
    label: str


class AgentModelsRead(BaseModel):
    agent: str  # the Agent's display name
    models: list[ModelRead]


class ModelsRead(BaseModel):
    default_model: str | None  # None while unset
    agents: list[AgentModelsRead]


class DefaultModelSet(BaseModel):
    model: str | None  # None to unset it


@router.get("/models", response_model=ModelsRead)
def list_models(session: SessionDep, launcher: LauncherDep) -> ModelsRead:
    """The models each Agent offers, and the Default model."""
    models = [ModelRead(id=choice.id, label=choice.label) for choice in launcher.models]
    return ModelsRead(
        default_model=default_model.get_default_model(session),
        agents=[AgentModelsRead(agent=launcher.display_name, models=models)],
    )


@router.put("/default-model", status_code=204)
def set_default_model(body: DefaultModelSet, session: SessionDep, launcher: LauncherDep) -> None:
    default_model.set_default_model(session, launcher, body.model)
