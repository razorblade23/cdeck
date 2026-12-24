"""Which Agents an app made by a test has, whatever is installed on the machine it runs on."""

from cdeck.agents.registry import CLAUDE_CODE, CODEX, Agent, claude_code_agent, codex_agent
from cdeck.config import Settings


def installed_agents(settings: Settings) -> dict[str, Agent]:
    """Claude Code installed and Codex not, for `create_app(..., agents=...)`.

    Left out, the app looks for the real `claude`, and a Start is refused where there is none, as
    in CI.
    """
    return {
        CLAUDE_CODE: claude_code_agent(settings, installed=True),
        CODEX: codex_agent(settings, installed=False),
    }
