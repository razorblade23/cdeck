"""Claims: a Session's hold on a Task, so that no other Session takes it up (ADR-0036).

A Claim is a row for the Task, unique, naming the Task the claiming Session runs on and that
Session's own key. It counts only while that Task's live Session has that key. So it lapses by
itself when the Session ends in any way, a crash or cdeck being off included, and a later Session
on the same Task, with another key, does not inherit it. The rows left behind are cleaned up when
convenient, and nothing relies on that.

When the Session host cannot be asked which Sessions are live, every Claim is held.
Claims keep Sessions apart, not the subagents of one Session: those count as that Session.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, col, delete, or_, select

from cdeck.board import intake, task_numbers
from cdeck.board.authors import Author
from cdeck.board.errors import Forbidden, RuleViolation, UpstreamFailure
from cdeck.board.models import Task, utcnow
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.session_host import SessionHost, SessionHostError
from cdeck.session_host import keys_of as keys_of_sessions


class TaskClaim(SQLModel, table=True):
    """The Session of `holder_task_id` with `session_key` holds `task_id`. One row for each Task."""

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id", unique=True)
    holder_task_id: int = Field(index=True)  # the Task the Session runs on; may be gone
    session_key: str
    created_at: datetime = Field(default_factory=utcnow)


@dataclass(frozen=True)
class Claim:
    """A Claim that counts: held by the live Session on `holder_task_id`."""

    task_id: int
    holder_task_id: int
    holder_title: str | None  # None if the holder's Task is gone
    holder_task_number: int | None  # None if the holder's Task is gone


def _counts(row: TaskClaim, keys: dict[int, str] | None) -> bool:
    """Whether the row is still a Claim, given each live Session's key; None for not known."""
    return keys is None or keys.get(row.holder_task_id) == row.session_key


def keys_of(host: SessionHost) -> dict[int, str] | None:
    """The key of each live Session, by Task; None if the host can't say."""
    try:
        return keys_of_sessions(host.live_sessions())
    except SessionHostError:
        return None


def read_claims(
    db: Session,
    task_ids: Collection[int],
    keys: dict[int, str] | None,
) -> dict[int, Claim]:
    """The Claims that count on these Tasks, by Task id. `keys` is each live Session's key by Task
    id, or None when the Sessions could not be queried, which holds every Claim.
    """
    if not task_ids:
        return {}
    rows = [
        row
        for row in db.exec(select(TaskClaim).where(col(TaskClaim.task_id).in_(set(task_ids))))
        if _counts(row, keys)
    ]
    holders = {r.holder_task_id for r in rows}
    named = {
        task_id: (title, number)
        for task_id, title, number in db.exec(
            select(Task.id, Task.title, Task.number).where(col(Task.id).in_(holders))
        ).all()
    }
    return {
        row.task_id: Claim(
            row.task_id, row.holder_task_id, *named.get(row.holder_task_id, (None, None))
        )
        for row in rows
    }


def claimed_task_ids(db: Session, keys: dict[int, str] | None) -> set[int]:
    """The ids of every Task with a Claim that counts."""
    return {row.task_id for row in db.exec(select(TaskClaim)) if _counts(row, keys)}


def describe(claim: Claim) -> str:
    title = f" {claim.holder_title}" if claim.holder_title else ""
    holder = task_numbers.name(claim.holder_task_number) + title
    return f"the Session on {holder}"


def _refusal(db: Session, claim: Claim, unknown: bool) -> RuleViolation:
    note = " The Sessions could not be queried, so it is taken to still hold it." if unknown else ""
    return RuleViolation(
        "task_claimed",
        f"{task_numbers.name_of(db, claim.task_id)} is Claimed by {describe(claim)}.{note}",
        holding_task_id=claim.holder_task_id,
    )


