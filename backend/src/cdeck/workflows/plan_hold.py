"""The optional hold on Agent steps while a Plan limit is high (ADR-0017). It reads what cdeck
already knows of the limits and never runs anything to find out, which would spend the Plan.
Each Agent has Plan limits of its own (ADR-0030), so a step is held only by the readings of the
Agent that would run it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session, col, select

from cdeck.agents.registry import CLAUDE_CODE
from cdeck.board.models import Task
from cdeck.session_errors import SessionHostError
from cdeck.session_host import SessionHost
from cdeck.workflows.models import Attempt

WINDOWS = ("five_hour", "seven_day")
# A step's final reading that is older than this counts as unknown, which never holds (ADR-0019).
# A reading whose window has reset since is unknown at any age.
MAX_STEP_READING_AGE = timedelta(minutes=30)


@dataclass(frozen=True)
class Reading:
    window: str  # "five_hour" or "seven_day"
    percent: float
    resets_at: datetime  # UTC


def current_readings(
    db: Session,
    host: SessionHost | None,
    agent: str = CLAUDE_CODE,
    now: datetime | None = None,
) -> list[Reading]:
    """What is known of each of the Agent's Plan limits now: the highest reading a live Session of
    that Agent reported, else the final reading of its last Agent step. A window nothing is known
    of is left out.
    """
    now = now or datetime.now(UTC)
    from_sessions = _from_sessions(db, host, agent, now)
    from_step: dict[str, Reading] | None = None
    found = []
    for window in WINDOWS:
        reading = from_sessions.get(window)
        if reading is None:
            if from_step is None:
                from_step = _from_last_step(db, agent, now)
            reading = from_step.get(window)
        if reading is not None:
            found.append(reading)
    return found


def holding(readings: list[Reading], threshold: int) -> Reading | None:
    """The reading that holds a step, if any is at or above the threshold: the one that resets
    last, since the step waits for every limit to fall.
    """
    over = [r for r in readings if r.percent >= threshold]
    return max(over, key=lambda r: r.resets_at) if over else None


def _from_sessions(
    db: Session, host: SessionHost | None, agent: str, now: datetime
) -> dict[str, Reading]:
    if host is None:
        return {}
    try:
        sessions = host.live_sessions()
    except SessionHostError:
        return {}
    ids = [live.task_id for live in sessions if live.usage is not None]
    agents_of = {
        task.id: task.agent for task in db.exec(select(Task).where(col(Task.id).in_(ids))).all()
    }
    best: dict[str, Reading] = {}
    for live in sessions:
        usage = live.usage
        if usage is None or agents_of.get(live.task_id) != agent:
            continue
        for window in WINDOWS:
            use = getattr(usage, window)
            if use is None or use.resets_at <= now:
                continue
            reading = Reading(window, float(use.used_percentage), use.resets_at)
            if window not in best or reading.percent > best[window].percent:
                best[window] = reading
    return best


def _from_last_step(db: Session, agent: str, now: datetime) -> dict[str, Reading]:
    attempt = db.exec(
        select(Attempt)
        .where(
            Attempt.agent == agent,
            col(Attempt.plan_limits).is_not(None),
            col(Attempt.finished_at).is_not(None),
        )
        .order_by(col(Attempt.finished_at).desc())
    ).first()
    if attempt is None or attempt.finished_at is None or not attempt.plan_limits:
        return {}
    finished = attempt.finished_at
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=UTC)
    if now - finished > MAX_STEP_READING_AGE:
        return {}
    end = attempt.plan_limits.get("end") or {}
    found = {}
    for window in WINDOWS:
        reading = _step_reading(window, end.get(window), now)
        if reading is not None:
            found[window] = reading
    return found


def _step_reading(window: str, given: Any, now: datetime) -> Reading | None:
    if not isinstance(given, dict):
        return None
    utilization, resets = given.get("utilization"), given.get("resets_at")
    if not isinstance(utilization, int | float) or isinstance(utilization, bool):
        return None
    if not isinstance(resets, str):
        return None
    try:
        resets_at = datetime.fromisoformat(resets)
    except ValueError:
        return None
    if resets_at.tzinfo is None:
        resets_at = resets_at.replace(tzinfo=UTC)
    if resets_at <= now:
        return None
    # The Agent's stream gives a fraction, a Session's status line a percent.
    percent = utilization * 100 if utilization <= 1 else utilization
    return Reading(window, float(percent), resets_at)
