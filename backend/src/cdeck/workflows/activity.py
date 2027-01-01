"""Activity lines (ADR-0034): a one-line summary of what a running Agent step is doing, made by a
direct call to a local Backend and kept on the Attempt.

It is not a Step: no Attempt, no Retry and no fallback to Claude. Each look of the Runs offers a
round to every running Agent step, and a round starts only when

- Activity lines are set to a Backend (Settings) that still exists,
- the wait since the step's last round ended has passed: `INTERVAL_SECONDS`, doubled for each
  round in a row that failed, up to `BACKOFF_LIMIT_SECONDS` (`wait_after`),
- a `tool_use` or `text` event has arrived since the last line (else the round is skipped), and
- the Runs say there is room: a free slot under the local cap, and no local Model step Queued.

A round that can't start is skipped, never queued. One that runs holds a slot of the cap, which is
`in_flight`. A round that fails (no answer, the time limit, an answer that is not `{line}`) is
logged, keeps the previous line and makes the next wait longer; nothing else hears of it. A line
that is stored sets the wait back to `INTERVAL_SECONDS`. The answer is limited to
`ANSWER_TOKENS_LIMIT` tokens, with thinking off.
"""

import json
import logging
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from sqlalchemy.orm import load_only
from sqlmodel import Session, col, select

from cdeck.agents.ollama import stepping
from cdeck.board import backends
from cdeck.board.models import utcnow
from cdeck.db import lock_out_other_changes
from cdeck.workflows.models import AGENT_STEP_TYPES, Attempt, Run, Step

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60.0  # the wait after a round ends, before the step's next may start
BACKOFF_LIMIT_SECONDS = 600.0  # the longest wait, however many rounds in a row failed
ANSWER_TOKENS_LIMIT = 100  # `{"line": ...}` of 80 characters, with room to spare
ANSWER_SECONDS = 60.0  # the Backend's time limit for an answer
LINE_LENGTH = 80  # the answer is cut to this
PROMPT_LIMIT = 4000  # characters, however large the Backend's context is
TITLE_LIMIT = 200
RETRY_SECONDS = 5.0  # a round skipped for want of room is looked at again after this
PENDING_LIMIT = 500  # events kept for the prompt, which takes the newest that fit
# The events that count as new activity: a round is skipped without one.
ACTIVITY_KINDS = ("tool_use", "text")
SCHEMA = {
    "type": "object",
    "properties": {"line": {"type": "string"}},
    "required": ["line"],
}
INSTRUCTIONS = (
    "You summarise what a coding agent is doing right now, for a status display. Reply with "
    'JSON {"line": "..."}: one short present-tense line of at most 80 characters, such as '
    '"running tests on the marker helper". No quotes around it, no full stop.'
)


def describe_event(event: dict[str, Any]) -> str | None:
    """One line of the log for an event, as the Run page's log shows it (`describeEvent` of
    `attemptLines.ts`), or None for one that is not shown there or that the prompt leaves out.
    """

    def text(value: Any) -> str:
        return value if isinstance(value, str) else ""

    match event.get("kind"):
        case "text":
            return text(event.get("text")) or None
        case "tool_use":
            return text(event.get("summary")) or None
        case "tool_result":
            return "The tool failed." if event.get("status") == "error" else "The tool finished."
        case "permission_denial":
            return f"Denied: {text(event.get('summary'))}"
    return None


def build_prompt(
    task_title: str,
    step_key: str,
    previous: str | None,
    events: list[dict[str, Any]],
    context_size: int,
) -> str:
    """The prompt: the Task title, the Step key, the previous line and the events since then,
    newest last. The oldest events are cut so that it fits the Backend's context (at about 3
    characters to a token, leaving room for the answer) and `PROMPT_LIMIT`, so that it never fails
    as `prompt_too_long`.
    """
    header = (
        f"{INSTRUCTIONS}\n\nTask: {' '.join(task_title.split())[:TITLE_LIMIT]}\n"
        f"Step: {step_key}\n"
        f"Previous line: {previous or '(none yet)'}\n\nWhat happened since, newest last:\n"
    )
    in_context = (context_size - stepping.ANSWER_TOKENS) * stepping.CHARACTERS_PER_TOKEN
    in_context -= len(json.dumps(SCHEMA))
    room = max(0, min(PROMPT_LIMIT, in_context) - len(header))
    lines = [line for e in events if (line := describe_event(e))]
    kept: list[str] = []
    for line in reversed(lines):
        if len(line) + 1 > room:
            if not kept and room > 1:  # the newest alone is too long: its end is what is kept
                kept.append(line[-(room - 1) :])
            break
        kept.append(line)
        room -= len(line) + 1
    return header + "\n".join(reversed(kept))


