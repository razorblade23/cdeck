"""The rules for Sessions of Claude Code on Tasks (not to be confused with database sessions).

Which Sessions are live is asked of the Session host every time; the database holds no flag.
"""

import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Any

from sqlmodel import Session, col, select

from cdeck.agents.launcher import Launcher
from cdeck.board import now_holds
from cdeck.board.comments import read_comments_for_start
from cdeck.board.errors import RuleViolation, UpstreamFailure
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
from cdeck.board.starter_skills import is_offered
from cdeck.board.task_lookup import (
    TaskIdentity,
    get_same_task,
    get_task,
    identity_of,
    is_same_task,
)
from cdeck.board.tasks import move_into_now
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
    usage: Usage | None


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
            usage=live[task.id].usage,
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
) -> str:
    """What Claude is first told about a Task. `comments` are those of a Linked Task's Issue, None
    if they could not be read; a Local Task has none. With a `starter_skill`, the prompt invokes
    it, in the Agent's way, with all the rest as what the skill is given. It takes no more of
    the Comments than leaves it within what the Agent takes.

    It opens with fixed text or the skill's invocation, so a title is never read as a flag or
    subcommand of the Agent's.
    """
    invocation = "" if starter_skill is None else launcher.skill_invocation(starter_skill)
    parts = [f"{invocation}Task: {task.title}"]
    if task.issue_number is not None:
        parts.append(f"GitHub Issue #{task.issue_number}: {task.issue_url}")
    if task.body:
        parts.append(task.body)
    if task.issue_number is not None:
        # A title or body that can't be passed to `claude` is for the launch to refuse.
        taken = len("\n\n".join(parts).encode("utf-8", "surrogatepass"))
        parts += _comment_parts(comments, launcher.max_prompt_bytes - taken)
    return "\n\n".join(parts)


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
    it takes more than `room`, or holds what can't be passed to `claude`.
    """
    try:
        added = len(f"\n\n{part}".encode())
    except UnicodeEncodeError:
        return None
    return added if added <= room and "\0" not in part else None


@dataclass(frozen=True)
class _AsRequested:
    """How things stood when the user asked for a Session, before something slow was done."""

    column: str  # the Task's
    session_task_ids: frozenset[int]  # of the Project's Tasks that had a live Session


def _sessions_to_stop(
    db: Session,
    states: SessionStates,
    task: Task,
    project: Project,
    stop_other_session: bool,
    as_requested: _AsRequested | None,
) -> list[int]:
    """The ids of the Tasks whose Sessions must be stopped before the Task can have one.

    Refuses a second Session for the Task. With Parallel Sessions on, no other Session stands in
    the way, so none is to be stopped. With it off, refuses one for the Task's Project unless
    `stop_other_session` says to stop the Sessions it has. That doesn't cover a Session that was
    not there `as_requested`, which the user was never asked about.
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
    unconfirmed = [
        holder
        for holder in holders
        if not stop_other_session
        or (as_requested is not None and holder.id not in as_requested.session_task_ids)
    ]
    if unconfirmed:
        holder = unconfirmed[0]
        raise RuleViolation(
            "project_busy",
            f"Project {project.name!r} already has a Session, on the Task {holder.title!r}.",
            **holder_data(holder),
        )
    return [holder.id for holder in holders]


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


@dataclass(frozen=True)
class _Prepared:
    """What was made ready for a Session before any turn or lock was taken."""

    # Says, under the write lock, what the Session is to hold, or refuses the Task.
    choose_conversation: Callable[[Task], Conversation]
    # Given if making ready was slow, so that what changed meanwhile can be told apart.
    as_requested: _AsRequested | None = None


@dataclass(frozen=True)
class OpenOptions:
    """What the user chose for opening a Session, should the board or the Project be full."""

    swap_out_task_id: int | None = None
    swap_destination: str | None = None
    # Stop the Sessions other Tasks of the Project have, which only counts with Parallel Sessions
    # off.
    stop_other_session: bool = False


def _ensure_offered(db: Session, task: Task, starter_skill: str) -> None:
    """Refuse a skill that is not a Starter skill for the Task's Project."""
    if not is_offered(db, task.project_id, starter_skill):
        raise RuleViolation(
            "not_starter_skill",
            f"The skill {starter_skill!r} is not switched on as a Starter skill for this Project.",
            starter_skill=starter_skill,
        )


