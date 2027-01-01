"""The rules for Sessions on Tasks (not to be confused with database sessions).

Which Sessions are live is asked of the Session host every time; the database holds no flag.
"""

import logging
import re
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from cdeck.agents.launcher import Launcher
from cdeck.agents.registry import CLAUDE_CODE, Agent
from cdeck.board import (
    continue_fresh,
    default_agent,
    default_model,
    intake,
    note_summary,
    notes,
    now_holds,
    opening_worktrees,
    task_numbers,
)
from cdeck.board.comments import read_comments_for_start
from cdeck.board.errors import NotFound, RuleViolation, UpstreamFailure
from cdeck.board.models import Note, Project, Task
from cdeck.board.parent_rules import ChildrenAnswer, ParentFinish
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import (
    ReportedConversation,
    end_session,
    end_session_storing_conversation,
    read_reported_conversations,
    session_holders,
    store_conversations,
)
from cdeck.board.starter_skills import is_offered
from cdeck.board.task_lookup import (
    TaskIdentity,
    get_same_task,
    get_task,
    identity_of,
    is_same_task,
)
from cdeck.board.tasks import (
    add_task,
    ask_about_runs,
    delete_without_dismissing,
    move_into_now,
    runs_before,
)
from cdeck.board.turns import turn_to_open
from cdeck.board.worktrees import (
    add_worktree,
    branch_name,
    needs_new_worktree,
    remove_done_worktree,
    session_directory,
)
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, NewWorktree
from cdeck.github import Comment, Comments, GitHub
from cdeck.session_host import (
    SHARED_SESSION_MESSAGE,
    Attachment,
    Conversation,
    LiveSession,
    NewConversation,
    ReportedState,
    ResumedConversation,
    SessionHost,
    SessionHostError,
    SessionState,
    Usage,
    keys_of,
)
from cdeck.workflows import queued_runs
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Attempt, Run, Step
from cdeck.workflows.occupancy import refuse_while_step_runs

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
    # The Tasks whose Session shares its tmux session with another Task's Agent.
    shared: frozenset[int] = frozenset()
    # The key of each live Session, by Task id; none for one that has not been given a key.
    keys: Mapping[int, str] = field(default_factory=dict)

    def has_session(self, task_id: int) -> bool | None:
        """Whether the Task has a live Session; None if that could not be found out."""
        return None if self.error is not None else task_id in self.live_task_ids

    def attach_command(self, task_id: int) -> str | None:
        """The command that joins the Task's Session; None without one, or for a shared one."""
        if not self.has_session(task_id) or task_id in self.shared:
            return None
        return self.host.attach_command(task_id)

    def attach_blocked(self, task_id: int) -> str | None:
        """Why the Task's live Session has no attach command or Terminal; None if nothing does."""
        return SHARED_SESSION_MESSAGE if task_id in self.shared else None


def read_states(host: SessionHost) -> SessionStates:
    """Ask the host which Sessions are live. Never raises for a host that can't tell, so that
    planning keeps working without it.
    """
    try:
        live = host.live_sessions()
    except SessionHostError as error:
        return SessionStates(host, frozenset(), str(error))
    reported = {s.task_id: s.reported for s in live if s.reported is not None}
    return SessionStates(
        host,
        frozenset(s.task_id for s in live),
        reported=reported,
        shared=frozenset(s.task_id for s in live if s.shared),
        keys=keys_of(live),
    )


@dataclass(frozen=True)
class ListedSession:
    """A live Session with the Task it works on and that Task's Project."""

    task_id: int
    task_number: int
    task_title: str
    project_id: int
    project_name: str
    started_at: datetime
    attach_command: str | None  # None for a shared Session
    attach_blocked: str | None  # why there is no attach command or Terminal
    session_state: SessionState | None
    session_state_since: datetime | None
    usage: Usage | None
    agent: str  # the key of the Agent of the Task's last conversation, which the Session runs
    continue_fresh: continue_fresh.ContinueFresh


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


def list_live(
    db: Session, host: SessionHost, continue_freshes: continue_fresh.ContinueFreshes
) -> list[ListedSession]:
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
            task_number=task.number,
            task_title=task.title,
            project_id=project.id,
            project_name=project.name,
            started_at=live[task.id].started_at,
            attach_command=None if live[task.id].shared else host.attach_command(task.id),
            attach_blocked=SHARED_SESSION_MESSAGE if live[task.id].shared else None,
            **state_fields(live[task.id].reported),
            usage=live[task.id].usage,
            agent=task.agent,
            continue_fresh=continue_freshes.of_session(task.agent, live[task.id]),
        )
        for task, project in found
    ]


