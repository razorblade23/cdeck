"""Whether Continue fresh can be pressed on a live Session, and if not, why (ADR-0072)."""

from dataclasses import dataclass
from typing import Literal

from cdeck.agents.registry import Agent
from cdeck.session_host import LiveSession

RefusalCode = Literal["agent_unsupported", "watch_off", "needs_input", "mid_turn"]


@dataclass(frozen=True)
class Refusal:
    """Why Continue fresh can't be pressed."""

    code: RefusalCode
    message: str  # plain English, ready to show


@dataclass(frozen=True)
class ContinueFresh:
    """What the list of live Sessions says of Continue fresh on one of them."""

    available: bool
    refusal: Refusal | None  # None if it is available


def refusal(agent: Agent, live: LiveSession, watched: bool) -> Refusal | None:
    """Why Continue fresh can't be pressed on this live Session of the Agent; None if it can.
    `watched` is whether the Session watch is on. Of several reasons, the first below is given.
    """
    name = agent.display_name
    if agent.continue_fresh is None:
        return Refusal("agent_unsupported", f"Continue fresh doesn't work with {name} yet.")
    if not watched:
        return Refusal("watch_off", "The Session watch is off, so cdeck can't follow this Session.")
    state = None if live.reported is None else live.reported.state
    if state == "needs_input":
        return Refusal("needs_input", f"{name} needs your input. See to it in the Terminal first.")
    # A Session launched by an earlier version of cdeck says only its state.
    over = state == "ready" if live.main_turn_over is None else live.main_turn_over
    if not over:
        return Refusal("mid_turn", f"Wait until {name} has ended its turn.")
    return None


def of_session(agent: Agent, live: LiveSession, watched: bool) -> ContinueFresh:
    found = refusal(agent, live, watched)
    return ContinueFresh(found is None, found)
