"""Continue fresh (ADR-0072), from the press to its end: whether it can be pressed on a live
Session, how far one under way has come, and what is typed into the Session on the way.

First the Agent is asked for a handoff, which the Session watch waits for (`follow`) and saves on
the Task as a Continuation Note. A thread of its own does the rest, so that the watch isn't held
up: it clears the conversation and sends the fresh one the Task and the Note.

What it is told of a Session is what the Session's hooks save: the prompt sent last, the last
exchange, the conversation, and since when the main turn is over. Those are looked at again and
again, so more than one thing can have happened between two looks, and a decision goes by the times
in them, never by what an earlier look saw. How far each has come is kept in memory only, so that
after a restart nothing goes on by itself.
"""

import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from threading import Event, Lock, Thread
from time import monotonic
from typing import Literal

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from cdeck.agents.registry import Agent, ContinueFreshKeys
from cdeck.board import notes, task_numbers
from cdeck.board.authors import Author
from cdeck.board.continuation_note import HANDOFF_PROMPT, fresh_prompt, is_continuation_note
from cdeck.board.errors import DomainError, RuleViolation, UpstreamFailure
from cdeck.board.models import Note
from cdeck.board.task_lookup import get_task
from cdeck.session_host import (
    LastTurn,
    LiveSession,
    SentPrompt,
    SessionHost,
    SessionHostError,
    typeable,
)

logger = logging.getLogger(__name__)

# How long the turn that wrote the handoff must have been over, with nothing sent since, before the
# clear is typed: what finished in the background during that turn is reported right after it.
SETTLE_SECONDS = 1.0
# How long the clear has to begin a new conversation, and then the Agent to report the prompt with
# the Note as sent, which a turn under way doesn't count towards. And how often both are looked at.
CLEAR_SECONDS = 10.0
SENT_SECONDS = 10.0
POLL_SECONDS = 0.2
# For the threads under way to end once the app stops.
STOP_SECONDS = 5.0