def stop_session(
    db: Session, host: SessionHost, git: Git, changed: Callable[[], object], task_id: int
) -> Task:
    """Stop: end a Task's Session, if it still has one, having stored the conversation Resume is
    to continue. The board is not changed. A Done Task's Worktree is then removed if it can be
    (see `remove_done_worktree`, which `changed` is for).
    """
    lock_out_other_changes(db)  # no newer conversation is stored while this one is
    get_task(db, task_id)  # refuses a Task that doesn't exist
    end_session_storing_conversation(db, host, task_id)
    db.commit()
    remove_done_worktree(db, host, git, changed, task_id)
    return get_task(db, task_id)


def attach_viewer(
    db: Session, host: SessionHost, task_id: int, columns: int, rows: int
) -> Attachment:
    """Join a viewer to a Task's live Session, refusing a Task that has none, or whose Session is
    shared.
    """
    get_task(db, task_id)
    states = read_states(host)
    if states.error is not None:
        raise _sessions_unreadable("check for the Session", states.error)
    if not states.has_session(task_id):
        raise RuleViolation("no_session", "This Task has no live Session.", task_id=task_id)
    if states.attach_blocked(task_id) is not None:
        raise RuleViolation("shared_session", SHARED_SESSION_MESSAGE, task_id=task_id)
    try:
        return host.attach(task_id, columns, rows)
    except SessionHostError as error:
        raise UpstreamFailure("attach_failed", f"Could not open the Terminal: {error}") from error


def _launch_failed(why: str, output: str | None = None) -> RuleViolation:
    """`output` is what the Agent printed, if it exited as soon as it started."""
    return RuleViolation(
        "launch_failed", f"Could not start a Session: {why}", detail=why, output=output
    )


PROMPT_COMMENTS = 3  # the oldest visible ones of an Issue, which its starting prompt may hold
# That those take of the prompt, all together, quoting and the line introducing them included.
MAX_PROMPT_COMMENT_BYTES = 50 * 1024
_QUOTE_INTRO = 'In the Comments below, the lines quoted with "> " are what commenters wrote.'
# What can end a line, as `str.splitlines` has it. CR LF is one such end, not two.
_LINE_END = re.compile("\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]")
_COMMENTS_UNREAD = (
    "The Comments on this Issue could not be read from GitHub. Read them there before implementing."
)


def starting_prompt(
    launcher: Launcher,
    task: Task,
    comments: Comments | None = None,
    starter_skill: str | None = None,
    task_notes: Sequence[Note] = (),
    without_note_id: int | None = None,
) -> str:
    """What the Agent is first told about a Task. `task_notes` are all of the Task's, oldest first,
    which are summed up (see `note_summary`) but for `without_note_id`. `comments` are those of a
    Linked Task's Issue, None if they could not be read; a Local Task has none. With a
    `starter_skill`, the prompt invokes it, in the Agent's way, with all the rest as what the skill
    is given. It takes no more of the Notes' summary and the Comments than leaves it within what
    the Agent takes.

    It opens with fixed text or the skill's invocation, so a title is never read as a flag or
    subcommand of the Agent's.
    """
    invocation = "" if starter_skill is None else launcher.skill_invocation(starter_skill)
    parts = [f"{invocation}Task {task_numbers.name(task.number)}: {task.title}"]
    if task.issue_number is not None:
        parts.append(f"GitHub Issue #{task.issue_number}: {task.issue_url}")
    if task.body:
        parts.append(task.body)
    # A title or body that can't be passed to the Agent is for the launch to refuse.
    room = launcher.max_prompt_bytes - len("\n\n".join(parts).encode("utf-8", "surrogatepass"))
    summary = note_summary.summarize(task_notes, task.number, room - 2, without_note_id)
    if summary is not None:
        room -= len(f"\n\n{summary}".encode())  # kept for it, ahead of the Comments
    if task.issue_number is not None:
        parts += _comment_parts(comments, room)
    if summary is not None:
        parts.append(summary)
    return "\n\n".join(parts)


def prompt_of_start(
    engine: Engine,
    github: GitHub,
    agents: Mapping[str, Agent],
    task_id: int,
    without_note_id: int | None = None,
) -> str:
    """What a Start of the Task would send the Agent of its Session, without a Starter skill. The
    Comments of a Linked Task's Issue are read from GitHub for it, which can take a while.
    `without_note_id` is left out of what it says of the Notes (see `starting_prompt`).
    """
    with Session(engine) as db:
        task = get_task(db, task_id)
        launcher = default_agent.launcher_of(agents, task.agent)
        comments = None
        if task.issue_number is not None:
            comments = read_comments_for_start(db, github, task_id)
        return starting_prompt(
            launcher,
            get_task(db, task_id),
            comments,
            task_notes=notes.list_notes(db, task_id),
            without_note_id=without_note_id,
        )


