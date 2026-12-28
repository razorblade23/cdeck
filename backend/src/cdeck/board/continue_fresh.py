"""Continue fresh (ADR-0072), from the press to its end: whether it can be pressed on a live
Session, how far one under way has come, and what is typed into the Session on the way.

First the Agent is asked for a handoff, which the Session watch waits for (`follow`) and saves on
the Task as a Continuation Note. A thread of its own does the rest, so that the watch isn't held
up: it waits until the main turn is over, clears the conversation and sends the fresh one the Task,
the Note, and what background work reported between the handoff and the clear.

What it is told of a Session is what the Session's hooks save: a log of its last turns, the
conversation, and since when the main turn is over. More than one thing can have happened between
two looks at those, but the log holds it all. The Session is always looked at before its log, which
the hooks write first, so the log is never behind. How far each has come is kept in memory only, so
that after a restart nothing goes on by itself.
"""

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import Event, Lock, Thread
from time import monotonic
from typing import Literal

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from cdeck.agents.registry import Agent, ContinueFreshKeys
from cdeck.board import notes, task_numbers
from cdeck.board.authors import Author
from cdeck.board.continuation_note import (
    HANDOFF_PROMPT,
    Report,
    fresh_prompt,
    is_continuation_note,
)
from cdeck.board.errors import DomainError, RuleViolation, UpstreamFailure
from cdeck.board.models import Note
from cdeck.board.task_lookup import get_task
from cdeck.session_host import LiveSession, SessionHost, SessionHostError, Turn, typeable

logger = logging.getLogger(__name__)