RefusalCode = Literal[
    "agent_unsupported",
    "watch_off",
    "no_key",
    "under_way",
    "needs_input",
    "mid_turn",
    "note_not_sent",
]
# How far one has come, in order: the first three are under way. `done` and `stopped` are how it
# ends before and at its end, and `note_not_sent` how it fails once the conversation is cleared.
ProgressState = Literal[
    "writing_handoff", "clearing", "sending_note", "done", "stopped", "note_not_sent"
]
UNDER_WAY: tuple[ProgressState, ...] = ("writing_handoff", "clearing", "sending_note")
StopCode = Literal[
    "cancelled",
    "other_prompt",
    "out_of_date",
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
    saved_from: SentPrompt | None = None  # the prompt sent last when the Note was saved
    note: str = ""  # the text of the Continuation Note, once saved
    # The prompt with the Note, once it is put together.
    fresh: str = ""
    # The prompt sent last that says nothing of the one with the Note.
    seen: SentPrompt | None = None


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
    if live.reported is not None and live.reported.state == "needs_input":
        return Refusal("needs_input", f"{name} needs your input. See to it in the Terminal first.")
    if _main_turn_over_since(live) is None:
        return Refusal("mid_turn", f"Wait until {name} has ended its turn.")
    if state == "note_not_sent":
        return Refusal(
            "note_not_sent",
            "The conversation is cleared and the Continuation Note is not sent yet. Send it, or "
            "send a prompt of your own.",
        )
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
    calls `follow` again and again: without that, none can be pressed. `starting` gives what a
    Start would send the Agent for the Task of this id, without a Starter skill.

    Nothing is cleared or sent unless `running` is in effect.
    """

    def __init__(
        self,
        engine: Engine,
        host: SessionHost,
        agents: Mapping[str, Agent],
        changed: Callable[[], object],
        starting: Callable[[int], str],
        *,
        watched: bool,
    ) -> None:
        self._engine = engine
        self._host = host
        self._agents = agents
        self._changed = changed
        self._starting = starting
        self._watched = watched
        self._pressed: dict[str, _Pressed] = {}
        # Held while one is begun or takes a step, the saving of its Note included, so that a
        # Cancel comes either before or after it. What only reads the progress does without. It is
        # never held while something is typed or waited for.
        self._lock = Lock()
        self._stop = Event()  # set while the app is not running
        self._stop.set()
        self._threads: list[Thread] = []

    @contextmanager
    def running(self) -> Iterator[None]:
        """While the app runs. On leaving, each thread under way is told to type nothing more."""
        stop = self._stop = Event()
        try:
            yield
        finally:
            stop.set()
            deadline = monotonic() + STOP_SECONDS
            for thread in self._threads:
                thread.join(max(0.0, deadline - monotonic()))

    def of_session(self, agent: str, live: LiveSession) -> ContinueFresh:
        """What to say of the live Session, whose Agent has this key."""
        pressed = None if live.key is None else self._pressed.get(live.key)
        progress = None if pressed is None else pressed.progress
        state = None if progress is None else progress.state
        found = refusal(self._agents[agent], live, self._watched, state)
        return ContinueFresh(found is None, found, progress)

    def start(self, task_id: int) -> None:
        """Ask the Agent of the Task's live Session for a handoff, which `follow` then waits for.
        Refused, with nothing typed, if it can't be pressed now.
        """
        agent, live = self._find(task_id)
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

    def _find(self, task_id: int) -> tuple[Agent, dict[int, LiveSession]]:
        """The Task's Agent, and the live Sessions by Task id, among them the Task's."""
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
        return agent, live

    def _begin(
        self, agent: Agent, live: LiveSession, live_keys: set[str | None]
    ) -> tuple[str, _Pressed]:
        with self._lock:
            before = self._pressed.get(live.key or "")
            state = None if before is None else before.progress.state
            refused = refusal(agent, live, self._watched, state)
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
        """Stop waiting for the handoff in the Task's Session, or keep the conversation that was
        about to be cleared. The Agent isn't interrupted. With none under way, as when it has just
        ended, or once it is clearing, nothing changes.
        """
        with Session(self._engine) as db:
            get_task(db, task_id)  # refuses a Task that doesn't exist
        with self._lock:
            for pressed in self._pressed.values():
                if pressed.task_id == task_id and pressed.progress.state == "writing_handoff":
                    note_id = pressed.progress.note_id
                    message = (
                        f"Cancelled, so no Note is saved. {pressed.agent} may still finish its "
                        "reply."
                        if note_id is None
                        else f"Cancelled. {_KEPT}."
                    )
                    pressed.progress = _stopped("cancelled", message, note_id)

    def send_note(self, task_id: int) -> None:
        """Send the Task's newest Continuation Note to the cleared conversation again, as after
        the clear. Refused unless the last one is `note_not_sent`, and while the Agent is at work
        or needs input, so that a prompt it has yet to take isn't sent twice.
        """
        agent, live = self._find(task_id)
        session = live[task_id]
        key = session.key or ""
        name = agent.display_name
        with self._lock:
            pressed = self._pressed.get(key)
            if pressed is None or pressed.progress.state != "note_not_sent":
                raise _nothing_to_send(task_id)
            if session.reported is not None and session.reported.state == "needs_input":
                raise RuleViolation(
                    "needs_input",
                    f"{name} needs your input. See to it in the Terminal first.",
                    task_id=task_id,
                )
            if _main_turn_over_since(session) is None:
                raise RuleViolation(
                    "mid_turn", f"Wait until {name} has ended its turn.", task_id=task_id
                )
            try:
                turn = self._host.last_turn(key)
            except SessionHostError as error:
                raise UpstreamFailure(
                    "sessions_unreadable", f"Could not check for the Session: {error}"
                ) from error
            settled = self._settle(key, pressed, turn)
            if not settled:
                note = self._newest_note(task_id)
                pressed.note, pressed.seen = note.text, turn.prompt
                pressed.progress = Progress("sending_note", note_id=note.id)
        self._changed()
        if settled:
            raise _nothing_to_send(task_id)
        self._in_a_thread(key, pressed, self._send_again)

    def _newest_note(self, task_id: int) -> Note:
        """The Task's newest Continuation Note."""
        query = select(Note).where(Note.task_id == task_id, Note.author == Author.AGENT.value)
        with Session(self._engine) as db:
            for note in db.exec(query.order_by(col(Note.created_at).desc(), col(Note.id).desc())):
                if is_continuation_note(note.text):
                    return note
        raise RuleViolation(
            "no_note", "This Task has no Continuation Note to send.", task_id=task_id
        )

    def _settle(self, key: str, pressed: _Pressed, turn: LastTurn) -> bool:
        """With the lock held, for one that is `note_not_sent`: once a prompt has been sent in the
        conversation, `done` if it was the one with the Note, and else forgotten. Returns whether
        it has.
        """
        if not _is_newer(turn.prompt, pressed.seen):
            return False
        if _is_delivered(pressed, turn):
            pressed.progress = Progress("done", note_id=pressed.progress.note_id)
        else:
            self._pressed.pop(key, None)
        return True

    def follow(self) -> None:
        """Look at each Session with a handoff being written or a Note not sent, and have it take
        its next step if it can. Never raises.
        """
        # Taken before the Sessions are listed, so that one missing there has ended.
        waiting = {
            key: pressed
            for key, pressed in list(self._pressed.items())
            if pressed.typed and _is_followed(pressed.progress)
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
            if not _is_followed(pressed.progress):  # cancelled or gone on meanwhile
                return False
            if live is None:
                # The page that shows it says so, as an ended Session is in no list.
                self._forget_ended(key, pressed)
                return True
            if pressed.progress.state == "note_not_sent":
                return not isinstance(turn, Exception) and self._settle(key, pressed, turn)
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
        if progress.note_id is not None:  # saved, so the rest follows
            self._in_a_thread(key, pressed, self._clear_and_send)
        return True

    def _forget_ended(self, key: str, pressed: _Pressed) -> None:
        logger.info(
            "The Session of %s ended before its Continue fresh did",
            task_numbers.log_name(self._engine, pressed.task_id),
        )
        self._pressed.pop(key, None)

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
                pressed.saved_from = prompt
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
                pressed.note = note.text
                return Progress("writing_handoff", note_id=note.id)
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

    # From here on in a thread of its own.

    def _in_a_thread(
        self, key: str, pressed: _Pressed, run: Callable[[str, _Pressed, Event], None]
    ) -> None:
        thread = Thread(
            target=run,
            args=(key, pressed, self._stop),
            name="continue-fresh",
            daemon=True,  # one still waiting on tmux must not keep the process alive
        )
        self._threads = [other for other in self._threads if other.is_alive()]
        thread.start()
        self._threads.append(thread)

    def _clear_and_send(self, key: str, pressed: _Pressed, stop: Event) -> None:
        """Clear the conversation, once the Note is saved, and send the fresh one the Note. Never
        raises.
        """
        try:
            # Before the clear, so that a failure to build it leaves the conversation alone.
            pressed.fresh = self._fresh_prompt(pressed)
            before = self._begin_clear(key, pressed, stop)
            if before is not None and self._clear(key, pressed, before, stop):
                self._send(key, pressed, stop)
        except Exception:
            logger.exception(
                "Could not go on with the Continue fresh of %s",
                task_numbers.log_name(self._engine, pressed.task_id),
            )
            if pressed.progress.state == "sending_note":
                self._not_sent(key, pressed, "cdeck_failed", _UNSENT_FAILED)
            elif pressed.progress.state == "clearing":
                self._end(
                    pressed,
                    "cdeck_failed",
                    "cdeck failed while clearing the conversation, so look in the Terminal. The "
                    "Continuation Note is saved. cdeck's log says why.",
                )
            else:
                self._end(
                    pressed,
                    "cdeck_failed",
                    f"{_KEPT}, as cdeck failed to go on. Its log says why.",
                )

    def _send_again(self, key: str, pressed: _Pressed, stop: Event) -> None:
        """Send the Note to the conversation cleared earlier. Never raises."""
        try:
            pressed.fresh = self._fresh_prompt(pressed)
            self._send(key, pressed, stop)
        except Exception:
            logger.exception(
                "Could not send the Continuation Note of %s",
                task_numbers.log_name(self._engine, pressed.task_id),
            )
            self._not_sent(key, pressed, "cdeck_failed", _UNSENT_FAILED)

    def _fresh_prompt(self, pressed: _Pressed) -> str:
        # As it will be typed, so that it is told when the Agent reports it.
        return typeable(fresh_prompt(self._starting(pressed.task_id), pressed.note))

    def _begin_clear(self, key: str, pressed: _Pressed, stop: Event) -> LiveSession | None:
        """Look at the Session until it has settled, and go to `clearing` if it may still be
        cleared. Returns the Session as it was then, or None if nothing is to be typed.
        """
        settled = monotonic() + SETTLE_SECONDS
        while True:
            is_last = monotonic() >= settled
            live = self._session(key)
            if live is None:
                self._ended(key, pressed)
                return None
            turn = self._host.last_turn(key)
            kept = self._reason_to_keep(pressed, live, turn)
            if kept is not None:
                self._end(pressed, kept.code, kept.message)
                return None
            if is_last:
                break
            stop.wait(POLL_SECONDS)
            if pressed.progress.state != "writing_handoff" or stop.is_set():  # cancelled
                return None
        with self._lock:
            if pressed.progress.state != "writing_handoff" or stop.is_set():
                return None
            pressed.progress = replace(pressed.progress, state="clearing")
            pressed.seen = turn.prompt  # as `/clear` is no prompt the Agent reports
        self._changed()
        return live

    def _reason_to_keep(
        self, pressed: _Pressed, live: LiveSession, turn: LastTurn
    ) -> StopReason | None:
        """Why the conversation stays, though the Note is saved; None if it may be cleared."""
        name = pressed.agent
        if live.reported is not None and live.reported.state == "needs_input":
            return StopReason(
                "needs_input",
                f"{_KEPT}, as {name} needs your input. See to it in the Terminal, then press "
                "again.",
            )
        if turn.prompt != pressed.saved_from:
            if turn.prompt is not None and pressed.keys.is_background_report(turn.prompt.text):
                return StopReason(
                    "out_of_date",
                    f"{_KEPT}, as background work reported back meanwhile, so the Note may be "
                    f"out of date. Press again once {name} has ended its turn.",
                )
            return StopReason(
                "other_prompt",
                f"{_KEPT}, as another prompt was sent meanwhile. Press again once {name} has "
                "ended its turn.",
            )
        if _main_turn_over_since(live) is None:
            return StopReason(
                "mid_turn",
                f"{_KEPT}, as {name} is at work again. Press again once it has ended its turn.",
            )
        return None

    def _clear(self, key: str, pressed: _Pressed, before: LiveSession, stop: Event) -> bool:
        """Type the clear command, and wait for the new conversation. Returns whether it came."""
        try:
            self._host.type_prompt(
                pressed.task_id, pressed.keys.clear_command, pressed.keys.stash_keys
            )
        except SessionHostError as error:
            if self._is_gone(key):
                self._ended(key, pressed)
            else:
                self._end(pressed, "clear_not_typed", f"{_KEPT}. {error}")
            return False
        deadline = monotonic() + CLEAR_SECONDS
        while not stop.is_set():
            try:
                live = self._session(key)
            except SessionHostError:
                live = before  # which says nothing of the Session
            if live is None:
                self._ended(key, pressed)
                return False
            if live.conversation_id != before.conversation_id:
                with self._lock:
                    pressed.progress = replace(pressed.progress, state="sending_note")
                self._changed()
                return True
            if monotonic() >= deadline:
                self._end(
                    pressed,
                    "not_cleared",
                    "The conversation didn't clear in time, and cdeck can't tell whether it is "
                    "cleared, so look in the Terminal. The Continuation Note is saved.",
                )
                return False
            stop.wait(POLL_SECONDS)
        return False

    def _send(self, key: str, pressed: _Pressed, stop: Event) -> None:
        """Type the prompt with the Note, and wait until the Agent reports it as sent."""
        live = self._session(key)
        if live is None:
            self._ended(key, pressed)
            return
        if live.reported is not None and live.reported.state == "needs_input":
            self._not_sent(
                key,
                pressed,
                "needs_input",
                f"{_UNSENT}, as {pressed.agent} needs your input. See to it in the Terminal, then "
                "send the Note.",
            )
            return
        if stop.is_set():
            return
        try:
            self._host.type_prompt(pressed.task_id, pressed.fresh, pressed.keys.stash_keys)
        except SessionHostError as error:
            if self._is_gone(key):
                self._ended(key, pressed)
            else:
                self._not_sent(key, pressed, "prompt_not_typed", f"{_UNSENT}. {error}")
            return
        left, looked = SENT_SECONDS, monotonic()
        while not stop.is_set():
            at_work = False
            try:
                live = self._session(key)
                if live is None:
                    self._ended(key, pressed)
                    return
                at_work = live.main_turn_over is False
                if _is_delivered(pressed, self._host.last_turn(key)):
                    with self._lock:
                        pressed.progress = Progress("done", note_id=pressed.progress.note_id)
                    self._changed()
                    return
            except SessionHostError:
                pass  # asked again, while there is time
            now = monotonic()
            # A prompt sent during a turn is queued by the Agent until the turn is over.
            if not at_work:
                left -= now - looked
            looked = now
            if left <= 0:
                self._not_sent(
                    key,
                    pressed,
                    "not_confirmed",
                    f"{_UNSENT}, or {pressed.agent} didn't report it. Look in the Terminal before "
                    "you send it again.",
                )
                return
            stop.wait(POLL_SECONDS)

    def _session(self, key: str) -> LiveSession | None:
        """The live Session with this key; None once it has ended."""
        return next((s for s in self._host.live_sessions() if s.key == key), None)

    def _is_gone(self, key: str) -> bool:
        """Whether the Session is known to have ended."""
        try:
            return self._session(key) is None
        except SessionHostError:
            return False

    def _ended(self, key: str, pressed: _Pressed) -> None:
        with self._lock:
            self._forget_ended(key, pressed)
        self._changed()

    def _end(self, pressed: _Pressed, code: StopCode, message: str) -> None:
        """Have one stop, unless it has ended some other way meanwhile."""
        with self._lock:
            if pressed.progress.state not in UNDER_WAY:
                return
            pressed.progress = _stopped(code, message, pressed.progress.note_id)
        self._changed()

    def _not_sent(self, key: str, pressed: _Pressed, code: StopCode, message: str) -> None:
        try:
            prompt = self._host.last_turn(key).prompt
        except Exception:
            prompt = None
        with self._lock:
            # A report of background work that came first is not to take the offer away.
            if prompt is not None and pressed.keys.is_background_report(prompt.text):
                pressed.seen = prompt
            pressed.progress = Progress(
                "note_not_sent", StopReason(code, message), pressed.progress.note_id
            )
        self._changed()


# What the reasons open with, before the clear and after it.
_KEPT = "The Continuation Note is saved, but the conversation was not cleared"
_UNSENT = "The conversation was cleared, but the Continuation Note wasn't sent"
_UNSENT_FAILED = f"{_UNSENT}, as cdeck failed to send it. Its log says why."


def _is_followed(progress: Progress) -> bool:
    """Whether the Session watch has something to look for: the handoff, or a prompt after a Note
    that wasn't sent.
    """
    if progress.state == "writing_handoff":
        return progress.note_id is None  # once saved, a thread of its own goes on
    return progress.state == "note_not_sent"


def _is_newer(prompt: SentPrompt | None, than: SentPrompt | None) -> bool:
    return prompt is not None and (than is None or prompt.sent_at > than.sent_at)


def _is_delivered(pressed: _Pressed, turn: LastTurn) -> bool:
    """Whether the Agent has reported the prompt with the Note as sent since `pressed.seen`."""
    ours = pressed.keys.is_same_prompt
    prompt, exchange = turn.prompt, turn.exchange
    if prompt is not None and _is_newer(prompt, pressed.seen) and ours(pressed.fresh, prompt.text):
        return True
    since = None if pressed.seen is None else pressed.seen.sent_at
    return (
        exchange is not None
        and (since is None or exchange.finished_at > since)
        and ours(pressed.fresh, exchange.prompt)
    )


def _nothing_to_send(task_id: int) -> RuleViolation:
    return RuleViolation(
        "nothing_to_send",
        "There is no Continuation Note waiting to be sent in this Session.",
        task_id=task_id,
    )


def _stopped(code: StopCode, message: str, note_id: int | None = None) -> Progress:
    return Progress("stopped", StopReason(code, message), note_id)