def _comment_parts(comments: Comments | None, room: int) -> list[str]:
    """What the starting prompt says of an Issue's Comments, in at most `room` more bytes, so that
    they never make a launch fail.
    """
    if comments is None:
        return [_COMMENTS_UNREAD] if _bytes_added(_COMMENTS_UNREAD, room) else []
    oldest = comments.visible[:PROMPT_COMMENTS]
    parts = _fitting_comment_parts(oldest, min(MAX_PROMPT_COMMENT_BYTES, room))
    if len(parts) == len(comments.visible):
        return _introduced(parts)
    # Some are left out, so room is needed for the line saying so, here at its longest.
    kept_back = _bytes_added(_more_line(len(comments.visible)), room)
    if kept_back is None:  # not even that line can be added
        return []
    parts = _fitting_comment_parts(oldest, min(MAX_PROMPT_COMMENT_BYTES, room - kept_back))
    return [*_introduced(parts), _more_line(len(comments.visible) - len(parts))]


def _fitting_comment_parts(comments: Sequence[Comment], room: int) -> list[str]:
    """The parts for those of these Comments that can be added in `room` bytes, taken in order,
    along with the line introducing them.
    """
    room -= len(f"\n\n{_QUOTE_INTRO}".encode())
    parts: list[str] = []
    for comment in comments:
        part = _comment_part(comment)
        if added := _bytes_added(part, room):
            parts.append(part)
            room -= added
    return parts


def _introduced(comment_parts: list[str]) -> list[str]:
    return [_QUOTE_INTRO, *comment_parts] if comment_parts else []


def _comment_part(comment: Comment) -> str:
    """A Comment under its header, every line of it quoted, so that nothing a commenter writes can
    pass for a header or for what cdeck says.
    """
    author = comment.author or "a deleted account"
    quoted = "> " + _LINE_END.sub(lambda end: f"{end[0]}> ", comment.body)
    return f"Comment by {author} on {comment.created_at:%Y-%m-%d}:\n{quoted}"


def _more_line(count: int) -> str:
    noun, them = ("comment", "it") if count == 1 else ("comments", "them")
    return f"{count} more {noun} on this Issue on GitHub. Read {them} before implementing."


def _bytes_added(part: str, room: int) -> int | None:
    """How many bytes a further part adds to the starting prompt, or None if it can't be added:
    it takes more than `room`, or holds what can't be passed to the Agent.
    """
    try:
        added = len(f"\n\n{part}".encode())
    except UnicodeEncodeError:
        return None
    return added if added <= room and "\0" not in part else None


def _sessions_to_stop(
    db: Session,
    states: SessionStates,
    task: Task,
    project: Project,
    confirmed_task_ids: Collection[int],
) -> list[int]:
    """The ids of the Tasks whose Sessions must be stopped before the Task can have one.

    Refuses a second Session for the Task. With Parallel Sessions on, no other Session stands in
    the way, so none is to be stopped. With it off, refuses one for the Task's Project unless
    every Task of the Project that has a Session is among `confirmed_task_ids`, those whose
    Sessions the user confirmed stopping. The other ids among them count for nothing.
    """
    if states.has_session(task.id):
        raise RuleViolation(
            "task_has_session",
            "This Task already has a Session.",
            task_id=task.id,
            attach_command=states.attach_command(task.id),
        )
    if project.parallel_sessions:
        return []
    holders = session_holders(db, project.id, states.live_task_ids)
    if any(holder.id not in confirmed_task_ids for holder in holders):
        raise _project_busy(project, holders)
    return [holder.id for holder in holders]


def _project_busy(project: Project, holders: Sequence[Task]) -> RuleViolation:
    """The refusal naming every Task of the Project that has a Session."""
    *others, last = [repr(holder.title) for holder in holders]
    on = (
        f"Sessions, on the Tasks {', '.join(others)} and {last}"
        if others
        else f"a Session, on the Task {last}"
    )
    return RuleViolation(
        "project_busy",
        f"Project {project.name!r} already has {on}.",
        project_id=project.id,
        holding_tasks=[
            {"id": holder.id, "number": holder.number, "title": holder.title, "agent": holder.agent}
            for holder in holders
        ],
    )


def _openable_task(db: Session, task_id: int) -> tuple[Task, Project]:
    """A Task and its Project, refusing one the board lets no Session be opened for."""
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    ensure_not_archived(project)
    intake.refuse_in_intake(db, task)
    if task.column == "done":
        raise RuleViolation(
            "task_done", "Move the Task out of Done to open a Session for it.", task_id=task_id
        )
    return task, project


@dataclass(frozen=True)
class _Opening:
    """What a Session is to hold, the Agent it runs, and the model it is to run with: one of the
    Launcher's `models`, or None for the Agent's own choice. The Task keeps the conversation's
    Agent and the model once the Session opens.
    """

    conversation: Conversation
    model: str | None
    agent: str = CLAUDE_CODE  # its key


