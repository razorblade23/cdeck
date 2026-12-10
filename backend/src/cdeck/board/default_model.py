"""The Default model: the model a Session or an Agent step runs with when no other was chosen."""

from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.board.errors import InvalidInput
from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes

DEFAULT_MODEL_KEY = "default_model"  # its key among the AppSettings


def get_default_model(session: Session) -> str | None:
    """The Default model, or None if it is unset, which leaves the model to the Agent."""
    setting = session.get(AppSetting, DEFAULT_MODEL_KEY)
    return None if setting is None else setting.value


def check_model(launcher: Launcher, model: str) -> None:
    """Raise InvalidInput `unknown_model` unless the Agent offers a model of this id."""
    if model not in {choice.id for choice in launcher.models}:
        raise InvalidInput(
            "unknown_model", f"{launcher.display_name} offers no model {model!r}", model=model
        )


def set_default_model(session: Session, launcher: Launcher, model: str | None) -> None:
    """Make `model` the Default model, or unset it with None. A model the Agent doesn't offer is
    refused with InvalidInput `unknown_model`, and changes nothing.
    """
    if model is not None:
        check_model(launcher, model)
    lock_out_other_changes(session)  # two first settings must not both insert the row
    setting = session.get(AppSetting, DEFAULT_MODEL_KEY)
    if setting is None:
        session.add(AppSetting(key=DEFAULT_MODEL_KEY, value=model))
    else:
        setting.value = model
        session.add(setting)
    session.commit()


def resolve(session: Session, chosen: str | None) -> str | None:
    """The model to run with: the one `chosen`, or with none the Default model, or with neither
    None, which leaves it to the Agent.
    """
    return chosen if chosen is not None else get_default_model(session)
