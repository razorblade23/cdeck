"""Continue fresh (ADR-0072), from the press on: whether it can be pressed on a live Session, and
how far one under way has come.

So far it ends once the handoff is saved on the Task as a Continuation Note: nothing is cleared.

What it is told of a Session is what the Session's hooks save: the prompt sent last, the last
exchange, and since when the main turn is over. The Session watch looks at those again and again,
so more than one thing can have happened between two looks, and a decision goes by the times in
them, never by what an earlier look saw. How far each has come is kept in memory only, so that
after a restart nothing goes on by itself.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from typing import Literal

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.agents.registry import Agent, ContinueFreshKeys
from cdeck.board import notes, task_numbers
from cdeck.board.authors import Author
from cdeck.board.continuation_note import HANDOFF_PROMPT, is_continuation_note
from cdeck.board.errors import DomainError, RuleViolation, UpstreamFailure
from cdeck.board.task_lookup import get_task
from cdeck.session_host import LastTurn, LiveSession, SessionHost, SessionHostError

logger = logging.getLogger(__name__)

RefusalCode = Literal[
    "agent_unsupported", "watch_off", "no_key", "under_way", "needs_input", "mid_turn"
]
# How far one has come: `writing_handoff` is under way, and the others are how it ended.
ProgressState = Literal["writing_handoff", "note_saved", "stopped"]
UNDER_WAY: tuple[ProgressState, ...] = ("writing_handoff",)
StopCode = Literal[
    "cancelled",
    "other_prompt",
    "out_of_date",
    "turn_ended",
    "needs_input",
    "not_a_handoff",
    "note_not_saved",
    "cdeck_failed",
]


@dataclass(frozen=True)
class Refusal:
    """Why Continue fresh can't be pressed."""

    code: RefusalCode
    message: str  # plain English, ready to show


@dataclass(frozen=True)
class StopReason:
    """Why one stopped before its end."""

    code: StopCode
    message: str  # plain English, ready to show


@dataclass(frozen=True)
class Progress:
    """How far the last Continue fresh pressed on a Session has come."""

    state: ProgressState
    reason: StopReason | None = None  # only if it `stopped`
    note_id: int | None = None  # of the Continuation Note, once saved


@dataclass(frozen=True)
class ContinueFresh:
    """What the list of live Sessions says of Continue fresh on one of them."""

    available: bool
    refusal: Refusal | None  # None if it is available
    progress: Progress | None  # None if it has not been pressed on this Session


@dataclass
class _Pressed:
    """One Continue fresh, from its press on."""

    task_id: int
    agent: str  # what messages call the Agent
    keys: ContinueFreshKeys
    progress: Progress
    typed: bool = False  # whether the handoff prompt has been typed into the Session
    before: LastTurn = LastTurn()  # what the Session had saved just before that
    # Whether the Session has reported the handoff prompt as sent.
    asked: bool = False
    # When the report of background work was sent whose turn an earlier look found over.
    report_over: datetime | None = None


def refusal(agent: Agent, live: LiveSession, watched: bool, under_way: bool) -> Refusal | None:
    """Why Continue fresh can't be pressed on this live Session of the Agent; None if it can.
    `watched` is whether the Session watch is on, and `under_way` whether one is under way on the
    Session already. Of several reasons, the first below is given.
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
    if under_way:
        return Refusal("under_way", f"{name} is writing the handoff already.")
    if live.reported is not None and live.reported.state == "needs_input":
        return Refusal("needs_input", f"{name} needs your input. See to it in the Terminal first.")
    if _main_turn_over_since(live) is None:
        return Refusal("mid_turn", f"Wait until {name} has ended its turn.")
    return None


def _main_turn_over_since(live: LiveSession) -> datetime | None:
    """Since when the main agent's turn is over; None if it is under way, or nothing says."""
    if live.main_turn_over is None:
        # A Session launched by an earlier version of cdeck says only its state.
        reported = live.reported
        return reported.since if reported is not None and reported.state == "ready" else None
    return live.main_turn_since if live.main_turn_over else None


