"""The rules for Sessions of Claude Code on Tasks (not to be confused with database sessions).

Which Sessions are live is asked of the Session host every time; the database holds no flag.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from threading import Lock
from typing import Any
from uuid import uuid4

from sqlmodel import Session, col, select

from cdeck.board import now_holds
from cdeck.board.errors import NotFound, RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import (
    end_session,
    end_session_storing_conversation,
    holder_data,
    read_reported_conversations,
    session_holders,
    store_conversations,
)
from cdeck.board.tasks import get_task, move_into_now
from cdeck.db import lock_out_other_changes
from cdeck.session_host import (
    Attachment,
    Conversation,
    LiveSession,
    NewConversation,
    ReportedState,
    ResumedConversation,
    SessionHost,
    SessionHostError,
    SessionState,
)

logger = logging.getLogger(__name__)


def state_fields(reported: ReportedState | None) -> dict[str, Any]:
    """The fields in which a response shows a Session state; both None where there is none."""
    return {
        "session_state": None if reported is None else reported.state,
        "session_state_since": None if reported is None else reported.since,
    }


@dataclass(frozen=True)
class SessionStates:
    """Which Tasks have a live Session, and what each reports, as the Session host last said."""

    host: SessionHost
    live_task_ids: frozenset[int]  # empty when `error` is set
    error: str | None = None  # why the Sessions could not be queried
    # The Session state of each live Session that has reported one, by Task id.
    reported: Mapping[int, ReportedState] = field(default_factory=dict)

    def has_session(self, task_id: int) -> bool | None:
        """Whether the Task has a live Session; None if that could not be found out."""
        return None if self.error is not None else task_id in self.live_task_ids

    def attach_command(self, task_id: int) -> str | None:
        return self.host.attach_command(task_id) if self.has_session(task_id) else None


def read_states(host: SessionHost) -> SessionStates:
    """Ask the host which Sessions are live. Never raises for a host that can't tell, so that
    planning keeps working without it.
    """
    try:
        live = host.live_sessions()
    except SessionHostError as error:
        return SessionStates(host, frozenset(), str(error))
    reported = {s.task_id: s.reported for s in live if s.reported is not None}
    return SessionStates(host, frozenset(s.task_id for s in live), reported=reported)


@dataclass(frozen=True)
class ListedSession:
    """A live Session with the Task it works on and that Task's Project."""

    task_id: int
    task_title: str
    project_id: int
    project_name: str
    started_at: datetime
    attach_command: str
    session_state: SessionState | None
    session_state_since: datetime | None


def _sessions_unreadable(undone: str, why: str) -> UpstreamFailure:
    """The refusal of a request that needs the Sessions, which the host couldn't tell. `undone`
    says what that kept from being done.
    """
    return UpstreamFailure("sessions_unreadable", f"Could not {undone}: {why}")


# The order in which Sessions are listed by their Session state. Those with none come last.
_LISTING_ORDER: tuple[SessionState, ...] = ("needs_input", "ready", "working")


def _listing_rank(live: LiveSession) -> tuple[int, datetime]:
    """Where a live Session comes in the listing: by its Session state, then by how long it has
    been in that state, or, with none, by how long it has run.
    """
    if live.reported is None:
        return len(_LISTING_ORDER), live.started_at
    return _LISTING_ORDER.index(live.reported.state), live.reported.since


def list_live(db: Session, host: SessionHost) -> list[ListedSession]:
    """The live Sessions of all Projects: those in Needs input first, then Ready, then Working,
    then those that have reported nothing. Within each, the one longest in its state comes first,
    and of those that have reported nothing the one that started earliest.

    One the host reports for a Task that doesn't exist is not cdeck's, and is left out.
    """
    try:
        live = {s.task_id: s for s in host.live_sessions()}
    except SessionHostError as error:
        raise _sessions_unreadable("list the Sessions", str(error)) from error
    query = select(Task, Project).join(Project).where(col(Task.id).in_(live))
    found = sorted(
        db.exec(query).all(), key=lambda row: (_listing_rank(live[row[0].id]), row[0].id)
    )
    return [
        ListedSession(
            task_id=task.id,
            task_title=task.title,
            project_id=project.id,
            project_name=project.name,
            started_at=live[task.id].started_at,
            attach_command=host.attach_command(task.id),
            **state_fields(live[task.id].reported),
        )
        for task, project in found
    ]


def stop_session(db: Session, host: SessionHost, task_id: int) -> Task:
    """Stop: end a Task's Session, if it still has one, having stored the conversation Resume is
    to continue. The board is not changed.
    """
    lock_out_other_changes(db)  # no newer conversation is stored while this one is
    get_task(db, task_id)  # refuses a Task that doesn't exist
    end_session_storing_conversation(db, host, task_id)
    db.commit()
    return get_task(db, task_id)


