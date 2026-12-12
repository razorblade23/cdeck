"""The Default Agent: the Agent a Start opens its Session with when none was chosen."""

from collections.abc import Mapping

from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.agents.registry import CLAUDE_CODE, Agent
from cdeck.board.errors import InvalidInput, RuleViolation
from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes

DEFAULT_AGENT_KEY = "default_agent"  # its key among the AppSettings


def get_default_agent(session: Session, agents: Mapping[str, Agent]) -> str:
    """The key of the Default Agent: the one set, or Claude Code while none is set, or the one set
    is no longer known or no longer installed (or logged in), so that it never blocks a Start.
    The one set stays stored, and is the Default Agent again once it can be launched.
    """
    setting = session.get(AppSetting, DEFAULT_AGENT_KEY)
    if setting is not None and (agent := agents.get(setting.value)) and agent.is_installed():
        return setting.value
    return CLAUDE_CODE


def set_default_agent(session: Session, agents: Mapping[str, Agent], key: str) -> None:
    """Make the Agent of this key the Default Agent. One cdeck doesn't know is refused with
    InvalidInput `unknown_agent`, and one that is not installed with RuleViolation
    `agent_not_installed`; neither changes anything.
    """
    launchable(agents, key)
    lock_out_other_changes(session)  # two first settings must not both insert the row
    setting = session.get(AppSetting, DEFAULT_AGENT_KEY)
    if setting is None:
        session.add(AppSetting(key=DEFAULT_AGENT_KEY, value=key))
    else:
        setting.value = key
        session.add(setting)
    session.commit()


def launchable(agents: Mapping[str, Agent], key: str) -> Agent:
    """The Agent of this key, refusing one cdeck doesn't know (InvalidInput `unknown_agent`) and
    one that is not installed (RuleViolation `agent_not_installed`). One with no launcher raises
    AgentLacks.
    """
    agent = agents.get(key)
    if agent is None:
        raise InvalidInput("unknown_agent", f"There is no Agent {key!r}.", agent=key)
    if not agent.is_installed():
        raise RuleViolation(
            "agent_not_installed",
            f"{agent.display_name} is not installed, or is not logged in.",
            agent=key,
        )
    agent.require_launcher()
    return agent


def launcher_of(agents: Mapping[str, Agent], key: str) -> Launcher:
    """The launcher of the launchable Agent of this key."""
    return launchable(agents, key).require_launcher()