# How long the main turn must have been over before the clear is typed. What finished in the
# background during a turn is reported right after it, and begins the next: nothing would be lost,
# but what cdeck types into a turn could answer a permission prompt of it.
SETTLE_SECONDS = 1.0
# How long the clear has to begin a new conversation, and then the Agent to report the prompt with
# the Note as sent, which a turn under way doesn't count towards. And how often both are looked at.
CLEAR_SECONDS = 10.0
SENT_SECONDS = 10.0
POLL_SECONDS = 0.2
TURN_POLL_SECONDS = 1.0  # while a turn is waited for before the clear, which can take long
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
    pressed_at: datetime  # UTC. What was sent before says nothing of this one.
    typed: bool = False  # whether the handoff prompt has been typed into the Session
    asked: Turn | None = None  # the turn of the handoff prompt, once the Session has logged it
    written: Turn | None = None  # the turn whose reply was the handoff, once that is saved
    note: str = ""  # the text of the Continuation Note, once saved
    # What background work reported after the handoff prompt in the conversation it was sent in,
    # and whether that is known to be all.
    reports: Sequence[Report] = ()
    all_known: bool = True
    fresh: str = ""  # the prompt with the Note, once it is put together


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
        pressed_at = datetime.now(UTC)  # before the Session is looked at, so nothing is missed
        agent, live = self._find(task_id)
        live_keys = {session.key for session in live.values()}
        key, pressed = self._begin(agent, live[task_id], live_keys, pressed_at)
        self._changed()  # typing takes a second, in which other pages are to show it already
        try:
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
        self, agent: Agent, live: LiveSession, live_keys: set[str | None], pressed_at: datetime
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
                live.task_id,
                agent.display_name,
                agent.continue_fresh,
                Progress("writing_handoff"),
                pressed_at,
            )
            self._pressed[live.key] = pressed
            return live.key, pressed

    def cancel(self, task_id: int) -> None:
        """Stop waiting for the handoff in the Task's Session, or for the turn after it to end, and
        keep the conversation. The Agent isn't interrupted. With none under way, as when it has just
        ended, or once it is clearing, nothing changes.
        """
        with Session(self._engine) as db:
            get_task(db, task_id)  # refuses a Task that doesn't exist
        with self._lock:
            for pressed in self._pressed.values():
                if pressed.task_id == task_id and pressed.progress.state in CANCELLABLE:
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
                turns = self._host.turns(key)
            except SessionHostError as error:
                raise UpstreamFailure(
                    "sessions_unreadable", f"Could not check for the Session: {error}"
                ) from error
            settled = self._settle(key, pressed, turns)
            if not settled:
                note = self._newest_note(task_id)
                pressed.note = note.text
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

    def _settle(self, key: str, pressed: _Pressed, turns: Sequence[Turn]) -> bool:
        """With the lock held, for one that is `note_not_sent`: once a prompt has been sent in the
        fresh conversation, `done` if it was the one with the Note, and else forgotten. Returns
        whether it has. A report of background work is no such prompt.
        """
        if _is_delivered(pressed, turns):
            pressed.progress = Progress("done", note_id=pressed.progress.note_id)
        elif _own_prompt(pressed, _since_clear(pressed, turns)):
            self._pressed.pop(key, None)
        else:
            return False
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
        turns: Sequence[Turn] | Exception = ()
        try:
            if live is not None:
                turns = self._host.turns(key)
        except Exception as error:
            turns = error  # dealt with below, unless it was cancelled meanwhile
        with self._lock:
            if not _is_followed(pressed.progress):  # cancelled or gone on meanwhile
                return False
            if live is None:
                # The page that shows it says so, as an ended Session is in no list.
                self._forget_ended(key, pressed)
                return True
            if pressed.progress.state == "note_not_sent":
                return not isinstance(turns, Exception) and self._settle(key, pressed, turns)
            try:
                if isinstance(turns, Exception):
                    raise turns
                progress = self._next(pressed, live, turns)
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

    def _next(self, pressed: _Pressed, live: LiveSession, turns: Sequence[Turn]) -> Progress | None:
        """What a look at the Session makes of the progress; None to wait on."""
        name = pressed.agent
        ours = pressed.keys.is_same_prompt
        since = [turn for turn in turns if turn.sent_at >= pressed.pressed_at]
        asked = next((turn for turn in since if ours(HANDOFF_PROMPT, turn.prompt)), None)
        if _own_prompt(pressed, [turn for turn in since if turn is not asked]):
            return _stopped(
                "other_prompt",
                "Another prompt was sent before the handoff was saved, so no Note was saved. "
                f"Press again once {name} has ended its turn.",
            )
        over_since = _main_turn_over_since(live)
        if asked is not None:
            pressed.asked = asked
            # The reply is with a report that came while the handoff was written, if one did.
            answers = since[since.index(asked) :]
            for turn in answers:
                if turn.reply is not None and is_continuation_note(turn.reply):
                    return self._save(pressed, turn, turn.reply)
            # Before the hook reports a prompt, the turn still reads as over from before it.
            if over_since is not None and over_since >= answers[-1].sent_at:
                if asked.reply is not None:
                    return _stopped(
                        "not_a_handoff",
                        f"{name} replied with something other than a handoff, so no Note was "
                        "saved. Read its reply in the Terminal.",
                    )
                return _stopped(
                    "turn_ended",
                    f"{name}'s turn ended without a handoff, so no Note was saved. Look in the "
                    "Terminal, then press again.",
                )
        elif pressed.asked is not None or (
            # A turn has come and gone, and the log knows nothing of it.
            not since and over_since is not None and over_since > pressed.pressed_at
        ):
            return _stopped(
                "cdeck_failed",
                f"No Note was saved, as the Session didn't save what {name} replied. Look in the "
                "Terminal.",
            )
        if live.reported is not None and live.reported.state == "needs_input":
            return _stopped(
                "needs_input",
                f"{name} needs your input, so no Note was saved. See to it in the Terminal, then "
                "press again.",
            )
        return None

    def _save(self, pressed: _Pressed, written: Turn, reply: str) -> Progress:
        """Save the reply of this turn as the Note."""
        pressed.written = written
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
        """Clear the conversation, once the Note is saved and the main turn is over, and send the
        fresh one the Note. Never raises.
        """
        try:
            if self._when_over(key, pressed, stop) is None:
                return
            # Before the clear, so that a failure leaves the conversation alone, but only now, as
            # the wait may have been long. It can take a while itself, so the turn is looked at
            # again after it.
            starting = self._starting(pressed.task_id)
            before = self._when_over(key, pressed, stop, then="clearing")
            if before is not None and self._clear(key, pressed, before, stop):
                self._put_together(pressed, starting)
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
            self._put_together(pressed, self._starting(pressed.task_id))
            self._send(key, pressed, stop)
        except Exception:
            logger.exception(
                "Could not send the Continuation Note of %s",
                task_numbers.log_name(self._engine, pressed.task_id),
            )
            self._not_sent(key, pressed, "cdeck_failed", _UNSENT_FAILED)

    def _put_together(self, pressed: _Pressed, starting: str) -> None:
        prompt = fresh_prompt(starting, pressed.note, pressed.reports, pressed.all_known)
        # As it will be typed, so that it is told when the Agent reports it.
        pressed.fresh = typeable(prompt)

    def _when_over(
        self, key: str, pressed: _Pressed, stop: Event, then: ProgressState | None = None
    ) -> LiveSession | None:
        """Wait until the main turn has been over for a moment, however long it takes, and go to the
        state `then`, if one is given, before anybody can cancel. Returns the Session as it was
        then, or None if nothing is to be typed.
        """
        while not stop.is_set():
            try:
                live = self._session(key)
            except SessionHostError:  # which says nothing of the Session
                stop.wait(TURN_POLL_SECONDS)
                continue
            if live is None:
                self._ended(key, pressed)
                return None
            turns = self._host.turns(key)
            kept = self._reason_to_keep(pressed, live, turns)
            if kept is not None:
                self._end(pressed, kept.code, kept.message)
                return None
            self._note_reports(pressed, turns)
            over_since = _main_turn_over_since(live)
            is_over = over_since is not None and over_since >= turns[-1].sent_at
            settled = (
                over_since is not None
                and is_over
                and datetime.now(UTC) - over_since >= timedelta(seconds=SETTLE_SECONDS)
            )
            with self._lock:
                before = pressed.progress
                if before.state not in CANCELLABLE or stop.is_set():
                    return None
                if settled and then is not None:
                    pressed.progress = replace(before, state=then)
                elif not is_over:
                    pressed.progress = replace(before, state="ending_turn")
                changed = pressed.progress != before
            if changed:
                self._changed()
            if settled:
                return live
            stop.wait(POLL_SECONDS if is_over else TURN_POLL_SECONDS)
        return None

    def _reason_to_keep(
        self, pressed: _Pressed, live: LiveSession, turns: Sequence[Turn]
    ) -> StopReason | None:
        """Why the conversation stays, though the Note is saved; None if it may be cleared once the
        main turn is over.
        """
        name = pressed.agent
        asked = pressed.asked
        if live.reported is not None and live.reported.state == "needs_input":
            return StopReason(
                "needs_input",
                f"{_KEPT}, as {name} needs your input. See to it in the Terminal, then press "
                "again.",
            )
        later = _after(asked, turns)
        if asked is None or later is None:
            return StopReason(
                "cdeck_failed",
                f"{_KEPT}, as the Session no longer says what came in after it. Press again once "
                f"{name} has ended its turn.",
            )
        if _own_prompt(pressed, later):
            return StopReason(
                "other_prompt",
                f"{_KEPT}, as another prompt was sent meanwhile. Press again once {name} has "
                "ended its turn.",
            )
        if live.conversation_id != asked.conversation_id:
            return StopReason(
                "other_conversation",
                "The Continuation Note is saved, but the Session is in another conversation by "
                "now, so cdeck didn't clear it or send the Note.",
            )
        finished_at, since = turns[-1].finished_at, live.main_turn_since
        if live.main_turn_over is False and finished_at and since and since > finished_at:
            # At something no prompt began, so nothing would tell the fresh conversation of it.
            return StopReason(
                "mid_turn",
                f"{_KEPT}, as {name} is at work again. Press again once it has ended its turn.",
            )
        return None

    def _note_reports(self, pressed: _Pressed, turns: Sequence[Turn]) -> None:
        """Note what background work has reported after the handoff prompt. If the log no longer
        goes back that far, what was noted before stays.
        """
        asked, written = pressed.asked, pressed.written
        later = _after(asked, turns)
        pressed.all_known = later is not None
        if asked is None or later is None:
            return
        pressed.reports = [
            # The handoff is no answer to one that came while it was written.
            Report(turn.prompt, None if _is_same_turn(turn, written) else turn.reply)
            for turn in later
            if turn.conversation_id == asked.conversation_id
            and pressed.keys.is_background_report(turn.prompt)
        ]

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
        cleared = self._wait_for(
            lambda live: live.conversation_id != before.conversation_id,
            CLEAR_SECONDS,
            key,
            pressed,
            stop,
        )
        if cleared is False:
            self._end(
                pressed,
                "not_cleared",
                "The conversation didn't clear in time, and cdeck can't tell whether it is "
                "cleared, so look in the Terminal. The Continuation Note is saved.",
            )
        if not cleared:
            return False
        # What came in while the clear was typed had its turn first, which is in the log by now.
        try:
            self._note_reports(pressed, self._host.turns(key))
        except Exception:  # the fresh conversation is told, as there is no way back
            logger.exception(
                "Could not read what was reported before the clear in the Session of %s",
                task_numbers.log_name(self._engine, pressed.task_id),
            )
            pressed.all_known = False
        with self._lock:
            pressed.progress = replace(pressed.progress, state="sending_note")
        self._changed()
        return True

    def _wait_for(
        self,
        is_so: Callable[[LiveSession], bool],
        seconds: float,
        key: str,
        pressed: _Pressed,
        stop: Event,
    ) -> bool | None:
        """Look at the Session until this is so of it, for as many seconds. What is typed during a
        turn the Agent queues until that is over, so a turn under way doesn't count towards them.
        Returns whether it became so in time; None if the Session or the app ended first.
        """
        left, looked = seconds, monotonic()
        while not stop.is_set():
            at_work = False
            try:
                live = self._session(key)
                if live is None:
                    self._ended(key, pressed)
                    return None
                at_work = live.main_turn_over is False
                if is_so(live):
                    return True
            except SessionHostError:
                pass  # asked again, while there is time
            now = monotonic()
            if not at_work:
                left -= now - looked
            looked = now
            if left <= 0:
                return False
            stop.wait(POLL_SECONDS)
        return None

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
        sent = self._wait_for(
            lambda _: _is_delivered(pressed, self._host.turns(key)),
            SENT_SECONDS,
            key,
            pressed,
            stop,
        )
        if sent:
            with self._lock:
                pressed.progress = Progress("done", note_id=pressed.progress.note_id)
            self._changed()
        elif sent is False:
            self._not_sent(
                key,
                pressed,
                "not_confirmed",
                f"{_UNSENT}, or {pressed.agent} didn't report it. Look in the Terminal before "
                "you send it again.",
            )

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
        with self._lock:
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


