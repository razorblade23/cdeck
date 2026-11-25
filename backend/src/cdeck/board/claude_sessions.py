"""The rules for Sessions of Claude Code on Tasks (not to be confused with database sessions).

Which Sessions are live is asked of the Session host every time; the database holds no flag.
"""

import logging
from dataclasses import dataclass
from threading import Lock

from sqlmodel import Session, col, select

from cdeck.board.errors import NotFound, RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.tasks import get_task, move_into_now
from cdeck.db import lock_out_other_changes
from cdeck.session_host import SessionHost, SessionHostError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionStates:
    """Which Tasks have a live Session, as the Session host last said."""

    host: SessionHost
    live_task_ids: frozenset[int]  # empty when `error` is set
    error: str | None = None  # why the Sessions could not be queried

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
    return SessionStates(host, frozenset(s.task_id for s in live))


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


def _ensure_free(db: Session, states: SessionStates, task: Task, project: Project) -> None:
    """Refuse a second Session for the Task, or for its Project."""
    if states.has_session(task.id):
        raise RuleViolation(
            "task_has_session",
            "This Task already has a Session.",
            task_id=task.id,
            attach_command=states.attach_command(task.id),
        )
    query = select(Task).where(
        Task.project_id == project.id, col(Task.id).in_(states.live_task_ids)
    )
    holder = db.exec(query.order_by(col(Task.id))).first()
    if holder is not None:
        raise RuleViolation(
            "project_busy",
            f"Project {project.name!r} already has a Session, on the Task {holder.title!r}.",
            project_id=project.id,
            holding_task_id=holder.id,
            holding_task_title=holder.title,
        )


_turns: dict[int, Lock] = {}


def _turn_to_start(project_id: int) -> Lock:
    """The lock that makes Starts in one Project take turns, from the checks to the move into
    Now, so that each sees the Session the one before it got.
    """
    return _turns.setdefault(project_id, Lock())


def _startable_task(db: Session, task_id: int) -> tuple[Task, Project]:
    """A Task and its Project, refusing one the board doesn't let be started."""
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    ensure_not_archived(project)
    if task.column == "done":
        raise RuleViolation(
            "task_done", "Move the Task out of Done before starting it.", task_id=task_id
        )
    return task, project


def start_session(
    db: Session,
    host: SessionHost,
    task_id: int,
    swap_out_task_id: int | None = None,
    swap_destination: str | None = None,
) -> Task:
    """Open a Session with a new conversation for a Task, moving the Task into Now.

    Every check that can refuse comes before the launch, and nothing is changed unless the
    launch succeeds. The database's write lock is held neither while the host is asked anything
    nor during the launch, which lasts a few seconds, so the board is checked again afterwards:
    if the Task can no longer be started, its new Session is stopped and the Start refused.
    """
    project_id = get_task(db, task_id).project_id
    db.rollback()  # no transaction stays open while waiting for a turn
    with _turn_to_start(project_id):
        states = read_states(host)

        lock_out_other_changes(db)  # the checks must all see the same board
        task, project = _startable_task(db, task_id)
        if states.error is not None:
            raise _launch_failed(states.error)
        _ensure_free(db, states, task, project)
        # Moved only to find out whether it can be: the move is made once Claude is running.
        move_into_now(db, task, swap_out_task_id, swap_destination)
        db.flush()
        db.rollback()
        task, project = _startable_task(db, task_id)
        identity = (task.project_id, task.created_at)  # a deleted Task's id is given out again
        working_dir, prompt = project.working_dir, starting_prompt(task)
        db.rollback()

        try:
            host.launch(task_id, working_dir, prompt)
        except SessionHostError as error:
            raise _launch_failed(str(error), error.output) from error

        try:
            lock_out_other_changes(db)
            task = get_task(db, task_id)
            if (task.project_id, task.created_at) != identity:
                raise NotFound("task_not_found", f"Task {task_id} was deleted.")
            task, _ = _startable_task(db, task_id)
            move_into_now(db, task, swap_out_task_id, swap_destination)
            db.commit()
        except Exception:
            db.rollback()  # before the host is asked anything
            _stop_unwanted(host, task_id)
            raise
    db.refresh(task)
    return task


def _stop_unwanted(host: SessionHost, task_id: int) -> None:
    """Stop a Session whose Start failed after the launch, whose own failure is to be reported."""
    try:
        host.stop(task_id)
    except SessionHostError:
        logger.exception("Could not stop the Session of Task %s after its Start failed", task_id)
