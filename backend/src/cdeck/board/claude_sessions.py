"""The rules for Sessions of Claude Code on Tasks (not to be confused with database sessions).

Which Sessions are live is asked of the Session host every time; the database holds no flag.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.tasks import get_task, move_into_now
from cdeck.db import lock_out_other_changes
from cdeck.session_host import SessionHost, SessionHostError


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


@dataclass(frozen=True)
class ListedSession:
    """A live Session with the Task it works on and that Task's Project."""

    task_id: int
    task_title: str
    project_id: int
    project_name: str
    started_at: datetime
    attach_command: str


def list_live(db: Session, host: SessionHost) -> list[ListedSession]:
    """The live Sessions of all Projects, oldest first.

    One the host reports for a Task that doesn't exist is not cdeck's, and is left out.
    """
    try:
        live = {s.task_id: s.started_at for s in host.live_sessions()}
    except SessionHostError as error:
        raise UpstreamFailure(
            "sessions_unreadable", f"Could not list the Sessions: {error}"
        ) from error
    query = select(Task, Project).join(Project).where(col(Task.id).in_(live))
    found = sorted(db.exec(query).all(), key=lambda row: (live[row[0].id], row[0].id))
    return [
        ListedSession(
            task_id=task.id,
            task_title=task.title,
            project_id=project.id,
            project_name=project.name,
            started_at=live[task.id],
            attach_command=host.attach_command(task.id),
        )
        for task, project in found
    ]


def stop_session(db: Session, host: SessionHost, task_id: int) -> Task:
    """End a Task's Session, if it still has one. The board is not changed."""
    task = get_task(db, task_id)
    try:
        host.stop(task.id)
    except SessionHostError as error:
        raise UpstreamFailure("stop_failed", f"Could not stop the Session: {error}") from error
    return task


def _launch_failed(why: str) -> RuleViolation:
    return RuleViolation("launch_failed", f"Could not start a Session: {why}", detail=why)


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


def start_session(
    db: Session,
    host: SessionHost,
    task_id: int,
    swap_out_task_id: int | None = None,
    swap_destination: str | None = None,
) -> Task:
    """Open a Session with a new conversation for a Task, moving the Task into Now.

    Every check that can refuse comes before the launch, and nothing is changed unless the
    launch succeeds.
    """
    lock_out_other_changes(db)  # the board must not change between the checks and the launch
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    ensure_not_archived(project)
    if task.column == "done":
        raise RuleViolation(
            "task_done", "Move the Task out of Done before starting it.", task_id=task_id
        )
    states = read_states(host)
    if states.error is not None:
        raise _launch_failed(states.error)
    _ensure_free(db, states, task, project)
    move_into_now(db, task, swap_out_task_id, swap_destination)
    db.flush()  # nothing may be left to fail in the database once Claude is running
    try:
        host.launch(task.id, project.working_dir, starting_prompt(task))
    except SessionHostError as error:
        db.rollback()  # the move and any Swap never happened
        raise _launch_failed(str(error)) from error
    db.commit()
    db.refresh(task)
    return task