def start_session(
    db: Session,
    github: GitHub,
    host: SessionHost,
    launcher: Launcher,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    options: OpenOptions = OpenOptions(),
    starter_skill: str | None = None,
) -> Task:
    """Start: open a Session with a new conversation for a Task, which `starter_skill`, if given,
    opens. See `_open_session`.

    The skill must be a Starter skill for the Task's Project. Whether Claude Code still has it is
    not checked.

    The Comments of a Linked Task's Issue are read from GitHub first, which can take a while.
    """

    def prepare(asked_for: Task) -> _Prepared:
        issue_url = asked_for.issue_url
        comments = as_requested = None
        if asked_for.issue_number is not None:
            column, project_id = asked_for.column, asked_for.project_id
            live = read_states(host).live_task_ids
            holders = session_holders(db, project_id, live)
            as_requested = _AsRequested(column, frozenset(holder.id for holder in holders))
            comments = read_comments_for_start(db, github, task_id)

        def new_conversation(task: Task) -> Conversation:
            if starter_skill is not None:
                _ensure_offered(db, task, starter_skill)
            # The Task may have been linked or unlinked while GitHub was read.
            found = comments if task.issue_url == issue_url else None
            prompt = starting_prompt(launcher, task, found, starter_skill)
            return NewConversation(launcher.new_conversation_id(), prompt)

        return _Prepared(new_conversation, as_requested)

    return _open_session(db, host, launcher, git, changed, task_id, prepare, options)


def resume_session(
    db: Session,
    host: SessionHost,
    launcher: Launcher,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    options: OpenOptions = OpenOptions(),
) -> Task:
    """Resume: open a Session that continues a Task's last conversation. See `_open_session`."""
    return _open_session(
        db,
        host,
        launcher,
        git,
        changed,
        task_id,
        lambda _: _Prepared(_last_conversation),
        options,
    )


def _last_conversation(task: Task) -> Conversation:
    """The Task's last conversation, refusing a Task that has had none."""
    if task.conversation_id is None:
        raise RuleViolation(
            "nothing_to_resume",
            "There is nothing to Resume: this Task has no earlier conversation.",
            task_id=task.id,
        )
    return ResumedConversation(task.conversation_id)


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
    launcher: Launcher,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    prepare: Callable[[Task], _Prepared],
    options: OpenOptions,
) -> Task:
    """Open a Session for a Task, moving the Task into Now and storing its conversation's id.

    `prepare` is given the Task as first read, before any turn or lock is taken, so it is the place
    for what takes long. It returns what then says what the Session is to hold, and, if it was
    slow, how things stood before. A Task moved to another Column since then stays there, as one
    moved during the launch does, and a Session that another Task of the Project got since then is
    never stopped: the request is refused.

    The Session runs where `session_directory` says, which goes by the same reading of the Project,
    made under the write lock, as the check for other Sessions. A Worktree the Task needs and lacks,
    as when the directory of its own is gone, is made in the request's turn, which also keeps the
    Project's working directory as it is, but with no lock held, once no check refuses the request;
    then they are all made again. It becomes the Task's only if the request succeeds, and is
    removed otherwise.

    With Parallel Sessions off, a Project has room for one Session: with
    `options.stop_other_session`, one that another Task of the Project has is stopped first, and
    stays stopped if the launch then fails. The conversation it reports is read just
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

    Once the turn is over, whether or not the request succeeds, the Worktree of each Done Task
    whose Session it stopped, or that its Swap sent to Done, is removed if it can be (see
    `remove_done_worktree`, which `changed` is for).
    """
    asked_for = get_task(db, task_id)
    project_id = asked_for.project_id
    identity = identity_of(asked_for)  # a deleted Task's id is given out again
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
        as_requested = prepared.as_requested
        # Round again once a Worktree has been made, as anything may have changed meanwhile.
        while True:
            states = read_states(host)  # before the write lock, as the host may be slow
            lock_out_other_changes(db)
            # The same Task still, or the turn taken might be another Project's.
            get_same_task(db, task_id, identity)
            task, project = _openable_task(db, task_id)
            conversation = prepared.choose_conversation(task)
            if states.error is not None:
                raise _launch_failed(states.error)
            to_stop = _sessions_to_stop(
                db, states, task, project, options.stop_other_session, as_requested
            )
            column = task.column
            moved_since = as_requested is not None and column != as_requested.column
            enters_now = not moved_since and column != "now"
            swap = None
            if enters_now:
                # Moved only to find out whether it can be, and rolled back once the Session
                # is open.
                swap = move_into_now(
                    db,
                    task,
                    options.swap_out_task_id,
                    options.swap_destination,
                    agent_name=launcher.display_name,
                )
            db.flush()
            # Asked once a round, as a directory can disappear between two askings.
            needs_new = needs_new_worktree(project, task)
            # One made in the last round will do: the turn keeps the working directory.
            if not needs_new or worktree.made is not None:
                break
            as_requested = as_requested or _AsRequested(column, frozenset(to_stop))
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
                    host.launch(task_id, working_dir, conversation, on_open=give_up_lock)
                except SessionHostError as error:  # which leaves no Session behind
                    raise _launch_failed(str(error), error.output) from error
                except BaseException:  # anything else may leave one
                    give_up_lock()  # if the Session never opened, to take the lock anew
                    if not _stop_after_broken_launch(db, host, task_id, identity):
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
                    final_swap = move_into_now(
                        db,
                        task,
                        hold.swap_out_task_id,
                        options.swap_destination,
                        agent_name=launcher.display_name,
                    )
                task.conversation_id = conversation.id
                if adopted is not None:
                    task.worktree_path = adopted.path
                    task.worktree_branch = adopted.branch
                db.add(task)
                db.commit()
                if final_swap is not None and final_swap.done_task_id is not None:
                    to_tidy.append(final_swap.done_task_id)
                if adopted is not None:
                    worktree.keep()  # the Task's now
            except BaseException:  # an interrupt too must not leave the Session running
                # Under the write lock still, so no other request can be opening a Session.
                if not _stop_unwanted(host, task_id):
                    worktree.leave()
                db.rollback()
                raise
        finally:
            if hold is not None:
                now_holds.release(hold)
    db.refresh(task)
    return task