def attach_viewer(
    db: Session, host: SessionHost, task_id: int, columns: int, rows: int
) -> Attachment:
    """Join a viewer to a Task's live Session, refusing a Task that has none."""
    get_task(db, task_id)
    states = read_states(host)
    if states.error is not None:
        raise _sessions_unreadable("check for the Session", states.error)
    if not states.has_session(task_id):
        raise RuleViolation("no_session", "This Task has no live Session.", task_id=task_id)
    try:
        return host.attach(task_id, columns, rows)
    except SessionHostError as error:
        raise UpstreamFailure("attach_failed", f"Could not open the Terminal: {error}") from error


def _launch_failed(why: str, output: str | None = None) -> RuleViolation:
    """`output` is what Claude Code printed, if it exited as soon as it started."""
    return RuleViolation(
        "launch_failed", f"Could not start a Session: {why}", detail=why, output=output
    )


def starting_prompt(task: Task) -> str:
    """What Claude is first told about a Task.

    It opens with fixed text, so a title is never read as a `claude` flag or subcommand.
    """
    parts = [f"Task: {task.title}"]
    if task.issue_number is not None:
        parts.append(f"GitHub Issue #{task.issue_number}: {task.issue_url}")
    if task.body:
        parts.append(task.body)
    return "\n\n".join(parts)


def _sessions_to_stop(
    db: Session, states: SessionStates, task: Task, project: Project, stop_other_session: bool
) -> list[int]:
    """The ids of the Tasks whose Sessions must be stopped before the Task can have one.

    Refuses a second Session for the Task, and one for its Project unless `stop_other_session`
    says to stop the one it has.
    """
    if states.has_session(task.id):
        raise RuleViolation(
            "task_has_session",
            "This Task already has a Session.",
            task_id=task.id,
            attach_command=states.attach_command(task.id),
        )
    holders = session_holders(db, project.id, states.live_task_ids)
    if holders and not stop_other_session:
        holder = holders[0]
        raise RuleViolation(
            "project_busy",
            f"Project {project.name!r} already has a Session, on the Task {holder.title!r}.",
            **holder_data(holder),
        )
    return [holder.id for holder in holders]


_turns: dict[int, Lock] = {}


def _turn_to_open(project_id: int) -> Lock:
    """The lock that makes Starts and Resumes in one Project take turns, from the checks to the move
    into Now, so that each sees the Session the one before it got.
    """
    return _turns.setdefault(project_id, Lock())


def _openable_task(db: Session, task_id: int) -> tuple[Task, Project]:
    """A Task and its Project, refusing one the board lets no Session be opened for."""
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    ensure_not_archived(project)
    if task.column == "done":
        raise RuleViolation(
            "task_done", "Move the Task out of Done to open a Session for it.", task_id=task_id
        )
    return task, project


def _ensure_same_task(task: Task, identity: tuple[int, datetime]) -> None:
    """Refuse a Task that has the id of the one asked for only because that one was deleted."""
    if (task.project_id, task.created_at) != identity:
        raise NotFound("task_not_found", f"Task {task.id} was deleted.")


@dataclass(frozen=True)
class OpenOptions:
    """What the user chose for opening a Session, should the board or the Project be full."""

    swap_out_task_id: int | None = None
    swap_destination: str | None = None
    stop_other_session: bool = False  # stop the Session another Task of the Project has


def start_session(
    db: Session, host: SessionHost, task_id: int, options: OpenOptions = OpenOptions()
) -> Task:
    """Start: open a Session with a new conversation for a Task. See `_open_session`."""

    def new_conversation(task: Task) -> Conversation:
        return NewConversation(str(uuid4()), starting_prompt(task))

    return _open_session(db, host, task_id, new_conversation, options)


def resume_session(
    db: Session, host: SessionHost, task_id: int, options: OpenOptions = OpenOptions()
) -> Task:
    """Resume: open a Session that continues a Task's last conversation. See `_open_session`."""
    return _open_session(db, host, task_id, _last_conversation, options)


def _last_conversation(task: Task) -> Conversation:
    """The Task's last conversation, refusing a Task that has had none."""
    if task.conversation_id is None:
        raise RuleViolation(
            "nothing_to_resume",
            "There is nothing to Resume: this Task has no earlier conversation.",
            task_id=task.id,
        )
    return ResumedConversation(task.conversation_id)