class ContinueFreshes:
    """Every Continue fresh of one run of the app, by the key of its Session, so that a later
    Session on the same Task knows nothing of it.

    `changed` is called after each step one takes, from any thread. `watched` is whether something
    calls `follow` again and again: without that, none can be pressed.
    """

    def __init__(
        self,
        engine: Engine,
        host: SessionHost,
        agents: Mapping[str, Agent],
        changed: Callable[[], object],
        *,
        watched: bool,
    ) -> None:
        self._engine = engine
        self._host = host
        self._agents = agents
        self._changed = changed
        self._watched = watched
        self._pressed: dict[str, _Pressed] = {}
        # Held while one is begun or takes a step, the saving of its Note included, so that a
        # Cancel comes either before or after it. What only reads the progress does without.
        self._lock = Lock()

    def of_session(self, agent: str, live: LiveSession) -> ContinueFresh:
        """What to say of the live Session, whose Agent has this key."""
        pressed = None if live.key is None else self._pressed.get(live.key)
        progress = None if pressed is None else pressed.progress
        under_way = progress is not None and progress.state in UNDER_WAY
        found = refusal(self._agents[agent], live, self._watched, under_way)
        return ContinueFresh(found is None, found, progress)

    def start(self, task_id: int) -> None:
        """Ask the Agent of the Task's live Session for a handoff, which `follow` then waits for.
        Refused, with nothing typed, if it can't be pressed now.
        """
        with Session(self._engine) as db:
            agent = self._agents[get_task(db, task_id).agent]
        try:
            live = {s.task_id: s for s in self._host.live_sessions()}
        except SessionHostError as error:
            raise UpstreamFailure(
                "sessions_unreadable", f"Could not check for the Session: {error}"
            ) from error
        if task_id not in live:
            raise RuleViolation("no_session", "This Task has no live Session.", task_id=task_id)
        key, pressed = self._begin(agent, live[task_id], {s.key for s in live.values()})
        self._changed()  # typing takes a second, in which other pages are to show it already
        try:
            pressed.before = self._host.last_turn(key)
            self._host.type_prompt(task_id, HANDOFF_PROMPT, pressed.keys.stash_keys)
            pressed.typed = True
        except SessionHostError as error:
            raise RuleViolation("prompt_not_typed", str(error), task_id=task_id) from error
        finally:
            if not pressed.typed:
                with self._lock:
                    if self._pressed.get(key) is pressed:
                        del self._pressed[key]
                self._changed()

    def _begin(
        self, agent: Agent, live: LiveSession, live_keys: set[str | None]
    ) -> tuple[str, _Pressed]:
        with self._lock:
            before = self._pressed.get(live.key or "")
            under_way = before is not None and before.progress.state in UNDER_WAY
            refused = refusal(agent, live, self._watched, under_way)
            if refused is not None:
                raise RuleViolation(refused.code, refused.message, task_id=live.task_id)
            assert live.key is not None and agent.continue_fresh is not None  # or it was refused
            for ended in self._pressed.keys() - live_keys:
                del self._pressed[ended]
            pressed = _Pressed(
                live.task_id, agent.display_name, agent.continue_fresh, Progress("writing_handoff")
            )
            self._pressed[live.key] = pressed
            return live.key, pressed

    def cancel(self, task_id: int) -> None:
        """Stop waiting for the handoff in the Task's Session. The Agent isn't interrupted. With
        none under way, as when it has just ended, nothing changes.
        """
        with Session(self._engine) as db:
            get_task(db, task_id)  # refuses a Task that doesn't exist
        with self._lock:
            for pressed in self._pressed.values():
                if pressed.task_id == task_id and pressed.progress.state in UNDER_WAY:
                    pressed.progress = _stopped(
                        "cancelled",
                        f"Cancelled, so no Note is saved. {pressed.agent} may still finish its "
                        "reply.",
                    )

    def follow(self) -> None:
        """Look at each Session with one under way, and have it take its next step if it can.
        Never raises.
        """
        # Taken before the Sessions are listed, so that one missing there has ended.
        waiting = {
            key: pressed
            for key, pressed in list(self._pressed.items())
            if pressed.typed and pressed.progress.state in UNDER_WAY
        }
        if not waiting:
            return
        try:
            live = {session.key: session for session in self._host.live_sessions()}
        except SessionHostError:
            return  # which says nothing of any Session
        except Exception:
            logger.exception("Could not look at the Sessions with a Continue fresh under way")
            return
        for key, pressed in waiting.items():
            if self._follow_one(key, pressed, live.get(key)):
                self._changed()

    def _follow_one(self, key: str, pressed: _Pressed, live: LiveSession | None) -> bool:
        """Returns whether its progress has changed."""
        turn: LastTurn | Exception = LastTurn()
        try:
            if live is not None:
                turn = self._host.last_turn(key)
        except Exception as error:
            turn = error  # dealt with below, unless it was cancelled meanwhile
        with self._lock:
            if pressed.progress.state not in UNDER_WAY:  # cancelled meanwhile
                return False
            if live is None:
                # The page that shows it says so, as an ended Session is in no list.
                logger.info(
                    "The Session of %s ended before its handoff was saved",
                    task_numbers.log_name(self._engine, pressed.task_id),
                )
                self._pressed.pop(key, None)
                return True
            try:
                if isinstance(turn, Exception):
                    raise turn
                progress = self._next(pressed, live, turn)
            except SessionHostError as error:
                progress = _stopped("cdeck_failed", f"No Note was saved. {error}")
            except Exception:  # the Session is left alone, whatever went wrong
                logger.exception(
                    "Could not follow the Continue fresh of %s",
                    task_numbers.log_name(self._engine, pressed.task_id),
                )
                progress = _stopped(
                    "cdeck_failed",
                    "No Note was saved, as cdeck failed to follow the Session. Its log says why.",
                )
            if progress is None:
                return False
            pressed.progress = progress
            return True

    def _next(self, pressed: _Pressed, live: LiveSession, turn: LastTurn) -> Progress | None:
        """What a look at the Session makes of the progress; None to wait on."""
        name = pressed.agent
        prompt = turn.prompt if turn.prompt != pressed.before.prompt else None
        exchange = turn.exchange if turn.exchange != pressed.before.exchange else None
        is_ours = pressed.keys.is_same_prompt
        needs_input = live.reported is not None and live.reported.state == "needs_input"
        if prompt is not None:
            ours = is_ours(HANDOFF_PROMPT, prompt.text)
            # A turn after the one that wrote the handoff may have begun, or be over, by now.
            written = exchange is not None and is_ours(HANDOFF_PROMPT, exchange.prompt)
            pressed.asked = pressed.asked or ours or written
            if not ours and not pressed.keys.is_background_report(prompt.text):
                return _stopped(
                    "other_prompt",
                    "Another prompt was sent before the handoff was saved, so no Note was saved. "
                    f"Press again once {name} has ended its turn.",
                )
            over_since = _main_turn_over_since(live)
            # Before the hook reports a prompt, the turn still reads as over from before it.
            over = over_since is not None and over_since >= prompt.sent_at
            replied = exchange is not None and exchange.finished_at >= prompt.sent_at
            if over and replied and exchange and is_continuation_note(exchange.reply):
                # Also in answer to a report of background work: one that arrives while the
                # handoff is written becomes part of its turn, and is then the prompt sent last.
                return self._save(pressed, exchange.reply)
            if not ours and self._is_past_handoff(pressed, prompt.sent_at, over, written):
                return _stopped(
                    "out_of_date",
                    "Background work reported back before the handoff was saved, so it may be out "
                    "of date. No Note was saved. Press again.",
                )
            if ours and over and replied:
                return _stopped(
                    "not_a_handoff",
                    f"{name} replied with something other than a handoff, so no Note was saved. "
                    "Read its reply in the Terminal.",
                )
            if ours and over:
                return _stopped(
                    "turn_ended",
                    f"{name}'s turn ended without a handoff, so no Note was saved. Look in the "
                    "Terminal, then press again.",
                )
        if needs_input:
            return _stopped(
                "needs_input",
                f"{name} needs your input, so no Note was saved. See to it in the Terminal, then "
                "press again.",
            )
        return None

    def _is_past_handoff(
        self, pressed: _Pressed, sent_at: datetime, over: bool, written: bool
    ) -> bool:
        """Whether a report of background work, the prompt sent last and at `sent_at`, came after
        the turn that was to write the handoff. `over` is whether the turn of the report is.
        """
        # One that arrives just before the handoff prompt has a turn first, and the handoff prompt
        # is sent as soon as that is over. So if it isn't by the next look, it came and went.
        seen_over, pressed.report_over = pressed.report_over, sent_at if over else None
        return written or (over and (pressed.asked or seen_over == sent_at))

    def _save(self, pressed: _Pressed, reply: str) -> Progress:
        try:
            with Session(self._engine) as db:
                note = notes.add_note(db, pressed.task_id, reply, Author.AGENT)
                return Progress("note_saved", note_id=note.id)
        except DomainError as error:
            why = error.message
        except Exception:
            logger.exception(
                "Could not save the Continuation Note of %s",
                task_numbers.log_name(self._engine, pressed.task_id),
            )
            why = "cdeck's log says why."
        return _stopped(
            "note_not_saved",
            f"The handoff couldn't be saved as a Note: {why} It is still in the Terminal.",
        )


def _stopped(code: StopCode, message: str) -> Progress:
    return Progress("stopped", StopReason(code, message))