class _WorktreeAttempt:
    """The Worktree an opening makes for its Task, if it makes one. It becomes the Task's only if
    the opening succeeds; else it is discarded, unless a Session may still be running in it.
    """

    def __init__(self, db: Session, git: Git, task_id: int) -> None:
        self._db, self._git, self._task_id = db, git, task_id
        self.made: NewWorktree | None = None  # and not yet the Task's

    def make(self, project: Project, task: Task) -> None:
        """Make a Worktree for the Task, read under the write lock, which is given up: making one
        is slow, so no lock is held for it, and no transaction is open. Nothing of the database
        may be read between this and the next round of checks.
        """
        wanted = (project.working_dir, branch_name(task), task.worktree_branch, task.worktree_path)
        self._db.rollback()
        self.made = add_worktree(self._git, self._task_id, *wanted)

    def keep(self) -> None:
        """The Task has been given the Worktree, which is not to be discarded."""
        self.made = None

    def leave(self) -> None:
        """Leave the Worktree, which no Task has, as a Session may still be running in it."""
        if self.made is not None:
            _log_left_worktree(self.made)
            self.made = None

    def discard(self) -> None:
        if self.made is not None:
            self._db.rollback()  # nor is it removed under a lock
            self._git.discard_worktree(self.made)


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


def _stop_after_broken_launch(
    db: Session, host: SessionHost, task_id: int, identity: TaskIdentity
) -> bool:
    """Stop whatever Session a launch left that ended in a way the Session host doesn't answer
    for. Returns False if it may still be running. Never raises an `Exception`, as what ended the
    launch is to be reported.

    The caller has the Project's turn, so no other request can have opened a Session for the Task.
    If its id has passed to a new Task, the Task was deleted, which ended this Session, and one
    there is now is the new Task's, and is left.
    """
    try:
        lock_out_other_changes(db)  # no Task can get the id, and so a Session, meanwhile
        task = db.get(Task, task_id)
        if task is not None and not is_same_task(task, identity):
            return True
        return _stop_unwanted(host, task_id)
    except Exception:
        logger.exception(
            "Could not stop the Session of Task %s after its launch broke off", task_id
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


def _stop_unwanted(host: SessionHost, task_id: int) -> bool:
    """Stop the Session of a request that failed once it may have opened one, whose own failure
    is to be reported. Returns whether it could be.
    """
    try:
        host.stop(task_id)
    except SessionHostError:
        logger.exception("Could not stop the Session of Task %s after its request failed", task_id)
        return False
    return True