def _open_session(
    db: Session,
    host: SessionHost,
    task_id: int,
    choose_conversation: Callable[[Task], Conversation],
    options: OpenOptions,
) -> Task:
    """Open a Session for a Task, moving the Task into Now and storing its conversation's id.

    `choose_conversation` says what the Session is to hold, or refuses the Task.

    With `options.stop_other_session`, a Session that another Task of the Project has is stopped
    first, and stays stopped if the launch then fails. The conversation it reports is read just
    before, under the write lock, and stored once that lock is first given up, whether or not the
    launch succeeds.

    Every check that can refuse comes before anything is stopped or launched, and the request
    changes neither the board nor the Task's own stored id unless the launch succeeds. (The watch
    stores the id of any live Session in which a prompt has been sent, this one included, so a
    conversation sent a prompt during a launch that then fails stays stored.)
    The launch lasts a few seconds, so the database's write lock is held only until the Session is
    listed as live. For the rest of that time the Task's slot in Now, and the Swap, are held, so
    the WIP limit can't refuse the request afterwards. A board change made meanwhile wins: a Task
    that has left its Column stays where it was moved, with its Session, and the request moves and
    swaps nothing. A Task that was deleted, or whose Project was archived, has its new Session
    stopped and the request refused.
    """
    asked_for = get_task(db, task_id)
    project_id = asked_for.project_id
    identity = (project_id, asked_for.created_at)  # a deleted Task's id is given out again
    db.rollback()  # no transaction stays open while waiting for a turn
    with _turn_to_open(project_id):
        states = read_states(host)  # before the write lock, as the host may be slow to answer
        lock_out_other_changes(db)
        # The same Task still, or the turn taken might be another Project's.
        _ensure_same_task(get_task(db, task_id), identity)
        task, project = _openable_task(db, task_id)
        conversation = choose_conversation(task)
        if states.error is not None:
            raise _launch_failed(states.error)
        to_stop = _sessions_to_stop(db, states, task, project, options.stop_other_session)
        working_dir = project.working_dir
        enters_now = task.column != "now"
        # Moved only to find out whether it can be, and rolled back once the Session is open.
        swapped_out = move_into_now(db, task, options.swap_out_task_id, options.swap_destination)
        db.flush()
        # Taken under the same write lock as the checks, so nothing comes between them.
        hold = now_holds.take(task_id, swapped_out) if enters_now else None
        try:
            # Read while the Sessions to be stopped can still tell. Stored only as the lock is
            # given up, since that rolls back the move into Now.
            reported = read_reported_conversations(host) if to_stop else {}
            unstored = {i: reported[i] for i in to_stop if i in reported}
            give_up_lock = partial(_roll_back_and_store, db, unstored)
            try:
                for other_task_id in to_stop:  # first: a Project never has two Sessions
                    end_session(host, other_task_id)
                try:
                    # Whoever takes the write lock next finds the Session live.
                    host.launch(task_id, working_dir, conversation, on_open=give_up_lock)
                except SessionHostError as error:
                    raise _launch_failed(str(error), error.output) from error
            finally:
                give_up_lock()  # in case the Session never opened

            try:
                lock_out_other_changes(db)
                task = get_task(db, task_id)
                _ensure_same_task(task, identity)
                ensure_not_archived(get_project(db, task.project_id))
                # A hold that is gone means the Task was moved meanwhile, and that move wins.
                if hold is not None and now_holds.release(hold):
                    move_into_now(db, task, hold.swap_out_task_id, options.swap_destination)
                task.conversation_id = conversation.id
                db.add(task)
                db.commit()
            except Exception:
                # Under the write lock still, so no other request can be opening a Session.
                _stop_unwanted(host, task_id)
                db.rollback()
                raise
        finally:
            if hold is not None:
                now_holds.release(hold)
    db.refresh(task)
    return task


def _roll_back_and_store(db: Session, unstored: dict[int, str]) -> None:
    """Give up the write lock, undoing what is uncommitted, then store the conversations in a
    transaction of their own. Those stored are taken out of `unstored`.

    Never fails for want of storing them, as it is called in the middle of a launch.
    """
    db.rollback()
    if not unstored:
        return
    try:
        lock_out_other_changes(db)
        store_conversations(db, unstored)
        db.commit()
        unstored.clear()
    except Exception:
        db.rollback()
        logger.exception("Could not store the conversations of the stopped Sessions")


def _stop_unwanted(host: SessionHost, task_id: int) -> None:
    """Stop the Session of a request that failed after the launch, whose own failure is to be
    reported.
    """
    try:
        host.stop(task_id)
    except SessionHostError:
        logger.exception("Could not stop the Session of Task %s after it was refused", task_id)