@dataclass
class _Left:
    """Whether an opening that failed may have left its Session running, which it could not stop."""

    running: bool = False


@dataclass(frozen=True)
class _Prepared:
    """What was made ready for a Session before any turn or lock was taken."""

    # Says, under the write lock, what the Session is to hold, or refuses the Task.
    choose: Callable[[Task], _Opening]
    # The Task's Column before making ready, given if that was slow, so that a move made
    # meanwhile can be told.
    column_as_requested: str | None = None


@dataclass(frozen=True)
class OpenOptions:
    """What the user chose for opening a Session, should the board or the Project be full."""

    swap_out_task_id: int | None = None
    swap_destination: str | None = None
    # The Tasks whose Sessions the user confirmed stopping, which only counts with Parallel
    # Sessions off.
    stop_session_task_ids: Collection[int] = ()
    # What you answered about the open Child Tasks of a Task a Swap sends to Done.
    finish_children: ChildrenAnswer | None = None
    # The Queued Runs you agreed a Swap to Done may start or Cancel, the answer to `queued_runs`.
    runs_answered: Collection[int] | None = None


def _ensure_offered(db: Session, task: Task, starter_skill: str, agent: str) -> None:
    """Refuse a skill that is not a Starter skill of the Agent for the Task's Project."""
    if not is_offered(db, task.project_id, starter_skill, agent):
        raise RuleViolation(
            "not_starter_skill",
            f"The skill {starter_skill!r} is not switched on as a Starter skill for this Project.",
            starter_skill=starter_skill,
        )


def start_session(
    db: Session,
    github: GitHub,
    host: SessionHost,
    agents: Mapping[str, Agent],
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    options: OpenOptions = OpenOptions(),
    starter_skill: str | None = None,
    model: str | None = None,
    agent: str | None = None,
    *,
    wip_limit: int,
) -> Task:
    """Start: open a Session with a new conversation for a Task, which `starter_skill`, if given,
    opens. See `_open_session`.

    The Session runs the Agent of the key `agent`, or with None the Default Agent. One that is
    not known or not installed is refused first (see `default_agent.launchable`). The Task keeps
    its key with the conversation.

    The skill must be a Starter skill of the Agent for the Task's Project. Whether the Agent
    still has it is not checked.

    The Session runs with `model`, or with None the Agent's Default model, if one is set and the
    Agent still offers it (see `default_model.resolve`). The Task keeps that, as it does the
    conversation, for Resume. A model the Agent doesn't offer is refused with InvalidInput
    `unknown_model` before anything else is done.

    The Comments of a Linked Task's Issue are read from GitHub first, which can take a while.
    """
    agent_key = agent or default_agent.get_default_agent(db, agents)
    launcher = default_agent.launcher_of(agents, agent_key)
    if model is not None:
        default_model.check_model(launcher, model)

    def prepare(asked_for: Task) -> _Prepared:
        issue_url = asked_for.issue_url
        comments = column = None
        if asked_for.issue_number is not None:
            column = asked_for.column
            comments = read_comments_for_start(db, github, task_id)

        def new_conversation(task: Task) -> _Opening:
            if starter_skill is not None:
                _ensure_offered(db, task, starter_skill, agent_key)
            # The Task may have been linked or unlinked while GitHub was read.
            found = comments if task.issue_url == issue_url else None
            task_notes = notes.list_notes(db, task.id)
            prompt = starting_prompt(launcher, task, found, starter_skill, task_notes)
            # An Agent that makes its own ids has no such method: the id is learnt after launch.
            make_id = getattr(launcher, "new_conversation_id", None)
            conversation = NewConversation(None if make_id is None else make_id(), prompt)
            return _Opening(conversation, _model_for(db, agent_key, launcher, model), agent_key)

        return _Prepared(new_conversation, column)

    return _open_session(
        db, host, agents, git, changed, task_id, prepare, options, wip_limit=wip_limit
    )


