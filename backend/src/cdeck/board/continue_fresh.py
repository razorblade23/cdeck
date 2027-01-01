"""Continue fresh (ADR-0072), from the press to its end: what is typed into the Session on the way,
and when. Whether it can be pressed is in `continue_fresh_rules`, and how the log of a Session's
turns is read in `turn_log`.

First the Agent is asked for a handoff, which the Session watch waits for (`follow`) and saves on
the Task as a Continuation Note. A thread of its own does the rest, so that the watch isn't held
up: it waits until the main turn is over, clears the conversation and sends the fresh one the Task,
the Note, and what came in between the handoff and the clear.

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

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.agents.registry import Agent, ContinueFreshSupport
from cdeck.board import note_marks, notes, task_numbers, turn_log
from cdeck.board.continuation_note import (
    HANDOFF_PROMPT,
    PassedOn,
    fresh_prompt,
    is_continuation_note,
)
from cdeck.board.continue_fresh_rules import (
    CANCELLABLE,
    UNDER_WAY,
    ContinueFresh,
    Progress,
    ProgressState,
    StopCode,
    StopReason,
    main_turn_over_for,
    main_turn_over_since,
    needs_input,
    not_ready,
    refusal,
)
from cdeck.board.errors import DomainError, RuleViolation, UpstreamFailure
from cdeck.board.models import Note
from cdeck.board.task_lookup import get_task
from cdeck.session_host import LiveSession, SessionHost, SessionHostError, Turn, typeable

logger = logging.getLogger(__name__)

# How long the main turn must have been over before the clear is typed, and the prompt with the
# Note. What finished in the background during a turn is reported right after it, and begins the
# next: nothing would be lost, but what cdeck types into a turn could answer a permission prompt.
SETTLE_SECONDS = 1.0
# How long the clear has to begin a new conversation, and then the Agent to report the prompt with
# the Note as sent, which a turn under way doesn't count towards. And how often both are looked at.
CLEAR_SECONDS = 10.0
SENT_SECONDS = 10.0
POLL_SECONDS = 0.2
TURN_POLL_SECONDS = 1.0  # while a turn is waited for before typing, which can take long
# For the threads under way to end once the app stops.
STOP_SECONDS = 5.0


@dataclass
class _Pressed:
    """One Continue fresh, from its press on."""

    task_id: int
    agent: str  # what messages call the Agent
    support: ContinueFreshSupport
    progress: Progress
    pressed_at: datetime  # UTC. What was sent before says nothing of this one.
    typed: bool = False  # whether the handoff prompt has been typed into the Session
    asked: Turn | None = None  # the turn of the handoff prompt, once the Session has logged it
    written: Turn | None = None  # the turn whose reply was the handoff, once that is saved
    note: str = ""  # the text of the Continuation Note, once saved
    # What came in after the handoff prompt in the conversation it was sent in, and whether that
    # is all: it is once the log was read after the clear.
    passed_on: Sequence[PassedOn] = ()
    all_known: bool = False
    unsent_at: datetime | None = None  # UTC; when the sending of the Note last failed
    fresh: str = ""  # the prompt with the Note, once it is put together

    def since_clear(self, turns: Sequence[Turn]) -> list[Turn]:
        """The turns of the fresh conversation, once there is one."""
        return [] if self.asked is None else turn_log.since_clear(self.asked, turns)


class ContinueFreshes:
    """Every Continue fresh of one run of the app, by the key of its Session, so that a later
    Session on the same Task knows nothing of it.

    `changed` is called after each step one takes, from any thread. `watched` is whether something
    calls `follow` again and again: without that, none can be pressed. `starting` gives what a
    Start would send the Agent for the Task of this id, without a Starter skill, its second argument
    being the id of the Continuation Note, which follows in full and is not summed up in it.

    Nothing is cleared or sent unless `running` is in effect, and no clear is begun once
    `stopping` is set.
    """

    def __init__(
        self,
        engine: Engine,
        host: SessionHost,
        agents: Mapping[str, Agent],
        changed: Callable[[], object],
        starting: Callable[[int, int | None], str],
        *,
        watched: bool,
        stopping: Event,
    ) -> None:
        self._engine = engine
        self._host = host
        self._agents = agents
        self._changed = changed
        self._starting = starting
        self._watched = watched
        self._stopping = stopping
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
        """While the app runs. On leaving, each thread under way is told to type nothing more.

        No clear is begun once `stopping` is set, which is before that; what follows a clear
        already begun is still typed until leaving, so that the Note gets there.
        """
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
        progress = (
            None if pressed is None else replace(pressed.progress, pressed_at=pressed.pressed_at)
        )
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
            self._host.type_prompt(task_id, HANDOFF_PROMPT, pressed.support.stash_keys)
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
        key = live[task_id].key or ""
        pressed = self._pressed.get(key)
        if pressed is None or pressed.progress.state != "note_not_sent":
            raise _nothing_to_send(task_id)
        busy = not_ready(agent, live[task_id])
        if busy is not None:
            raise RuleViolation(busy.code, busy.message, task_id=task_id)
        try:
            turns = self._host.turns(key)
        except SessionHostError as error:
            raise UpstreamFailure(
                "sessions_unreadable", f"Could not check for the Session: {error}"
            ) from error
        with self._lock:
            # Another request may have sent it meanwhile, or the watch have settled it.
            if self._pressed.get(key) is not pressed or pressed.progress.state != "note_not_sent":
                raise _nothing_to_send(task_id)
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
        """The Task's newest current Continuation Note, refused if there is none."""
        with Session(self._engine) as db:
            for note in reversed(note_marks.current_notes(db, task_id)):
                if note.category == "continuation":
                    return note
        raise RuleViolation(
            "no_note",
            "This Task has no current Continuation Note to send, as it was marked as Superseded or "
            "deleted. If it is still on the Task, take its mark off and send it again.",
            task_id=task_id,
        )

    def _settle(self, key: str, pressed: _Pressed, turns: Sequence[Turn]) -> bool:
        """With the lock held, for one whose Note was not sent: once a prompt has been sent in the
        fresh conversation since, `done` if it was the one with the Note, and else forgotten.
        Returns whether it has. A report of background work is no such prompt.
        """
        if _is_delivered(pressed, turns):
            pressed.progress = Progress("done", note_id=pressed.progress.note_id)
        elif _own_prompt(
            pressed,
            [
                turn
                for turn in pressed.since_clear(turns)
                if pressed.unsent_at is None or turn.sent_at > pressed.unsent_at
            ],
        ):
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
            try:
                changed = self._follow_one(key, pressed, live.get(key))
            except Exception:  # which is not to keep the others from being looked at
                logger.exception(
                    "Could not go on with the Continue fresh of %s",
                    task_numbers.log_name(self._engine, pressed.task_id),
                )
                continue
            if changed:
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
        ours = pressed.support.is_same_prompt
        since = [turn for turn in turns if turn.sent_at >= pressed.pressed_at]
        over_since = main_turn_over_since(live)
        asked = next((turn for turn in since if ours(HANDOFF_PROMPT, turn.prompt)), None)
        if _own_prompt(pressed, [turn for turn in since if turn is not asked]):
            return _stopped(
                "other_prompt",
                "Another prompt was sent before the handoff was saved, so no Note was saved. "
                f"Press again once {name} has ended its turn.",
            )
        if asked is not None:
            pressed.asked = asked
            # The reply is with a report that came while the handoff was written, if one did.
            for turn in since[since.index(asked) :]:
                if turn.reply is not None and is_continuation_note(turn.reply):
                    return self._save(pressed, turn, turn.reply)
            if main_turn_over_for(live, turns) is not None:
                if asked.reply is not None and _is_of_turn_before(asked, since):
                    return None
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
        if needs_input(live):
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
                note = notes.add_continuation_note(db, pressed.task_id, reply)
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
        try:
            thread.start()
        except RuntimeError:  # the system has no room for another
            self._fail(key, pressed)
            return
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
            starting = self._starting(pressed.task_id, pressed.progress.note_id)
            before = self._when_over(key, pressed, stop, then="clearing")
            if before is not None and self._clear(key, pressed, before, stop):
                self._send(key, pressed, starting, stop)
        except Exception:
            self._fail(key, pressed)

    def _fail(self, key: str, pressed: _Pressed) -> None:
        """Have one end that cdeck failed to go on with, for the exception being handled."""
        logger.exception(
            "Could not go on with the Continue fresh of %s",
            task_numbers.log_name(self._engine, pressed.task_id),
        )
        if pressed.progress.state == "sending_note":
            self._not_sent(
                pressed,
                "cdeck_failed",
                f"{_UNSENT}, as cdeck failed to send it. Its log says why.",
            )
        elif pressed.progress.state == "clearing":
            self._end(
                pressed,
                "cdeck_failed",
                "cdeck failed while clearing the conversation, so look in the Terminal. The "
                "Continuation Note is saved. cdeck's log says why.",
            )
        else:
            self._end(
                pressed, "cdeck_failed", f"{_KEPT}, as cdeck failed to go on. Its log says why."
            )

    def _send_again(self, key: str, pressed: _Pressed, stop: Event) -> None:
        """Send the Note to the conversation cleared earlier. Never raises."""
        try:
            starting = self._starting(pressed.task_id, pressed.progress.note_id)
            self._send(key, pressed, starting, stop, again=True)
        except Exception:
            self._fail(key, pressed)

    def _looks(self, key: str, pressed: _Pressed, stop: Event) -> Iterator[LiveSession]:
        """The Session as it is, again and again, until it has ended, which is dealt with, or the
        app has. A look that fails says nothing of the Session, and is left out.
        """
        while not stop.is_set():
            wait = TURN_POLL_SECONDS
            try:
                live = self._session(key)
            except SessionHostError:
                pass
            else:
                if live is None:
                    self._ended(key, pressed)
                    return
                yield live
                if main_turn_over_since(live) is not None:
                    wait = POLL_SECONDS
            stop.wait(wait)

    def _when_over(
        self, key: str, pressed: _Pressed, stop: Event, then: ProgressState | None = None
    ) -> LiveSession | None:
        """Wait until the main turn has been over for a moment, however long it takes, and go to the
        state `then`, if one is given, before anybody can cancel. Returns the Session as it was
        then, or None if nothing is to be typed.
        """
        for live in self._looks(key, pressed, stop):
            turns = self._host.turns(key)
            kept = self._reason_to_keep(pressed, live, turns)
            if kept is not None:
                self._end(pressed, kept.code, kept.message)
                return None
            self._note_passed_on(pressed, turns)
            over_for = main_turn_over_for(live, turns)
            settled = _is_settled(over_for)
            with self._lock:
                before = pressed.progress
                if before.state not in CANCELLABLE or stop.is_set() or self._stopping.is_set():
                    return None
                if settled and then is not None:
                    pressed.progress = replace(before, state=then)
                elif over_for is None:
                    pressed.progress = replace(before, state="ending_turn")
                changed = pressed.progress != before
            if changed:
                self._changed()
            if settled:
                return live
        return None

    def _reason_to_keep(
        self, pressed: _Pressed, live: LiveSession, turns: Sequence[Turn]
    ) -> StopReason | None:
        """Why the conversation stays, though the Note is saved; None if it may be cleared once the
        main turn is over.
        """
        name = pressed.agent
        asked = pressed.asked
        if needs_input(live):
            return StopReason(
                "needs_input",
                f"{_KEPT}, as {name} needs your input. See to it in the Terminal, then press "
                "again.",
            )
        later = None if asked is None else turn_log.after(asked, turns)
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

    def _note_passed_on(self, pressed: _Pressed, turns: Sequence[Turn]) -> bool:
        """Note what came in after the handoff prompt. Returns whether the log still goes back that
        far: if not, what was noted before stays.
        """
        assert pressed.asked is not None  # or there is no Note
        found = turn_log.passed_on(
            pressed.asked, pressed.written, turns, pressed.support.is_background_report
        )
        if found is not None:
            pressed.passed_on = found
        return found is not None

    def _clear(self, key: str, pressed: _Pressed, before: LiveSession, stop: Event) -> bool:
        """Type the clear command, and wait for the new conversation. Returns whether it came."""
        try:
            self._host.type_prompt(
                pressed.task_id, pressed.support.clear_command, pressed.support.stash_keys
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

    def _send(
        self, key: str, pressed: _Pressed, starting: str, stop: Event, again: bool = False
    ) -> None:
        """Type the prompt with the Note once the Agent takes one, and wait until it reports it as
        sent. `starting` is what comes before the Note, and `again` whether you asked for this
        after a failure: then a prompt of your own that came first is all there is to send.
        """
        if not self._may_send(key, pressed, stop, again):
            return
        prompt = fresh_prompt(starting, pressed.note, pressed.passed_on, pressed.all_known)
        # As it will be typed, so that it is told when the Agent reports it.
        pressed.fresh = typeable(prompt)
        try:
            self._host.type_prompt(pressed.task_id, pressed.fresh, pressed.support.stash_keys)
        except SessionHostError as error:
            if self._is_gone(key):
                self._ended(key, pressed)
            else:
                self._not_sent(pressed, "prompt_not_typed", f"{_UNSENT}. {error}")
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
                pressed,
                "not_confirmed",
                f"{_UNSENT}, or {pressed.agent} didn't report it. Look in the Terminal before "
                "you send it again.",
            )

    def _may_send(self, key: str, pressed: _Pressed, stop: Event, again: bool) -> bool:
        """Wait until the main turn in the fresh conversation has been over for a moment, however
        long it takes. Returns whether the Note is to be typed then.
        """
        for live in self._looks(key, pressed, stop):
            if needs_input(live):
                self._not_sent(
                    pressed,
                    "needs_input",
                    f"{_UNSENT}, as {pressed.agent} needs your input. See to it in the Terminal, "
                    "then send the Note.",
                )
                return False
            turns: Sequence[Turn] = ()
            try:
                turns = self._host.turns(key)
            except Exception:  # there is no way back, so the fresh conversation is told
                logger.exception(
                    "Could not read what came in before the clear in the Session of %s",
                    task_numbers.log_name(self._engine, pressed.task_id),
                )
            if again:
                with self._lock:
                    settled = self._settle(key, pressed, turns)
                if settled:
                    self._changed()
                    return False
            if _is_settled(main_turn_over_for(live, turns)):
                # What came in while the clear was typed had its turn before it, and a prompt
                # queued behind the clear has its own by now, so the log holds it all.
                if self._note_passed_on(pressed, turns):
                    pressed.all_known = True
                return True
        return False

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

    def _not_sent(self, pressed: _Pressed, code: StopCode, message: str) -> None:
        with self._lock:
            pressed.unsent_at = datetime.now(UTC)
            pressed.progress = Progress(
                "note_not_sent", StopReason(code, message), pressed.progress.note_id
            )
        self._changed()