def claim_task(
    session: Session, host: SessionHost, task_id: int, caller_session: int | None
) -> None:
    """Claim the Task for the Session the request comes from, and commit. Claiming again from the
    same Session is fine. Refused from outside a Session, from one that is not live, for a Task
    with a live Session of its own (its own Session may), and where another Session holds it.
    """
    if caller_session is None:
        raise RuleViolation(
            "claim_outside_session",
            "A Claim belongs to a Session, and this does not run in one. "
            "Run `cdeck task claim` from an Agent's Session.",
        )
    lock_out_other_changes(session)  # two Claims at once must not both be made
    task = get_task(session, task_id)
    ensure_not_archived(get_project(session, task.project_id))
    intake.refuse_in_intake(session, task)
    try:
        live = {s.task_id: s for s in host.live_sessions()}
    except SessionHostError as error:
        raise UpstreamFailure(
            "sessions_unreadable",
            "Could not check that your Session is live, so "
            f"T-{task.number} was not Claimed: {error}",
        ) from error
    own = live.get(caller_session)
    if own is None:
        raise RuleViolation(
            "claim_session_not_live",
            f"{task_numbers.name_of(session, caller_session)} has no live Session, so it can't "
            f"Claim T-{task.number}.",
        )
    if own.key is None:
        raise RuleViolation(
            "claim_session_no_key",
            f"The Session on {task_numbers.name_of(session, caller_session)} has no key to "
            "Claim by. Start a new one.",
        )
    if task.column == "done":
        raise RuleViolation(
            "claim_done", f"T-{task.number} is in Done, so there is nothing to Claim."
        )
    if task_id in live and task_id != caller_session:
        raise RuleViolation(
            "task_has_session",
            f"T-{task.number} has a Session of its own, which is live, so the Session on "
            f"{task_numbers.name_of(session, caller_session)} cannot Claim it.",
        )
    keys = keys_of_sessions(live.values())
    _drop_lapsed(session, keys)
    held = session.exec(select(TaskClaim).where(col(TaskClaim.task_id) == task_id)).first()
    if held is not None:
        if (held.holder_task_id, held.session_key) == (caller_session, own.key):
            return
        raise _refusal(session, read_claims(session, [task_id], keys)[task_id], unknown=False)
    session.add(TaskClaim(task_id=task_id, holder_task_id=caller_session, session_key=own.key))
    try:
        session.commit()
    except IntegrityError:  # another request got in first: the unique row decides
        session.rollback()
        winner = read_claims(session, [task_id], keys).get(task_id)
        if winner is None:
            raise
        raise _refusal(session, winner, unknown=False) from None


def release_task(
    session: Session,
    host: SessionHost,
    task_id: int,
    *,
    author: Author,
    caller_session: int | None,
) -> None:
    """Let go of the Task's Claim, and commit. You may release any; an Agent only its own
    Session's. A Task without one is left alone.
    """
    lock_out_other_changes(session)
    task = get_task(session, task_id)
    row = session.exec(select(TaskClaim).where(col(TaskClaim.task_id) == task_id)).first()
    if row is None:
        return
    if author is Author.AGENT and row.holder_task_id != caller_session:
        keys = keys_of(host)
        claim = read_claims(session, [task_id], keys).get(task_id)
        if claim is not None:
            raise Forbidden(
                "agent_forbidden",
                f"An Agent may release only its own Session's Claim; T-{task.number} is Claimed by "
                f"{describe(claim)}.",
            )
    session.delete(row)
    session.commit()


def refuse_other_holder(
    session: Session,
    keys: dict[int, str] | None,
    task_id: int,
    *,
    author: Author,
    caller_session: int | None,
) -> None:
    """Refuse an Agent a change to a Task that another Session has Claimed, naming the holder.
    You may always; so may the Session that holds it.
    """
    if author is not Author.AGENT:
        return
    claim = read_claims(session, [task_id], keys).get(task_id)
    if claim is not None and claim.holder_task_id != caller_session:
        raise _refusal(session, claim, unknown=keys is None)


def end_for(session: Session, task_ids: Iterable[int]) -> None:
    """End the Claims on these Tasks, as they are finished or deleted, without committing."""
    session.exec(delete(TaskClaim).where(col(TaskClaim.task_id).in_(list(task_ids))))


def delete_for(session: Session, task_id: int) -> None:
    """Drop the Claim on a deleted Task and the Claims its Session held, without committing."""
    session.exec(
        delete(TaskClaim).where(
            or_(col(TaskClaim.task_id) == task_id, col(TaskClaim.holder_task_id) == task_id)
        )
    )


def _drop_lapsed(session: Session, keys: dict[int, str]) -> None:
    """Delete the rows that no longer count, given the keys of the live Sessions."""
    for row in session.exec(select(TaskClaim)):
        if not _counts(row, keys):
            session.delete(row)
    session.flush()
