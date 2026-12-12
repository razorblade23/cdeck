"""The Default model of each Agent: the model a Session or an Agent step of that Agent runs with
when no other was chosen. One Agent's Default model never applies to another (ADR-0033).
"""

from collections.abc import Mapping

from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.agents.registry import CLAUDE_CODE, Agent
from cdeck.board import default_agent
from cdeck.board.errors import InvalidInput
from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes

DEFAULT_MODEL_KEY = "default_model"  # Claude Code's key among the AppSettings, as it always was


def _setting_key(agent: str) -> str:
    """The key among the AppSettings of an Agent's Default model: the old one for Claude Code."""
    return DEFAULT_MODEL_KEY if agent == CLAUDE_CODE else f"{DEFAULT_MODEL_KEY}:{agent}"


def get_default_model(session: Session, agent: str) -> str | None:
    """The Default model of the Agent of this key as stored, or None if it is unset, which leaves
    the model to the Agent. It may be one the Agent no longer offers: see `offered_default`.
    """
    setting = session.get(AppSetting, _setting_key(agent))
    return None if setting is None else setting.value


def offered_default(session: Session, agent: str, launcher: Launcher) -> str | None:
    """The Default model of the Agent, treated as unset (None) if the Agent no longer offers it.
    What is stored stays.
    """
    stored = get_default_model(session, agent)
    if stored is None:
        return None  # nothing to check, so the Agent is not asked for its models
    return stored if stored in {choice.id for choice in launcher.models} else None


def check_model(launcher: Launcher, model: str) -> None:
    """Raise InvalidInput `unknown_model` unless the Agent offers a model of this id."""
    if model not in {choice.id for choice in launcher.models}:
        raise InvalidInput(
            "unknown_model", f"{launcher.display_name} offers no model {model!r}", model=model
        )


def set_default_model(
    session: Session, agents: Mapping[str, Agent], agent: str, model: str | None
) -> None:
    """Make `model` the Default model of the Agent of this key and of no other, or unset it with
    None. An Agent that is not known or not installed is refused (see `default_agent.launchable`),
    and a model the Agent doesn't offer with InvalidInput `unknown_model`; neither changes anything.
    """
    launcher = default_agent.launcher_of(agents, agent)
    if model is not None:
        check_model(launcher, model)
    lock_out_other_changes(session)  # two first settings must not both insert the row
    key = _setting_key(agent)
    setting = session.get(AppSetting, key)
    if setting is None:
        session.add(AppSetting(key=key, value=model))
    else:
        setting.value = model
        session.add(setting)
    session.commit()


def resolve(
    session: Session, agent: str, launcher: Launcher | None, chosen: str | None
) -> str | None:
    """The model the Agent runs with: the one `chosen`, or with none the Agent's own Default model
    if it still offers it, or with neither None, which leaves it to the Agent. Without a
    `launcher` to ask, the Default model is taken as stored.
    """
    if chosen is not None:
        return chosen
    if launcher is None:
        return get_default_model(session, agent)
    return offered_default(session, agent, launcher)