def parse_line(content: str) -> str | None:
    """The line out of the Backend's answer, cut to `LINE_LENGTH`; None if it is not `{line}`."""
    try:
        found = json.loads(content)
    except ValueError:
        return None
    line = found.get("line") if isinstance(found, dict) else None
    if not isinstance(line, str):
        return None
    line = " ".join(line.split())[:LINE_LENGTH].rstrip()
    return line or None


def wait_after(failures: int) -> float:
    """The wait after a round ends before the next may start, with `failures` rounds in a row
    failed: 60 s, 2, 4 and 8 minutes, then 10 minutes at most.
    """
    return min(INTERVAL_SECONDS * 2 ** min(failures, 16), BACKOFF_LIMIT_SECONDS)


class _Round:
    """What is known of a running Agent step between rounds, in memory only: after a restart the
    first round may come at once.
    """

    def __init__(self) -> None:
        self.ended_at: float | None = None  # on the clock, when the last round ended
        self.failures = 0  # rounds in a row that stored no line
        self.retry_at: float | None = None  # on the clock: no room was found before then
        self.offset = 0  # bytes of events.jsonl read so far, up to the last whole line
        self.pending: list[dict[str, Any]] = []  # events the last line has not taken in

    def read_new(self, directory: Path) -> None:
        """Read what was added to the Attempt's events since the last read, and no more."""
        try:
            with open(directory / "events.jsonl", "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n") + 1  # a line not yet written whole is left for the next read
        self.offset += end
        for line in data[:end].decode("utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                self.pending.append(event)
        del self.pending[:-PENDING_LIMIT]


class ActivityLines:
    """The rounds of Activity lines. `has_room(db)` is the Runs' say on whether a round may start
    now, and `changed()` tells open pages of a new line.
    """

    def __init__(
        self,
        engine: Any,
        has_room: Callable[[Session], bool],
        changed: Callable[[], object],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._engine = engine
        self._has_room = has_room
        self._changed = changed
        self.clock = clock
        # Guards `_in_flight`, `_threads`, the events a round takes in and when it ended and how
        # many rounds in a row failed, for a moment each: never
        # held over file or database work, and taken only after the database's write lock (the
        # Runs read `in_flight` under it), so the two can't wait on each other.
        self._lock = threading.RLock()
        self._looking = threading.Lock()  # one look at a time
        self._rounds: dict[int, _Round] = {}
        self._in_flight: set[int] = set()  # Attempt ids
        self._threads: list[threading.Thread] = []

    def in_flight(self) -> int:
        """How many rounds are being asked of the Backend: each holds a slot of the local cap."""
        with self._lock:
            return len(self._in_flight)

    def wait(self, timeout: float = 30) -> None:
        """Wait for the rounds that are running to end, for a test."""
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(timeout)

    def look(self) -> None:
        """Start a round for each running Agent step that is due one."""
        with self._looking:
            with Session(self._engine) as db:
                name = backends.get_activity_backend(db)
                backend = next((b for b in backends.list_backends(db) if b.name == name), None)
                if backend is None:
                    return
                running = list(
                    db.exec(
                        select(Attempt, Step, Run)
                        .join(Step, col(Step.id) == col(Attempt.step_id))
                        .join(Run, col(Run.id) == col(Step.run_id))
                        .where(
                            Attempt.state == "running",
                            col(Attempt.verification).is_(None),  # whose Agent still runs
                            col(Step.type).in_(AGENT_STEP_TYPES),
                        )
                        .order_by(col(Attempt.id))
                    )
                )
            self._rounds = {a.id: r for a, _, _ in running if (r := self._rounds.get(a.id))}
            for attempt, step, run in running:
                try:
                    self._offer(backend, attempt, step, run)
                except Exception:  # one Attempt's trouble is not another's
                    logger.exception("Offering an Activity line round for Attempt %s", attempt.id)

    def _offer(self, backend: backends.Backend, attempt: Attempt, step: Step, run: Run) -> None:
        assert attempt.id is not None
        known = self._rounds.setdefault(attempt.id, _Round())
        now = self.clock()
        if attempt.id in self.in_flight_ids():
            return
        with self._lock:
            ended_at, failures = known.ended_at, known.failures
        if ended_at is not None and now - ended_at < wait_after(failures):
            return
        if known.retry_at is not None and now < known.retry_at:
            return
        known.read_new(Path(attempt.directory))
        with self._lock:
            since = list(known.pending)
        if not any(e.get("kind") in ACTIVITY_KINDS for e in since):
            return  # nothing new to say
        if not self._take_slot(attempt.id):
            known.retry_at = now + RETRY_SECONDS  # skipped: not on the next look, a little later
            return
        known.retry_at = None
        try:
            prompt = build_prompt(
                run.task_title, step.key, attempt.activity_line, since, backend.context_size
            )
            thread = threading.Thread(
                target=self._run_round,
                args=(attempt.id, backend, prompt, len(since), known),
                name=f"activity-line-{attempt.id}",
                daemon=True,
            )
            with self._lock:
                self._threads = [t for t in self._threads if t.is_alive()] + [thread]
            thread.start()
        except BaseException:
            with self._lock:
                known.ended_at = now  # not tried again on every look
                self._in_flight.discard(attempt.id)
            raise

    def in_flight_ids(self) -> set[int]:
        with self._lock:
            return set(self._in_flight)

    def _take_slot(self, attempt_id: int) -> bool:
        """Find room and hold it, as one step against the Runs' own admission, which counts the
        rounds in flight under the same write lock.
        """
        with Session(self._engine) as db:
            lock_out_other_changes(db)
            if not self._has_room(db):
                return False
            with self._lock:
                self._in_flight.add(attempt_id)
            return True  # the lock is let go as the session closes

    def _run_round(
        self, attempt_id: int, backend: backends.Backend, prompt: str, taken: int, known: _Round
    ) -> None:
        failed: bool | None = True  # None: a line dropped by `_store`, which is no failure
        try:
            line = self._ask(backend, prompt)
            if line is not None:
                if self._store(attempt_id, backend.name, line):
                    failed = False
                    with self._lock:
                        del known.pending[:taken]
                    self._changed()
                else:
                    failed = None
        except Exception:
            logger.exception("Making the Activity line of Attempt %s", attempt_id)
        finally:
            with self._lock:
                known.ended_at = self.clock()
                if failed is not None:
                    known.failures = known.failures + 1 if failed else 0
                self._in_flight.discard(attempt_id)

    @staticmethod
    def _ask(backend: backends.Backend, prompt: str) -> str | None:
        answer = stepping.ask(
            {
                "address": backend.address,
                "model": backend.model,
                "context_size": backend.context_size,
                "prompt": prompt,
                "schema": SCHEMA,
                "answer_seconds": ANSWER_SECONDS,
                "answer_tokens": ANSWER_TOKENS_LIMIT,
                "think": False,
            }
        )
        if answer.get("type") != "answer":
            logger.warning("No Activity line from %s: %s", backend.name, answer.get("message"))
            return None
        line = parse_line(answer["content"])
        if line is None:
            logger.warning("No Activity line from %s: the answer is not {line}.", backend.name)
        return line

    def _store(self, attempt_id: int, backend_name: str, line: str) -> bool:
        """Keep the line on the Attempt if it still runs and the setting still names the Backend."""
        with Session(self._engine) as db:
            lock_out_other_changes(db)
            attempt = db.get(Attempt, attempt_id)
            if (
                attempt is None
                or attempt.state != "running"
                or attempt.verification is not None
                or backends.get_activity_backend(db) != backend_name
            ):
                return False
            attempt.activity_line = line
            attempt.activity_at = utcnow()
            db.add(attempt)
            db.commit()
        return True


def shown(attempt: Attempt, on: bool) -> tuple[str | None, str | None]:
    """The Attempt's Activity line and when it was made (UTC text), as the pages show them: only
    while it runs, and only while Activity lines are on.
    """
    if not on or attempt.state != "running" or not attempt.activity_line:
        return None, None
    return attempt.activity_line, attempt.activity_at.isoformat() if attempt.activity_at else None


def running_line(db: Session, run_ids: Iterable[int]) -> tuple[str | None, str | None, int | None]:
    """The newest Activity line among the running Agent steps of the Runs, as `shown` has it, and
    the Run it is of.
    """
    found = db.exec(
        select(Attempt, Step.run_id)
        .options(load_only(Attempt.state, Attempt.activity_line, Attempt.activity_at))
        .join(Step, col(Step.id) == col(Attempt.step_id))
        .where(
            col(Step.run_id).in_(list(run_ids)),
            col(Step.type).in_(AGENT_STEP_TYPES),
            Attempt.state == "running",
            col(Attempt.activity_line).is_not(None),
        )
        .order_by(col(Attempt.activity_at).desc(), col(Attempt.id).desc())
    ).first()
    if found is None:
        return None, None, None
    attempt, run_id = found
    line, at = shown(attempt, backends.get_activity_backend(db) is not None)
    return line, at, run_id if line else None