def new_session(
    db: Session,
    host: SessionHost,
    agents: Mapping[str, Agent],
    git: Git,
    changed: Callable[[], object],
    project_id: int,
    options: OpenOptions = OpenOptions(),
    model: str | None = None,
    agent: str | None = None,
    *,
    wip_limit: int,
) -> Task:
    """New session: create a Local Task for a Project, titled after the Agent, and open a Session
    on it that is sent no prompt, so the user types the first message. See `_open_session`, whose
    rules, WIP limit and Swap included, hold as for a Start. `agent` and `model` are chosen and
    checked as for `start_session`.

    The Task is saved first, in Later, so that the opening has a Task to work on, then moves into
    Now with the Session. If the request fails or is refused for any reason the Task is deleted
    again (see `_delete_unopened_task`), unless a Session may still be running for it (the case in
    which an opening leaves its Worktree too), so that no
    Task, Worktree or change to Now is left. The Task keeps no conversation until the Session
    reports one with a prompt in it, and so has nothing to Resume before then.
    """
    agent_key = agent or default_agent.get_default_agent(db, agents)
    launcher = default_agent.launcher_of(agents, agent_key)
    if model is not None:
        default_model.check_model(launcher, model)
    lock_out_other_changes(db)  # the Columns must not change before the Task is saved
    name = launcher.display_name
    task = add_task(db, project_id, f"{name} session", None, "later")
    db.commit()
    task_id, identity = task.id, identity_of(task)

    def choose(_: Task) -> _Opening:
        # An Agent that makes its own ids has no such method: the id is learnt after launch.
        make_id = getattr(launcher, "new_conversation_id", None)
        conversation = NewConversation(None if make_id is None else make_id(), None)
        return _Opening(conversation, _model_for(db, agent_key, launcher, model), agent_key)

    left = _Left()
    try:
        return _open_session(
            db,
            host,
            agents,
            git,
            changed,
            task_id,
            lambda _: _Prepared(choose),
            options,
            left,
            wip_limit=wip_limit,
        )
    except BaseException:
        if not left.running:
            _delete_unopened_task(db, task_id, identity)
        raise


def _delete_unopened_task(db: Session, task_id: int, identity: TaskIdentity) -> None:
    """Delete the Task a New session made, as its opening failed with no Session left that might
    be running. Never raises an `Exception`, as what made the opening fail is to be reported.

    A Task is left in place if it is not the one made (its id passed to a later Task once it was
    deleted, whose Session is not ours to touch) or if it holds a Worktree, which only a request
    that got as far as keeping one gives it.
    """
    try:
        db.rollback()
        lock_out_other_changes(db)  # so that no Task can take the id meanwhile
        task = db.get(Task, task_id)
        if task is None or not is_same_task(task, identity) or task.worktree_path is not None:
            return
        delete_without_dismissing(db, task)
        db.commit()
    except Exception:
        logger.exception(
            "Could not delete %s, made for a New session",
            task_numbers.log_name(db.get_bind(), task_id),
        )
    finally:
        db.rollback()


def resume_session(
    db: Session,
    host: SessionHost,
    agents: Mapping[str, Agent],
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    options: OpenOptions = OpenOptions(),
    *,
    wip_limit: int,
) -> Task:
    """Resume: open a Session that continues a Task's last conversation, with the model it was
    started with, as the Task keeps it. See `_open_session`.
    """
    return _open_session(
        db,
        host,
        agents,
        git,
        changed,
        task_id,
        lambda _: _Prepared(_last_conversation),
        options,
        wip_limit=wip_limit,
    )


def resume_refusal(run: Run, attempt: Attempt) -> tuple[str, str] | None:
    """The code and message for why an Attempt's conversation can't be Resumed, or None where it
    can: its Run has ended, it ran on no local Backend, and its Agent gave a conversation id.
    """
    if run.state in UNFINISHED_RUN_STATES:
        return "run_unfinished", "This Run has not ended, so its conversation can't be Resumed yet."
    if attempt.backend is not None:
        return (
            "attempt_not_resumable",
            "An Attempt on a local Backend has no conversation to Resume.",
        )
    if attempt.conversation_id is None:
        return (
            "attempt_not_resumable",
            "This Attempt has no conversation to Resume: its Agent never gave an id.",
        )
    return None


def resume_attempt(
    db: Session,
    host: SessionHost,
    agents: Mapping[str, Agent],
    git: Git,
    changed: Callable[[], object],
    run_id: int,
    attempt_id: int,
    options: OpenOptions = OpenOptions(),
    *,
    wip_limit: int,
) -> Task:
    """Resume the conversation of an Agent step's Attempt, once its Run has ended (ADR-0011,
    ADR-0013): as for any Resume, in the Task's Worktree or directory, with the Task moving into
    Now. Refused while the Run is unfinished. The Session is the Task's from then on, and runs
    with the Run's model, which the Task then keeps.
    """

    def ended_run() -> tuple[Run, Attempt]:
        attempt = db.get(Attempt, attempt_id)
        step = db.get(Step, attempt.step_id) if attempt else None
        run = db.get(Run, step.run_id) if step else None
        if attempt is None or run is None or run.id != run_id:
            raise NotFound("attempt_not_found", f"Run {run_id} has no Attempt {attempt_id}.")
        if (refusal := resume_refusal(run, attempt)) is not None:
            code, message = refusal
            raise RuleViolation(code, message, run_id=run_id)
        return run, attempt

    run, _ = ended_run()
    task_id = run.task_id

    def choose(_: Task) -> _Opening:
        # Again under the write lock, as the Run may have changed since.
        run, attempt = ended_run()
        assert attempt.conversation_id is not None
        return _Opening(ResumedConversation(attempt.conversation_id), run.model, attempt.agent)

    return _open_session(
        db,
        host,
        agents,
        git,
        changed,
        task_id,
        lambda _: _Prepared(choose),
        options,
        wip_limit=wip_limit,
    )


