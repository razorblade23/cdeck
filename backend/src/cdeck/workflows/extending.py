"""Extending a running Agent step's Time limit (ADR-0044), and the Notification near it.

cdeck writes the new limit to `time-limit.json` in the Attempt's directory, which its supervisor
re-reads as it runs, and stores it as the Attempt's `limits.minutes`, which the Run page, the
Evidence and a Retry read. Once per Attempt, cdeck notifies you when the step comes near its
limit: `time-limit-notified` in the directory says that it has, and an extension that takes the
step out of that range removes it, so that it may notify again.
"""

import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path

from cdeck.workflows import records
from cdeck.workflows.models import Attempt, Run, Step

LIMIT_FILE = "time-limit.json"
NOTIFIED_FILE = "time-limit-notified"
MAX_MINUTES = 240  # the most one extension adds


def takes_extensions(directory: Path) -> bool:
    """Whether the Attempt's supervisor says in `status.json` that it re-reads its time limit. One
    of an earlier version doesn't.
    """
    status = records.read_json(directory, "status.json")
    return bool(status and status.get("extending") is True)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def minutes_used(attempt: Attempt, now: datetime | None = None) -> float:
    """How long the Attempt has run, in minutes, as the database's start counts it."""
    now = now or datetime.now(UTC)
    return max(0.0, (now - _aware(attempt.started_at)).total_seconds() / 60)


def time_limit(attempt: Attempt) -> float | None:
    """The Attempt's time limit in minutes, or None where it has none."""
    minutes = (attempt.limits or {}).get("minutes")
    return minutes if isinstance(minutes, int | float) and minutes > 0 else None


def near_limit(used: float, limit: float) -> bool:
    """Whether a step is near its time limit: ten minutes or less left, or for a limit under 50
    minutes, a fifth of it or less. The Run page and the Desk use the same rule.
    """
    return limit - used <= min(10.0, limit / 5)


def refusal(
    run: Run,
    step: Step | None,
    attempt: Attempt | None,
    attempt_id: int | None = None,
    now: datetime | None = None,
) -> tuple[str, str] | None:
    """The reason and message with which more time is refused, or None where the Attempt may be
    given it: it runs, in an Agent step of a Run that runs, with a time limit it has not reached,
    its supervisor re-reads that limit, and it has not been told to stop. With an `attempt_id`, it
    must be that of this Attempt, the one the sender saw.
    """
    if (
        attempt is None
        or step is None
        or step.type != "agent"
        or run.state != "running"
        or step.state != "running"
        or attempt.state != "running"
        or attempt.verification is not None  # its Agent has ended
    ):
        return (
            "not_extendable",
            "The step has ended, so it can't be given more time. Retry it if it failed.",
        )
    if attempt_id is not None and attempt.id != attempt_id:
        return (
            "attempt_superseded",
            "That Attempt is no longer the one running. Look at the step running now.",
        )
    limit = time_limit(attempt)
    if limit is None:
        return "no_time_limit", "This step has no time limit to extend."
    directory = Path(attempt.directory)
    if (directory / "cancel").exists():
        return "step_stopping", "The step is being cancelled, so it can't be given more time."
    if not takes_extensions(directory):
        return (
            "extending_unsupported",
            "This step was started by an earlier cdeck, which can't give it more time. "
            "Retry it with a higher time limit if it runs out.",
        )
    if minutes_used(attempt, now) >= limit:
        return (
            "time_limit_reached",
            "The step reached its time limit and is stopping. Retry it with more time.",
        )
    return None


def write_limit(directory: Path, minutes: float) -> None:
    """Hand the supervisor the step's new time limit, as a file it finds whole or not at all."""
    path = directory / LIMIT_FILE
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(json.dumps({"minutes": minutes}), encoding="utf-8")
    os.replace(temporary, path)


def extended(attempt: Attempt, minutes: int, now: datetime | None = None) -> float:
    """Raise the Attempt's time limit by `minutes`, for its supervisor and in its record, and arm
    the near-limit Notification again if the step is no longer near. The caller has checked
    `refusal` under the write lock and commits. Returns the new limit.
    """
    limit = time_limit(attempt)
    assert limit is not None
    total = limit + minutes
    directory = Path(attempt.directory)
    write_limit(directory, total)
    attempt.limits = {**attempt.limits, "minutes": total}  # a new dict, so the change is seen
    if not near_limit(minutes_used(attempt, now), total):
        (directory / NOTIFIED_FILE).unlink(missing_ok=True)
    return total


def near_limit_text(attempt: Attempt, step_key: str, now: datetime | None = None) -> str | None:
    """What to notify about the running Attempt, if it has come near its time limit and has not
    been notified of it yet, and marks it notified. None otherwise.
    """
    limit = time_limit(attempt)
    if limit is None or attempt.state != "running":
        return None
    used = minutes_used(attempt, now)
    if used >= limit or not near_limit(used, limit):
        return None
    marker = Path(attempt.directory) / NOTIFIED_FILE
    if marker.exists() or (Path(attempt.directory) / "cancel").exists():
        return None
    try:
        marker.touch()
    except OSError:
        return None
    left = max(1, math.ceil(limit - used))
    return f"{left} min of {_minutes(limit)} min left on {step_key}"


def _minutes(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"