# What the reasons open with, before the clear and after it.
_KEPT = "The Continuation Note is saved, but the conversation was not cleared"
_UNSENT = "The conversation was cleared, but the Continuation Note wasn't sent"


def _is_followed(progress: Progress) -> bool:
    """Whether the Session watch has something to look for: the handoff, or a prompt after a Note
    that wasn't sent.
    """
    if progress.state == "writing_handoff":
        return progress.note_id is None  # once saved, a thread of its own goes on
    return progress.state == "note_not_sent"


def _is_settled(over_for: timedelta | None) -> bool:
    """Whether the main turn has been over long enough to type."""
    return over_for is not None and over_for >= timedelta(seconds=SETTLE_SECONDS)


def _is_of_turn_before(asked: Turn, since: Sequence[Turn]) -> bool:
    """Whether the reply logged with the handoff prompt may be to the turn it was typed into: that
    is where the log has it until the handoff's own reply comes.
    """
    before = [turn for turn in since if turn.sent_at < asked.sent_at]
    return bool(before) and before[-1].reply is None


def _own_prompt(pressed: _Pressed, turns: Sequence[Turn]) -> bool:
    return turn_log.has_own_prompt(turns, pressed.support.is_background_report)


def _is_delivered(pressed: _Pressed, turns: Sequence[Turn]) -> bool:
    """Whether the prompt with the Note has been sent in the fresh conversation."""
    return pressed.fresh != "" and any(
        pressed.support.is_same_prompt(pressed.fresh, turn.prompt)
        for turn in pressed.since_clear(turns)
    )


def _nothing_to_send(task_id: int) -> RuleViolation:
    return RuleViolation(
        "nothing_to_send",
        "There is no Continuation Note waiting to be sent in this Session.",
        task_id=task_id,
    )


def _stopped(code: StopCode, message: str, note_id: int | None = None) -> Progress:
    return Progress("stopped", StopReason(code, message), note_id)