def _model_for(db: Session, agent: str, launcher: Launcher, chosen: str | None) -> str | None:
    """The model to run with: the one `chosen`, or with none the Agent's own Default model if it
    still offers it, or with neither None, which leaves it to the Agent.
    """
    return default_model.resolve(db, agent, launcher, chosen)


def _stored_id(conversation: Conversation) -> str | None:
    """The conversation id a Task keeps once the Session opens. A conversation sent no prompt has
    none to Resume (Claude Code refuses one), so none is kept until a prompt is reported.
    """
    if isinstance(conversation, NewConversation) and conversation.prompt is None:
        return None
    return conversation.id


def _last_conversation(task: Task) -> _Opening:
    """The Task's last conversation, with its model, refusing a Task that has had none."""
    if task.conversation_id is None:
        raise RuleViolation(
            "nothing_to_resume",
            "There is nothing to Resume: this Task has no earlier conversation.",
            task_id=task.id,
        )
    return _Opening(ResumedConversation(task.conversation_id), task.model, task.agent)


@contextmanager
def _removing_done_worktrees_after(
    db: Session, host: SessionHost, git: Git, changed: Callable[[], object]
) -> Iterator[list[int]]:
    """Yield a list for the ids of the Tasks whose Session the caller stops, or that it brings
    into Done. As the context ends, however it ends, `remove_done_worktree` is called for each.
    """
    task_ids: list[int] = []
    try:
        yield task_ids
    finally:
        for task_id in task_ids:
            remove_done_worktree(db, host, git, changed, task_id)


