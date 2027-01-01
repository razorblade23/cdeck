"""What there is to say of Continue fresh (ADR-0072) on a live Session: whether it can be pressed,
how far one has come and why it stopped. What takes it from step to step is in `continue_fresh`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from cdeck.agents.registry import Agent
from cdeck.session_host import LiveSession, Turn

RefusalCode = Literal[
    "agent_unsupported",
    "watch_off",
    "no_key",
    "under_way",
    "needs_input",
    "mid_turn",
    "note_not_sent",
]
# How far one has come, in order: the first four are under way. `done` and `stopped` are how it
# ends before and at its end, and `note_not_sent` how it fails once the conversation is cleared.
ProgressState = Literal[
    "writing_handoff",
    "ending_turn",
    "clearing",
    "sending_note",
    "done",
    "stopped",
    "note_not_sent",
]
CANCELLABLE: tuple[ProgressState, ...] = ("writing_handoff", "ending_turn")
UNDER_WAY: tuple[ProgressState, ...] = (*CANCELLABLE, "clearing", "sending_note")
StopCode = Literal[
    "cancelled",
    "other_prompt",
    "other_conversation",
    "turn_ended",
    "needs_input",
    "not_a_handoff",
    "note_not_saved",
    "mid_turn",
    "clear_not_typed",
    "not_cleared",
    "prompt_not_typed",
    "not_confirmed",
    "cdeck_failed",
]


@dataclass(frozen=True)
class Refusal:
    """Why Continue fresh can't be pressed."""

    code: RefusalCode
    message: str  # plain English, ready to show


@dataclass(frozen=True)
class StopReason:
    """Why one stopped before its end, or did not send its Note."""

    code: StopCode
    message: str  # plain English, ready to show


@dataclass(frozen=True)
class Progress:
    """How far the last Continue fresh pressed on a Session has come."""

    state: ProgressState
    reason: StopReason | None = None  # only if it `stopped` or is `note_not_sent`
    note_id: int | None = None  # of the Continuation Note, once saved
    pressed_at: datetime | None = None  # UTC; set in what is said of it, to tell one from another

    @property
    def can_cancel(self) -> bool:
        return self.state in CANCELLABLE


@dataclass(frozen=True)
class ContinueFresh:
    """What the list of live Sessions says of Continue fresh on one of them."""

    available: bool
    refusal: Refusal | None  # None if it is available
    progress: Progress | None  # None if it has not been pressed on this Session


def refusal(
    agent: Agent, live: LiveSession, watched: bool, state: ProgressState | None
) -> Refusal | None:
    """Why Continue fresh can't be pressed on this live Session of the Agent; None if it can.
    `watched` is whether the Session watch is on, and `state` how far the last one pressed on the
    Session has come. Of several reasons, the first below is given.
    """
    name = agent.display_name
    if agent.continue_fresh is None:
        return Refusal("agent_unsupported", f"Continue fresh doesn't work with {name} yet.")
    if not watched:
        return Refusal("watch_off", "The Session watch is off, so cdeck can't follow this Session.")
    if live.key is None:  # so it saves no exchange either
        return Refusal(
            "no_key",
            "An earlier version of cdeck started this Session, so cdeck can't read its replies. "
            "Stop it, then Resume it.",
        )
    if state == "writing_handoff":
        return Refusal("under_way", f"{name} is writing the handoff already.")
    if state in UNDER_WAY:
        return Refusal("under_way", "cdeck is continuing this Session fresh already.")
    busy = not_ready(agent, live)
    if busy is not None:
        return busy
    if state == "note_not_sent":
        return Refusal(
            "note_not_sent",
            "The conversation is cleared and the Continuation Note is not sent yet. Send it, or "
            "send a prompt of your own.",
        )
    return None


def not_ready(agent: Agent, live: LiveSession) -> Refusal | None:
    """Why nothing may be typed into the Session as it is now; None if it may."""
    name = agent.display_name
    if needs_input(live):
        return Refusal("needs_input", f"{name} needs your input. See to it in the Terminal first.")
    if main_turn_over_since(live) is None:
        return Refusal("mid_turn", f"Wait until {name} has ended its turn.")
    return None


def needs_input(live: LiveSession) -> bool:
    return live.reported is not None and live.reported.state == "needs_input"


def main_turn_over_since(live: LiveSession) -> datetime | None:
    """Since when the main agent's turn is over; None if it is under way, or nothing says."""
    if live.main_turn_over is None:
        # A Session launched by an earlier version of cdeck says only its state.
        reported = live.reported
        return reported.since if reported is not None and reported.state == "ready" else None
    return live.main_turn_since if live.main_turn_over else None


def main_turn_over_for(live: LiveSession, turns: Sequence[Turn]) -> timedelta | None:
    """How long the main agent's turn has been over; None if it is under way, or nothing says.
    `turns` is the log as it was read after the Session.
    """
    since = main_turn_over_since(live)
    # Before the hook reports a prompt it has logged, the turn still reads as over.
    if since is None or (turns and since < turns[-1].sent_at):
        return None
    return datetime.now(UTC) - since