def _is_same_turn(turn: Turn, other: Turn | None) -> bool:
    """Whether they are one turn, which may have got its reply between two looks at it."""
    return other is not None and turn.sent_at == other.sent_at


def _after(asked: Turn | None, turns: Sequence[Turn]) -> list[Turn] | None:
    """The turns after that of the handoff prompt; None if the log doesn't hold that one, so that
    any of them may be missing.
    """
    if not any(_is_same_turn(turn, asked) for turn in turns):
        return None
    return [turn for turn in turns if asked is not None and turn.sent_at > asked.sent_at]


def _own_prompt(pressed: _Pressed, turns: Sequence[Turn]) -> bool:
    """Whether any of the turns was begun by something else than background work."""
    return not all(pressed.keys.is_background_report(turn.prompt) for turn in turns)


def _since_clear(pressed: _Pressed, turns: Sequence[Turn]) -> list[Turn]:
    """The turns of the conversation that took the place of the cleared one."""
    asked = pressed.asked
    return [
        turn
        for turn in turns
        if asked is not None
        and turn.sent_at > asked.sent_at
        and turn.conversation_id != asked.conversation_id
    ]


def _is_delivered(pressed: _Pressed, turns: Sequence[Turn]) -> bool:
    """Whether the prompt with the Note has been sent in the fresh conversation."""
    return pressed.fresh != "" and any(
        pressed.keys.is_same_prompt(pressed.fresh, turn.prompt)
        for turn in _since_clear(pressed, turns)
    )


def _nothing_to_send(task_id: int) -> RuleViolation:
    return RuleViolation(
        "nothing_to_send",
        "There is no Continuation Note waiting to be sent in this Session.",
        task_id=task_id,
    )


def _stopped(code: StopCode, message: str, note_id: int | None = None) -> Progress:
    return Progress("stopped", StopReason(code, message), note_id)