def _open_session(
    db: Session,
    host: SessionHost,
    agents: Mapping[str, Agent],
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    prepare: Callable[[Task], _Prepared],
    options: OpenOptions,
    left: _Left | None = None,
    *,
    wip_limit: int,
) -> Task:
    """Open a Session for a Task, moving the Task into Now and storing its conversation's id and
    the model it runs with.

    `prepare` is given the Task as first read, before any turn or lock is taken, so it is the place
    for what takes long. It returns what then says what the Session is to hold, and, if it was
    slow, the Column the Task was in before. A Task moved to another Column since then stays
    there, as one moved during the launch does.

    The Session runs where `session_directory` says, which goes by the same reading of the Project,
    made under the write lock, as the check for other Sessions. A Worktree the Task needs and lacks,
    as when the directory of its own is gone, is made in the request's turn, which also keeps the
    Project's working directory as it is, but with no lock held, once no check refuses the request;
    then they are all made again. It becomes the Task's only if the request succeeds, and is
    removed otherwise.

    With Parallel Sessions off, a Project has room for one Session: those that other Tasks of
    the Project have are stopped first, and stay stopped if the launch then fails, provided that
    `options.stop_session_task_ids` lists every one of those Tasks. Otherwise the request is
    refused and none is stopped, as when one got a Session during a slow step. The conversation
    each Session reports is read just before it is stopped, under the write lock, and stored once
    that lock is first given up, whether or not the launch succeeds.

    Every check that can refuse comes before anything is stopped or launched, and the request
    changes neither the board nor the Task's own stored id unless the launch succeeds. (The watch
    stores the id of any live Session in which a prompt has been sent, this one included, so a
    conversation sent a prompt during a launch that then fails stays stored.)
    The launch lasts a few seconds, so the database's write lock is held only until the Session is
    listed as live. For the rest of that time the Task's slot in Now, and the Swap, are held, so
    the WIP limit can't refuse the request afterwards. A board change made meanwhile wins: a Task
    that has left its Column stays where it was moved, with its Session, and the request moves and
    swaps nothing. A Task that was deleted, or whose Project was archived, has its new Session
    stopped and the request refused. A request that fails never stops the Session of a later Task
    given the id of a deleted one.

    Once the turn is over, whether or not the request succeeds, the Worktree of each Done Task
    whose Session it stopped, or that its Swap sent to Done, is removed if it can be (see
    `remove_done_worktree`, which `changed` is for).

    `left.running` is set if the request fails with a Session that may still be running.
    """
    left = left or _Left()
    asked_for = get_task(db, task_id)
    project_id = asked_for.project_id
    identity = identity_of(
        asked_for
    )  # kept though ids are not given out again: a restored database may
    intake.refuse_in_intake(db, asked_for)  # before anything is read for it
    prepared = prepare(asked_for)
    db.rollback()  # no transaction stays open while waiting for a turn
    # The turn comes second, so that it is given up before any Worktree is removed: that needs
    # a turn, which may be this one.
    # The Worktree attempt comes third, so that one not wanted is discarded in the turn still.
    with (
        _removing_done_worktrees_after(db, host, git, changed) as to_tidy,
        turn_to_open(project_id),
        _worktree_attempt(db, git, task_id) as worktree,
    ):
        column_as_requested = prepared.column_as_requested
        # Round again once a Worktree has been made, as anything may have changed meanwhile.
        while True:
            states = read_states(host)  # before the write lock, as the host may be slow
            lock_out_other_changes(db)
            # The same Task still, or the turn taken might be another Project's.
            get_same_task(db, task_id, identity)
            task, project = _openable_task(db, task_id)
            refuse_while_step_runs(db, task_id, "open a Session on it")
            opening = prepared.choose(task)
            launcher = default_agent.launcher_of(agents, opening.agent)
            if states.error is not None:
                raise _launch_failed(states.error)
            to_stop = _sessions_to_stop(db, states, task, project, options.stop_session_task_ids)
            column = task.column
            moved_since = column_as_requested is not None and column != column_as_requested
            enters_now = not moved_since and column != "now"
            swap = None
            if enters_now:
                before = _runs_before_swap(db, options, options.swap_out_task_id)
                # Moved only to find out whether it can be, and rolled back once the Session
                # is open.
                swap = move_into_now(
                    db,
                    task,
                    options.swap_out_task_id,
                    options.swap_destination,
                    agent_name=launcher.display_name,
                    wip_limit=wip_limit,
                    parent_finish=ParentFinish(host, options.finish_children),
                )
                ask_about_runs(before, options.runs_answered, swap=swap)
            db.flush()
            # Asked once a round, as a directory can disappear between two askings.
            needs_new = needs_new_worktree(project, task)
            # One made in the last round will do: the turn keeps the working directory.
            if not needs_new or worktree.made is not None:
                break
            column_as_requested = column_as_requested or column
            worktree.make(project, task)

        # The Worktree made by this request that the Task is to get, if it still needs one.
        adopted = worktree.made if needs_new else None
        working_dir = session_directory(git, project, task, adopted)
        # Taken under the same write lock as the checks, so nothing comes between them.
        swap_out_task_id = None if swap is None else swap.task_id
        hold = now_holds.take(task_id, swap_out_task_id) if enters_now else None
        try:
            # Read while the Sessions to be stopped can still tell. Stored only as the lock
            # is given up, since that rolls back the move into Now.
            reported = read_reported_conversations(host) if to_stop else {}
            unstored = {i: reported[i] for i in to_stop if i in reported}
            give_up_lock = partial(_roll_back_and_store, db, unstored)
            try:
                for other_task_id in to_stop:  # first: never two Sessions in one directory
                    end_session(host, other_task_id)
                    to_tidy.append(other_task_id)
                try:
                    # Whoever takes the write lock next finds the Session live.
                    host.launch(
                        task_id,
                        working_dir,
                        opening.conversation,
                        on_open=give_up_lock,
                        model=opening.model,
                        agent=opening.agent,
                    )
                except SessionHostError as error:  # which leaves no Session behind
                    raise _launch_failed(str(error), error.output) from error
                except BaseException:  # anything else may leave one
                    give_up_lock()  # if the Session never opened, to take the lock anew
                    if not _stop_after_failed_opening(db, host, task_id, identity):
                        left.running = True
                        worktree.leave()
                    raise
            finally:
                give_up_lock()  # in case the Session never opened

            try:
                lock_out_other_changes(db)
                task = get_same_task(db, task_id, identity)
                ensure_not_archived(get_project(db, task.project_id))
                final_swap = None
                # A hold that is gone means the Task was moved meanwhile, and that move wins.
                if hold is not None and now_holds.release(hold):
                    before = _runs_before_swap(db, options, hold.swap_out_task_id)
                    final_swap = move_into_now(
                        db,
                        task,
                        hold.swap_out_task_id,
                        options.swap_destination,
                        agent_name=launcher.display_name,
                        wip_limit=wip_limit,
                        parent_finish=ParentFinish(host, options.finish_children),
                    )
                    # Asked again, as Runs may have been Queued while the Session opened.
                    ask_about_runs(before, options.runs_answered, swap=final_swap)
                # An Agent that makes its own ids reports it once it is known, and until then the
                # Task has no conversation of that Agent to Resume.
                task.conversation_id = _stored_id(opening.conversation)
                task.agent = opening.agent
                task.model = opening.model
                if adopted is not None:
                    task.worktree_path = adopted.path
                    task.worktree_branch = adopted.branch
                db.add(task)
                db.commit()
                if final_swap is not None:
                    to_tidy.extend(final_swap.done_task_ids)
                if adopted is not None:
                    worktree.keep()  # the Task's now
            except BaseException:  # an interrupt too must not leave the Session running
                if not _stop_after_failed_opening(db, host, task_id, identity):
                    left.running = True
                    worktree.leave()
                raise
        finally:
            if hold is not None:
                now_holds.release(hold)
    db.refresh(task)
    return task


def _runs_before_swap(
    db: Session, options: OpenOptions, swap_out_task_id: int | None
) -> queued_runs.Snapshot | None:
    """What a Swap to Done is asked against, should the opening make one."""
    if options.swap_destination != "done" or swap_out_task_id is None:
        return None
    return runs_before(db, swap_out_task_id)


class _WorktreeAttempt:
    """The Worktree an opening makes for its Task, if it makes one. It becomes the Task's only if
    the opening succeeds; else it is discarded, unless a Session may still be running in it.

    It is among the `opening_worktrees` from when it is made until the attempt is over.
    """

    def __init__(self, db: Session, git: Git, task_id: int) -> None:
        self._db, self._git, self._task_id = db, git, task_id
        self.made: NewWorktree | None = None  # and not yet the Task's
        self._opening: opening_worktrees.OpeningWorktree | None = None

    def make(self, project: Project, task: Task) -> None:
        """Make a Worktree for the Task, read under the write lock, which is given up: making one
        is slow, so no lock is held for it, and no transaction is open. Nothing of the database
        may be read between this and the next round of checks.
        """
        wanted = (project.working_dir, branch_name(task), task.worktree_branch, task.worktree_path)
        project_id = project.id  # read before the rollback, which expires it
        self._db.rollback()
        self.made = add_worktree(self._git, self._task_id, *wanted)
        self._opening = opening_worktrees.add(project_id, self.made.path)

    def keep(self) -> None:
        """The Task has been given the Worktree, which is not to be discarded. Call only once that
        is committed, so that the Worktree is never known from neither place.
        """
        self._forget()
        self.made = None

    def leave(self) -> None:
        """Leave the Worktree, which no Task has, as a Session may still be running in it."""
        if self.made is not None:
            _log_left_worktree(self.made)
            self._forget()
            self.made = None

    def discard(self) -> None:
        if self.made is not None:
            try:
                self._db.rollback()  # nor is it removed under a lock
                self._git.discard_worktree(self.made)
            finally:
                self._forget()

    def _forget(self) -> None:
        if self._opening is not None:
            opening_worktrees.remove(self._opening)


@contextmanager
def _worktree_attempt(db: Session, git: Git, task_id: int) -> Iterator[_WorktreeAttempt]:
    """Yield the Worktree attempt of an opening, whose Worktree is discarded as the context ends,
    however it ends, unless it was kept or left.
    """
    attempt = _WorktreeAttempt(db, git, task_id)
    try:
        yield attempt
    finally:
        attempt.discard()


def _roll_back_and_store(db: Session, unstored: dict[int, ReportedConversation]) -> None:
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


def _stop_after_failed_opening(
    db: Session, host: SessionHost, task_id: int, identity: TaskIdentity
) -> bool:
    """Stop whatever Session an opening left that failed once it may have launched one, in a way
    the Session host doesn't answer for. Returns False if it may still be running. Never raises an
    `Exception`, as what made the opening fail is to be reported.

    The caller has the Project's turn, so no other request can have opened a Session for the Task.
    If its id has passed to a new Task, the Task was deleted, which ended this Session, and one
    there is now is the new Task's, and is left. That is read under the write lock, or without it
    if it can't be taken, as the Session is not to be left running for want of it.
    """
    try:
        db.rollback()  # what failed may have left a transaction that can't be gone on with
        try:
            lock_out_other_changes(db)  # no Task can get the id, and so a Session, meanwhile
        except Exception:
            logger.warning(
                "Could not lock the database before stopping the Session of %s",
                task_numbers.log_name(db.get_bind(), task_id),
                exc_info=True,
            )
            db.rollback()
        task = db.get(Task, task_id)
        if task is not None and not is_same_task(task, identity):
            return True
        return _stop_unwanted(db, host, task_id)
    except Exception:
        logger.exception(
            "Could not stop the Session of %s after its request failed",
            task_numbers.log_name(db.get_bind(), task_id),
        )
        return False
    finally:
        db.rollback()


def _log_left_worktree(worktree: NewWorktree) -> None:
    logger.warning(
        "The Worktree %s on the branch %s is left, though no Task has it, as a Session may "
        "still be running in it",
        worktree.path,
        worktree.branch,
    )


def _stop_unwanted(db: Session, host: SessionHost, task_id: int) -> bool:
    """Stop the Session of a request that failed once it may have opened one, whose own failure
    is to be reported. Returns whether it could be.
    """
    try:
        host.stop(task_id)
    except SessionHostError:
        logger.exception(
            "Could not stop the Session of %s after its request failed",
            task_numbers.log_name(db.get_bind(), task_id),
        )
        return False
    return True
