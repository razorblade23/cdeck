from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime
from itertools import islice
from typing import Annotated, Any, NamedTuple, Self

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import object_session
from sqlmodel import Session, col, select

from cdeck.board import (
    blockers,
    claims,
    comments,
    finishing,
    ideas,
    labels,
    linking,
    note_marks,
    notes,
    sessions,
    sync,
    task_graph,
    task_lookup,
    task_source,
    task_tree,
    tasks,
    track_workflow,
    worktrees,
)
from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.blocker_choices import blocker_choices
from cdeck.board.caller_session import CallerSession
from cdeck.board.models import (
    AssessmentSource,
    BoardColumnName,
    ColumnName,
    HandoffNote,
    IssueState,
    Note,
    Project,
    Task,
    Track,
)
from cdeck.board.parent_choices import parent_choices
from cdeck.board.parent_rules import ChildrenAnswer, OnDeleting, below_for_deletion
from cdeck.board.priority import Priority, PrioritySource, of_tasks_now
from cdeck.board.projects import get_project
from cdeck.board.sessions import SessionStates
from cdeck.board.task_numbers import numbers_of
from cdeck.db import lock_out_other_changes
from cdeck.github import Comments
from cdeck.note_category import Category, CategoryOrPlain
from cdeck.routers import desk
from cdeck.routers.agent_rules import (
    agent_may,
    refuse_agent,
    refuse_agent_affecting_runs,
    user_only,
)
from cdeck.routers.deps import (
    AgentsDep,
    ChangedDep,
    GitDep,
    GitHubDep,
    LauncherDep,
    SessionDep,
    SessionHostDep,
    WipLimitDep,
)
from cdeck.routers.projects import SyncStatusRead
from cdeck.session_host import SessionHost, SessionState
from cdeck.workflows import queued_runs, suggestion, take_ons
from cdeck.workflows.models import Run, RunState
from cdeck.workflows.occupancy import unfinished_task_ids
from cdeck.workflows.run_lookup import latest_of_each_task
from cdeck.workflows.suggestion import SuggestionRead
from cdeck.workflows.take_ons import TakeOnState

router = APIRouter(tags=["tasks"])

WAITING = desk.WAITING_SESSION_STATES
IN_PROGRESS = ("queued", "running", "at_join")


class LabelRead(BaseModel):
    """One of cdeck's own Labels on a Task, as opposed to a label of its Issue."""

    name: str
    origin: labels.LabelOrigin  # who set it: you, an Agent, its Issue, or cdeck for a Run
    created_at: datetime
    run_id: int | None = None  # the Run that set it, for origin `cdeck`


class TaskChoiceRead(BaseModel):
    """A Task as a list names it: the Child Tasks of a Parent Task, or the Tasks to choose from."""

    id: int
    number: int
    title: str
    column: ColumnName


class ChildTaskRead(TaskChoiceRead):
    """A Child Task in the list of its Parent Task."""

    latest_run_state: RunState | None  # of its latest Run; None for a Task with no Run
    take_on: TakeOnState | None = None  # its Take on, while it is in Intake


class ChildProgress(BaseModel):
    done: int  # of the Parent Task's own Child Tasks, those in Done
    total: int


class InsideRead(BaseModel):
    """What a Parent Task's Card reveals of every Task below it, at any depth."""

    needs_you: int  # Tasks whose Session or latest Run waits on you
    live_sessions: int  # Tasks with a live Session
    runs_in_progress: int  # Tasks whose latest Run is Queued, Running or At a Join


class BlockerRead(BaseModel):
    """A Task as the blocker of another, or as what another waits on it for."""

    id: int
    number: int
    title: str
    column: ColumnName
    parent_id: int | None = None  # a Child Task in Later is Open, whichever Column it is stored in
    parent_number: int | None = None
    wontfix: bool  # it has the `wontfix` Label: in Done it was dropped, not carried out
    in_intake: bool  # it, or a Parent Task above it, is in Intake


class ClaimRead(BaseModel):
    """Whose Claim a Task is under: the Session on another (or its own) Task."""

    holder_task_id: int  # the Task whose Session holds it
    holder_task_number: int | None  # None if that Task is gone
    holder_title: str | None  # None if that Task is gone


class TaskRead(BaseModel):
    id: int
    number: int  # what `T-42` means, unique within the Project
    project_id: int
    title: str
    body: str | None
    column: ColumnName
    position: int
    taken_on_at: datetime | None  # None for a Task never taken on, as one in Intake
    # Where your Take on of it, or of a Parent Task that takes it along, stands, while it is in
    # Intake (ADR-0082); None if there is none.
    take_on: TakeOnState | None = None
    finished_at: datetime | None
    source_idea_id: int | None
    issue_number: int | None  # None for a Local Task
    issue_url: str | None
    issue_author: str | None  # who filed the Issue; None for a Local Task or a deleted account
    # Where the Task came from, as its Card in Intake says it: its Issue and who filed it, the Task
    # whose Run deferred the finding it was made of, or an Agent. None where none of these is known.
    source: str | None = None
    issue_state: IssueState | None = None  # as Sync last saw it; "closed" here and not in Done
    #   means a Parent Task's Issue closed with Child Tasks still open
    merged_pull_request_url: str | None = None  # the Pull request Sync saw merged for its branch
    labels: list[LabelRead] = []  # cdeck's own Labels, oldest first
    parent_id: int | None = None  # its Parent Task, in the same Project
    parent_number: int | None = None
    parent_title: str | None = None  # the title of its Parent Task
    ancestor_ids: list[int] = []  # every Task above it, the top one first
    ancestor_numbers: list[int] = []  # their numbers, in the same order
    ancestors: list[TaskChoiceRead] = []  # the same Tasks with their titles and Columns
    children: list[ChildTaskRead] = []  # its Child Tasks, oldest first
    child_progress: ChildProgress | None = None  # None for a Task with no Child Tasks
    inside: InsideRead | None = None  # None for a Task with no Child Tasks
    blocked_child_ids: list[int] = []  # of its Child Tasks, those that are Blocked
    blocked_child_numbers: list[int] = []  # their numbers, in the same order
    blocked_by: list[BlockerRead] = []  # every blocker, in Done or not, in the order they were made
    blocks: list[BlockerRead] = []  # the Tasks it is a blocker of
    blocked: bool = False  # some blocker is not in Done
    freed_by_wontfix: list[int] = []  # blockers in Done as `wontfix`, once nothing else blocks it
    freed_by_wontfix_numbers: list[int] = []  # their numbers, in the same order
    claim: ClaimRead | None = None  # the Claim on it that counts; none once its Session has ended
    created_at: datetime
    updated_at: datetime
    has_conversation: bool  # whether there is an earlier conversation to Resume
    agent: str  # the key of the Agent of the last conversation, or of the live Session
    has_session: bool | None  # None when the Sessions can't be queried
    # Joins the live Session from a terminal; None without one, or for a shared one.
    attach_command: str | None
    attach_blocked: str | None  # why a live Session has no attach command or Terminal
    # What the live Session reports; None without one, or while it has reported nothing.
    session_state: SessionState | None
    session_state_since: datetime | None  # when that state began; None without one
    handoff_note: HandoffNote | None  # None for a Task without one
    worktree_path: str | None  # the directory of its Worktree; None for a Task without one
    worktree_branch: str | None  # the branch that Worktree was made on; None without one
    # Whether the Task is Done and its Worktree was kept because it holds unfinished work.
    worktree_unfinished: bool
    pull_request_url: str | None  # the cached link to its Pull request; None for none known
    # The Assessment (ADR-0061): no Kind means an untriaged Task.
    kind: str | None
    effort: str | None
    areas: list[str]
    assessment_source: AssessmentSource | None  # None while untriaged
    assessment_run_id: int | None  # the Run that set it, when one did
    assessment_reason: str | None
    # The Track the Project's rules give the Assessment now, and the place of the rule that matched;
    # None for an untriaged Task. Worked out on every read, never stored.
    track: Track | None = None
    track_place: int | None = None
    track_awaits_dispatch: bool = False  # waiting for your ▷ Run; the Run that set it says why
    # The suggestion that waits for your Answer on the Task, or, for one in Done, the Close one you
    # accepted (ADR-0089); None otherwise.
    suggestion: SuggestionRead | None = None
    has_unfinished_run: bool = (
        False  # whether a Run of a Workflow on it is Queued, Running or At a Gate
    )
    # The Priority (ADR-0087) and where it comes from; where its unfinished Run is a Child Run,
    # both are that Run's. The Track of source `track` is `track`.
    priority: Priority
    priority_source: PrioritySource
    priority_parent_number: int | None = None  # the Parent Task's number, for source `parent`
    own_priority: Priority | None  # the one set on the Task itself

    @model_validator(mode="after")
    def _only_what_the_worktree_and_column_allow(self) -> Self:
        if self.worktree_path is None:
            self.worktree_branch = None
        if self.worktree_path is None or self.column != "done":
            self.worktree_unfinished = False
        return self


class NowTaskRead(TaskRead):
    project_name: str


class WipStatus(BaseModel):
    count: int
    target: int
    cap: int
    over_target: bool


class BoardRead(BaseModel):
    now: list[NowTaskRead]
    wip: WipStatus
    next: list[TaskRead]
    later: list[TaskRead]
    done: list[TaskRead]
    intake: list[TaskRead]  # the Cards of Intake, which is not one of the board's Columns
    done_total: int  # the Cards in the Project's Done, however many of them `done` gives
    done_limit: int  # how many of those Cards `done` gives unless all of Done is asked for
    blocked_total: int  # the Project's Blocked Tasks not in Done, Child Tasks always included
    open_idea_count: int
    sync_status: SyncStatusRead
    sessions_error: str | None  # why the Sessions can't be queried


class CommentRead(BaseModel):
    author: str | None  # the GitHub login; None once the account has been deleted
    created_at: datetime
    text: str


class CommentsRead(BaseModel):
    comments: list[CommentRead]  # those not hidden on GitHub, oldest first
    hidden_count: int

    @classmethod
    def from_read(cls, found: Comments) -> "CommentsRead":
        return cls(
            comments=[
                CommentRead(author=c.author, created_at=c.created_at, text=c.body)
                for c in found.visible
            ],
            hidden_count=found.hidden_count,
        )


class NoteRef(BaseModel):
    note_id: int
    task_id: int
    task_number: int


class SupersededRead(BaseModel):
    note_id: int | None  # the Note that superseded it; None where a Task did
    task_id: int  # the superseding Task, or the Task of the superseding Note
    task_number: int
    marked_by: note_marks.NoteAuthor
    marked_at: datetime


class NoteRead(BaseModel):
    id: int
    task_id: int
    task_number: int
    author: note_marks.NoteAuthor
    text: str
    created_at: datetime
    edited_at: datetime | None  # None until it is edited
    run_id: int | None = None  # the Run whose Task step wrote it, for cdeck's own
    category: Category | None  # None for a plain Note
    superseded: SupersededRead | None  # None for a current Note
    supersedes: list[NoteRef]  # the Notes this one superseded, current again once it is deleted


class NoteWrite(BaseModel):
    text: str
    category: CategoryOrPlain | None = None
    # Notes that the new one supersedes. If one can't be marked, nothing is saved.
    supersedes: list[int] | None = None


class NoteEdit(BaseModel):
    text: str
    text_from: str | None = None  # the text the edit began with
    category: CategoryOrPlain | None = None  # None leaves it, `plain` takes it off


class NoteMarkWrite(BaseModel):
    category: CategoryOrPlain | None = None  # None leaves it, `plain` takes it off
    superseded_by_note_id: int | None = None  # one of the two, or neither
    superseded_by_task_id: int | None = None
    current: bool | None = None  # true takes the Superseded mark off


class NotesComingBack(BaseModel):
    """The Superseded Notes that deleting a Task would make current again."""

    keep: list[NoteRef]  # where its Child Tasks are kept
    delete: list[NoteRef]  # where they are deleted with it


class TaskCreate(BaseModel):
    title: str
    body: str | None = None
    column: BoardColumnName = "later"
    swap_out_task_id: int | None = None
    swap_destination: BoardColumnName | None = None
    parent_id: int | None = None  # the Parent Task to create it under, of the same Project
    # What to do with the open Child Tasks of a Task the Swap sends to Done; the answer to the
    # refusal `children_open`.
    finish_children: ChildrenAnswer | None = None
    # Tasks of the same Project it waits on; any one refused refuses all.
    blocked_by: list[int] | None = None
    # The Queued Runs you agreed to start or Cancel, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


class ParentSet(BaseModel):
    parent_id: int | None  # None takes the Task out of its parent


class TaskMove(BaseModel):
    column: BoardColumnName
    position: int = Field(ge=0)
    swap_out_task_id: int | None = None
    swap_destination: BoardColumnName | None = None
    stop_session: bool = False  # with a move to Done, also stop the Task's Session
    # What to do with the open Child Tasks of the Task sent to Done, by this move or by its Swap;
    # the answer to the refusal `children_open`.
    finish_children: ChildrenAnswer | None = None
    # The Queued Runs you agreed to start or Cancel, the answer to the refusal `queued_runs`.
    runs_answered: list[int] | None = None


class TaskOpenSession(BaseModel):
    """What a Start and a Resume accept."""

    swap_out_task_id: int | None = None
    swap_destination: BoardColumnName | None = None
    finish_children: ChildrenAnswer | None = None  # as for a move that makes a Swap
    runs_answered: list[int] | None = None  # as for a move that makes a Swap
    # The Tasks whose Sessions the user confirmed stopping, should the Project be busy.
    stop_session_task_ids: list[int] = []


class TaskStart(TaskOpenSession):
    """What a Start accepts."""

    # The Starter skill that opens the conversation, by name; None for none.
    starter_skill: str | None = None
    # The id of the model to run with, one of the Launcher's; None for the Default model.
    model: str | None = None
    # The key of the installed Agent to run; None for the Default Agent.
    agent: str | None = None


class NewSession(TaskOpenSession):
    """What a New session accepts: the Agent and model a Start takes, but no Starter skill."""

    model: str | None = None
    agent: str | None = None


class HandoffNoteSet(BaseModel):
    text: str


class AssessmentSet(BaseModel):
    kind: str
    effort: str
    areas: list[str] = []
    reason: str | None = None


class PrioritySet(BaseModel):
    priority: Priority | None  # None takes the Task's own Priority off


class TaskLink(BaseModel):
    issue_number: int


class TaskUpdate(BaseModel):
    # The Project is deliberately absent: a Task stays in its Project for life.
    title: str | None = None
    body: str | None = None
    # Not a field of the Task: the body the edit of `body` began from, so that the path of a file
    # added since is kept. Without it, `body` replaces what is there.
    body_from: str | None = None


def _read_notes(db: Session, found: Sequence[Note]) -> list[NoteRead]:
    ids = [note.id for note in found]
    superseding = [n.superseded_by_note_id for n in found if n.superseded_by_note_id is not None]
    task_of = dict(
        db.exec(select(Note.id, Note.task_id).where(col(Note.id).in_(superseding))).all()
    )
    older = db.exec(
        select(Note).where(col(Note.superseded_by_note_id).in_(ids)).order_by(col(Note.id))
    ).all()
    numbers = numbers_of(
        db,
        [
            *(n.task_id for n in [*found, *older]),
            *(n.superseded_by_task_id for n in found),
            *task_of.values(),
        ],
    )

    def superseded(note: Note) -> SupersededRead | None:
        if not note_marks.is_superseded(note):
            return None
        task_id = note.superseded_by_task_id
        if note.superseded_by_note_id is not None:
            task_id = task_of[note.superseded_by_note_id]
        return SupersededRead(
            note_id=note.superseded_by_note_id,
            task_id=task_id,
            task_number=numbers[task_id],
            marked_by=note.superseded_marked_by,
            marked_at=note.superseded_at,
        )

    return [
        NoteRead(
            **note.model_dump(),
            task_number=numbers[note.task_id],
            superseded=superseded(note),
            supersedes=[
                _note_ref(old, numbers) for old in older if old.superseded_by_note_id == note.id
            ],
        )
        for note in found
    ]


def _note_ref(note: Note, numbers: dict[int, int]) -> NoteRef:
    return NoteRef(note_id=note.id, task_id=note.task_id, task_number=numbers[note.task_id])


def _derived_fields(
    task_id: int,
    conversation_id: str | None,
    states: SessionStates,
    has_unfinished_run: bool = False,
) -> dict[str, Any]:
    """What a response shows of a Task beyond what is stored."""
    return {
        "has_unfinished_run": has_unfinished_run,
        "has_conversation": conversation_id is not None,
        "has_session": states.has_session(task_id),
        "attach_command": states.attach_command(task_id),
        "attach_blocked": states.attach_blocked(task_id),
        **sessions.state_fields(states.reported.get(task_id)),
    }


def read_tasks(
    found: Sequence[Task], states: SessionStates, tree: task_tree.TaskTree | None = None
) -> list[TaskRead]:
    """Tasks as responses show them: what is stored, plus each one's Session and whether it has an
    unfinished Run. `tree` is one already read that has the Projects of all of them.
    """
    with_runs = _with_unfinished_runs(found)
    own_labels = _own_labels([task.id for task in found], found)
    in_tree = _tree_fields([(task.id, task.project_id) for task in found], found, states, tree)
    held = _claims_on(found, states)
    on_track = _tracks_of(found)
    came_from = _sources(found)
    priorities = _priorities_of(found)
    db = object_session(found[0]) if found else None
    suggested = suggestion.of_tasks(db, found) if isinstance(db, Session) else {}
    return [
        TaskRead(
            # Read one by one, which reloads a Task expired by a commit.
            **{name: getattr(task, name) for name in Task.model_fields if name != "priority"},
            own_priority=task.priority,
            **priorities[task.id],
            take_on=take_ons.state_of(db, task) if isinstance(db, Session) else None,
            labels=own_labels[task.id],
            **in_tree[task.id],
            claim=held.get(task.id),
            source=came_from.get(task.id),
            suggestion=suggested.get(task.id),
            **on_track.get(task.id, {}),
            handoff_note=task.handoff_note,
            **_derived_fields(task.id, task.conversation_id, states, task.id in with_runs),
        )
        for task in found
    ]


def _tracks_of(found: Sequence[Task]) -> dict[int, dict[str, Any]]:
    """The Track and the place of its rule for each triaged Task, worked out from its Project's
    rules now.
    """
    db = object_session(found[0]) if found else None
    if not isinstance(db, Session):
        return {}
    triaged = [task for task in found if task.assessment is not None]
    projects = (
        {
            p.id: p
            for p in db.exec(
                select(Project).where(col(Project.id).in_({t.project_id for t in triaged}))
            )
        }
        if triaged
        else {}
    )
    result: dict[int, dict[str, Any]] = {}
    for task in triaged:
        routed = track_workflow.routed(task, projects[task.project_id])
        assert routed is not None
        result[task.id] = {"track": routed.track.name, "track_place": routed.place}
    return result


def _priorities_of(found: Sequence[Task]) -> dict[int, dict[str, Any]]:
    db = object_session(found[0]) if found else None
    if not isinstance(db, Session):
        return {}
    return {
        task_id: {
            "priority": given.priority,
            "priority_source": given.source,
            "priority_parent_number": given.parent_number,
        }
        for task_id, given in of_tasks_now(db, [task.id for task in found]).items()
    }


def _sources(found: Sequence[Task]) -> dict[int, str]:
    db = object_session(found[0]) if found else None
    return task_source.of(db, found) if isinstance(db, Session) else {}


def _claims_on(found: Sequence[Task], states: SessionStates) -> dict[int, ClaimRead]:
    db = object_session(found[0]) if found else None
    if not isinstance(db, Session):
        return {}
    # Claims are held while the Sessions can't be queried.
    keys = None if states.error is not None else dict(states.keys)
    return {
        task_id: ClaimRead(
            holder_task_id=c.holder_task_id,
            holder_task_number=c.holder_task_number,
            holder_title=c.holder_title,
        )
        for task_id, c in claims.read_claims(db, [t.id for t in found], keys).items()
    }


def _own_labels(task_ids: Sequence[int], found: Sequence[Task]) -> dict[int, list[LabelRead]]:
    db = object_session(found[0]) if found else None
    if not isinstance(db, Session):
        return {task_id: [] for task_id in task_ids}
    return {
        task_id: [
            LabelRead(name=x.name, origin=x.origin, created_at=x.created_at, run_id=x.run_id)
            for x in rows
        ]
        for task_id, rows in labels.read_labels(db, task_ids).items()
    }


def _tree_fields(
    ids: Sequence[tuple[int, int]],
    found: Sequence[Task],
    states: SessionStates,
    tree: task_tree.TaskTree | None = None,
) -> dict[int, dict[str, Any]]:
    """Where each of the Tasks (id, project id) stands in its tree: one read for the whole lot."""
    db = object_session(found[0]) if found else None
    if not isinstance(db, Session):
        return {task_id: {} for task_id, _ in ids}
    projects = {project_id for _, project_id in ids}
    tree = tree or task_tree.TaskTree.load(db, projects)
    waits = blockers.Blockers.load(db, projects, tree)
    below = {d for task_id, _ in ids for d in tree.descendants(task_id)}
    latest_runs = _latest_runs_of(db, below)
    needs_you = {
        i
        for i, run in latest_runs.items()
        if desk.needs_you(run.state, run.cancelled_by, run.column)
    }
    in_progress = {i for i, run in latest_runs.items() if run.state in IN_PROGRESS}
    needs_you |= {
        task_id for task_id, reported in states.reported.items() if reported.state in WAITING
    }
    # A Child Task in Intake shows the state of its Take on, which is worked out from the whole
    # Task: those are read together here.
    in_intake = {c.id for i, _ in ids for c in tree.children(i) if c.column == "intake"}
    stored = (
        {t.id: t for t in db.exec(select(Task).where(col(Task.id).in_(in_intake)))}
        if in_intake
        else {}
    )
    fields: dict[int, dict[str, Any]] = {}
    for task_id, _ in ids:
        progress = tree.progress(task_id)
        inside = tree.inside(task_id, needs_you, states.live_task_ids, in_progress)
        parent = tree.parent(task_id)
        ancestors = [a for a in (tree.node(i) for i in tree.ancestors(task_id)) if a]
        blocked_children = [c for c in tree.children(task_id) if waits.is_blocked(c.id)]
        freed_by = waits.freed_by_wontfix(task_id)
        fields[task_id] = {
            "parent_number": parent and parent.number,
            "parent_title": parent and parent.title,
            "ancestor_ids": [a.id for a in ancestors],
            "ancestor_numbers": [a.number for a in ancestors],
            "ancestors": [_choice_read(a) for a in ancestors],
            "children": [
                _child_read(db, c, latest_runs.get(c.id), stored.get(c.id))
                for c in tree.children(task_id)
            ],
            "child_progress": progress and ChildProgress(done=progress.done, total=progress.total),
            "inside": inside and InsideRead(**asdict(inside)),
            "blocked_child_ids": [c.id for c in blocked_children],
            "blocked_child_numbers": [c.number for c in blocked_children],
            "blocked_by": [_blocker_read(b) for b in waits.blockers_of(task_id)],
            "blocks": [_blocker_read(b) for b in waits.blocks(task_id)],
            "blocked": waits.is_blocked(task_id),
            "freed_by_wontfix": [b.id for b in freed_by],
            "freed_by_wontfix_numbers": [b.number for b in freed_by],
        }
    return fields


class _LatestRun(NamedTuple):
    """What is used of a Task's latest Run, which has far more stored than that, and of the Task."""

    state: RunState
    cancelled_by: str | None
    column: str


def _latest_runs_of(db: Session, task_ids: set[int]) -> dict[int, _LatestRun]:
    """The latest Run of each of these Tasks that has one, in one read."""
    if not task_ids:
        return {}
    latest = latest_of_each_task(task_ids)
    rows = db.exec(
        select(Run.task_id, Run.state, Run.cancelled_by, Task.column)
        .join(latest, latest.c.id == col(Run.id))
        .join(Task, col(Task.id) == col(Run.task_id))
    )
    return {task_id: _LatestRun(*used) for task_id, *used in rows}


def _choice_read(task: task_tree.Node | Task) -> TaskChoiceRead:
    return TaskChoiceRead(id=task.id, number=task.number, title=task.title, column=task.column)


def _child_read(
    db: Session, child: task_tree.Node, latest: _LatestRun | None, stored: Task | None
) -> ChildTaskRead:
    state = latest.state if latest else None
    return ChildTaskRead(
        **_choice_read(child).model_dump(),
        latest_run_state=state,
        take_on=take_ons.state_of(db, stored) if stored else None,
    )


def _blocker_read(blocker: blockers.Blocker) -> BlockerRead:
    return BlockerRead(
        id=blocker.id,
        number=blocker.number,
        parent_number=blocker.parent_number,
        title=blocker.title,
        column=blocker.column,  # type: ignore[arg-type]
        parent_id=blocker.parent_id,
        wontfix=blocker.wontfix,
        in_intake=blocker.in_intake,
    )


def _with_unfinished_runs(found: Sequence[Task]) -> set[int]:
    db = object_session(found[0]) if found else None
    return unfinished_task_ids(db) if isinstance(db, Session) else set()


def _read_task(task: Task, host: SessionHost) -> TaskRead:
    return read_tasks([task], sessions.read_states(host))[0]


def read_task_by_id(session: Session, host: SessionHost, task_id: int) -> TaskRead:
    """The Task as a response shows it, for a route that changed it and answers with it."""
    return _read_task(tasks.get_task(session, task_id), host)


@router.get("/projects/{project_id}/board", response_model=BoardRead)
def read_board(
    project_id: int,
    session: SessionDep,
    host: SessionHostDep,
    wip_limit: WipLimitDep,
    all_done: bool = False,
    with_children: bool = False,  # also the Child Tasks that have no Card, as `cdeck task` needs
):
    board = tasks.read_board(session, project_id, all_done, with_children, wip_limit=wip_limit)
    open_idea_count = ideas.count_open(session, project_id)
    sync_status = sync.read_status(session, project_id)
    states = sessions.read_states(host)
    # Read as one lot, so that what they need is queried once and not once for each Column.
    stored = board.columns
    read = iter(read_tasks([t for c in stored.values() for t in c], states, board.tree))
    columns: dict[str, list[Any]] = {
        column: list(islice(read, len(found))) for column, found in stored.items()
    }
    columns["now"] = [
        {**task.model_dump(), "project_name": board.project_names[task.project_id]}
        for task in columns["now"]
    ]
    return {
        **columns,
        "wip": board.wip,
        "done_total": board.done_total,
        "done_limit": board.done_limit,
        "blocked_total": board.blocked_total,
        "open_idea_count": open_idea_count,
        "sync_status": sync_status,
        "sessions_error": states.error,
    }


@router.post(
    "/projects/{project_id}/tasks",
    response_model=TaskRead,
    status_code=201,
    dependencies=[agent_may("it may create Tasks, though not in Now")],
)
def create_task(
    project_id: int,
    body: TaskCreate,
    session: SessionDep,
    host: SessionHostDep,
    launcher: LauncherDep,
    git: GitDep,
    changed: ChangedDep,
    author: RequestAuthor,
    wip_limit: WipLimitDep,
):
    if body.column in ("now", "done"):
        refuse_agent(author, f"create a Task in {body.column.capitalize()}")
    task = tasks.create_task(
        session,
        host,
        git,
        changed,
        project_id,
        body.title,
        body.body,
        body.column,
        body.swap_out_task_id,
        body.swap_destination,
        agent_name=launcher.display_name,
        wip_limit=wip_limit,
        parent_id=body.parent_id,
        finish_children=body.finish_children,
        blocked_by=body.blocked_by or (),
        runs_answered=body.runs_answered,
        author=author,
    )
    return _read_task(task, host)


@router.get("/projects/{project_id}/tasks", response_model=list[TaskRead])
def list_tasks(
    project_id: int,
    session: SessionDep,
    host: SessionHostDep,
    parent_id: int | None = None,
    ready: bool = False,
    column: Annotated[list[ColumnName] | None, Query()] = None,
):
    """The Project's Tasks in the order they were made, Child Tasks included. `parent_id` keeps
    the direct Child Tasks of that Task. `ready` keeps those that can be picked up: not in Done,
    not Blocked, not a Parent Task with open Child Tasks, and not Claimed, with a live Session
    or with an unfinished Run.
    """
    found = task_graph.list_tasks(
        session, project_id, parent_id=parent_id, ready=ready, columns=column, host=host
    )
    return read_tasks(found, sessions.read_states(host))


@router.get("/projects/{project_id}/tasks/by-number/{number}", response_model=TaskRead)
def get_task_by_number(project_id: int, number: int, session: SessionDep, host: SessionHostDep):
    """The Project's Task with this number, or `task_not_found`: a number is never read as an id.
    Show the number the answer gives, not the one asked for.
    """
    get_project(session, project_id)
    task = task_lookup.get_task_by_number(session, project_id, number)
    return _read_task(tasks.read_task(session, task.id), host)


@router.get("/tasks/{task_id}", response_model=TaskRead)
def get_task(task_id: int, session: SessionDep, host: SessionHostDep):
    return _read_task(tasks.read_task(session, task_id), host)


@router.get("/tasks/{task_id}/comments", response_model=CommentsRead)
def get_comments(task_id: int, session: SessionDep, github: GitHubDep):
    return CommentsRead.from_read(comments.read_comments(session, github, task_id))


@router.get("/tasks/{task_id}/notes", response_model=list[NoteRead])
def get_notes(task_id: int, session: SessionDep):
    return _read_notes(session, notes.list_notes(session, task_id))


@router.post(
    "/tasks/{task_id}/notes",
    response_model=NoteRead,
    status_code=201,
    dependencies=[agent_may("it may add Notes")],
)
def add_note(task_id: int, body: NoteWrite, session: SessionDep, author: RequestAuthor):
    note = notes.add_note(
        session,
        task_id,
        body.text,
        author,
        category=body.category,
        supersedes=body.supersedes or (),
    )
    return _read_notes(session, [note])[0]


@router.get("/tasks/{task_id}/notes-coming-back", response_model=NotesComingBack)
def notes_coming_back(task_id: int, session: SessionDep):
    task = tasks.read_task(session, task_id)
    tree = task_tree.TaskTree.load(session, [task.project_id])
    keep = note_marks.coming_back(session, task_ids=[task_id])
    delete = note_marks.coming_back(session, task_ids=[task_id, *tree.descendants(task_id)])
    numbers = numbers_of(session, [note.task_id for note in [*keep, *delete]])
    return NotesComingBack(
        keep=[_note_ref(note, numbers) for note in keep],
        delete=[_note_ref(note, numbers) for note in delete],
    )


@router.get("/notes/{note_id}", response_model=NoteRead)
def get_note(note_id: int, session: SessionDep):
    return _read_notes(session, [notes.read_note(session, note_id)])[0]


@router.patch(
    "/notes/{note_id}/mark",
    response_model=NoteRead,
    dependencies=[agent_may("it may mark Notes, within the rules of board.note_marks")],
)
def mark_note(note_id: int, body: NoteMarkWrite, session: SessionDep, author: RequestAuthor):
    note = notes.mark_note(
        session,
        note_id,
        author,
        category=body.category,
        superseded_by_note_id=body.superseded_by_note_id,
        superseded_by_task_id=body.superseded_by_task_id,
        current=bool(body.current),
    )
    return _read_notes(session, [note])[0]


@router.patch(
    "/notes/{note_id}",
    response_model=NoteRead,
    dependencies=[user_only("edit a Note")],
)
def edit_note(note_id: int, body: NoteEdit, session: SessionDep):
    note = notes.edit_note(session, note_id, body.text, body.text_from, body.category)
    return _read_notes(session, [note])[0]


@router.delete("/notes/{note_id}", status_code=204, dependencies=[user_only("delete a Note")])
def delete_note(note_id: int, session: SessionDep):
    notes.delete_note(session, note_id)
    return Response(status_code=204)


@router.patch(
    "/tasks/{task_id}",
    response_model=TaskRead,
    dependencies=[agent_may("it may edit a Local Task's text")],
)
def update_task(task_id: int, body: TaskUpdate, session: SessionDep, host: SessionHostDep):
    changes = body.model_dump(exclude_unset=True, exclude={"body_from"})
    # title is required; an explicit null only means something for body.
    changes = {k: v for k, v in changes.items() if v is not None or k == "body"}
    task = tasks.update_task(session, task_id, changes, body_from=body.body_from)
    return _read_task(task, host)


@router.get("/tasks/{task_id}/parent-choices", response_model=list[TaskChoiceRead])
def get_parent_choices(task_id: int, session: SessionDep):
    """Every open Task of the Task's Project that may be its parent: not one under it, nor one
    that the rule for blockers refuses.
    """
    return [_choice_read(c) for c in parent_choices(session, tasks.read_task(session, task_id))]


@router.get("/tasks/{task_id}/blocker-choices", response_model=list[TaskChoiceRead])
def get_blocker_choices(task_id: int, session: SessionDep):
    """The Tasks of the Task's Project to offer as its blocker: every one not in Done that may be
    one, so not itself, one above or below it, one it is Blocked by already, nor one that would
    make them Blocked by each other.
    """
    return [_choice_read(c) for c in blocker_choices(session, tasks.read_task(session, task_id))]


@router.put(
    "/tasks/{task_id}/parent",
    response_model=TaskRead,
    dependencies=[agent_may("it may set parents; `set_parent` refuses a part")],
)
def set_parent(
    task_id: int,
    body: ParentSet,
    session: SessionDep,
    host: SessionHostDep,
    author: RequestAuthor,
):
    task = tasks.set_parent(session, task_id, body.parent_id, author=author)
    return _read_task(task, host)


@router.put(
    "/tasks/{task_id}/handoff-note",
    response_model=TaskRead,
    dependencies=[user_only("write a Handoff note")],
)
def set_handoff_note(task_id: int, body: HandoffNoteSet, session: SessionDep, host: SessionHostDep):
    return _read_task(tasks.set_handoff_note(session, task_id, body.text), host)


@router.put(
    "/tasks/{task_id}/assessment",
    response_model=TaskRead,
    dependencies=[user_only("set an Assessment")],
)
def set_assessment(task_id: int, body: AssessmentSet, session: SessionDep, host: SessionHostDep):
    """Set or change the Assessment as your own act. Refused while the Task has an unfinished Run.
    The Track follows from the Project's rules: there is no way to set it.
    """
    task = tasks.set_assessment(session, task_id, body.kind, body.effort, body.areas, body.reason)
    return _read_task(task, host)


@router.delete(
    "/tasks/{task_id}/assessment",
    response_model=TaskRead,
    dependencies=[user_only("clear an Assessment")],
)
def clear_assessment(task_id: int, session: SessionDep, host: SessionHostDep):
    """Clear the Assessment, which leaves the Task untriaged."""
    return _read_task(tasks.clear_assessment(session, task_id), host)


@router.put(
    "/tasks/{task_id}/priority",
    response_model=TaskRead,
    dependencies=[user_only("set a Priority")],
)
def set_priority(task_id: int, body: PrioritySet, session: SessionDep, host: SessionHostDep):
    """Set the Task's own Priority, or take it off with null. It changes neither the Assessment nor
    the Track, and it is allowed while the Task has an unfinished Run.
    """
    return _read_task(tasks.set_priority(session, task_id, body.priority), host)


@router.delete("/tasks/{task_id}", status_code=204, dependencies=[user_only("delete a Task")])
def delete_task(
    task_id: int,
    session: SessionDep,
    host: SessionHostDep,
    git: GitDep,
    stop_session: bool = False,
    discard_unfinished: bool = False,  # delete it even if its Worktree holds unfinished work
    children: OnDeleting = "keep",  # "delete" deletes the Tasks below it too
    # The Runs you agreed to start, the answer to the refusal `queued_runs`, given once for each.
    runs_answered: Annotated[list[int] | None, Query()] = None,
):
    """A deletion that would start a Queued Run on a Task that stays, for the Task or one deleted
    with it, is refused with `queued_runs` until you answer with every such Run in
    `runs_answered`. Nothing is changed by the refusal.
    """
    lock_out_other_changes(session)  # what the Runs wait for must not change before it is asked
    task = tasks.get_task(session, task_id)
    below = below_for_deletion(session, task) if children == "delete" else []
    act = queued_runs.Act(tasks_deleted=(task_id, *(n.id for n in below)))
    queued_runs.check_answered(
        queued_runs.affected(session, task.project_id, act),
        runs_answered,
        f"Deleting T-{task.number}" + (" and the Tasks below it" if below else ""),
    )
    tasks.delete_task(session, host, git, task_id, stop_session, discard_unfinished, children)
    return Response(status_code=204)


@router.delete(
    "/tasks/{task_id}/worktree",
    response_model=TaskRead,
    dependencies=[user_only("remove a Worktree")],
)
def remove_worktree(
    task_id: int,
    session: SessionDep,
    host: SessionHostDep,
    git: GitDep,
    discard_unfinished: bool = False,  # remove it even if it holds unfinished work
):
    worktrees.remove_worktree(session, host, git, task_id, discard_unfinished=discard_unfinished)
    return _read_task(tasks.get_task(session, task_id), host)


@router.post(
    "/tasks/{task_id}/link",
    response_model=TaskRead,
    dependencies=[user_only("Link a Task to an Issue")],
)
def link_task(
    task_id: int, body: TaskLink, session: SessionDep, github: GitHubDep, host: SessionHostDep
):
    task = linking.link_task(session, github, host, task_id, body.issue_number)
    return _read_task(task, host)


@router.post(
    "/tasks/{task_id}/move",
    response_model=TaskRead,
    dependencies=[agent_may("it may move between Later and Next, which the route checks")],
)
def move_task(
    task_id: int,
    body: TaskMove,
    session: SessionDep,
    host: SessionHostDep,
    launcher: LauncherDep,
    git: GitDep,
    changed: ChangedDep,
    author: RequestAuthor,
    wip_limit: WipLimitDep,
):
    if body.column == "now":
        refuse_agent(author, "move a Task into Now")
    if author is Author.AGENT:
        in_column = tasks.read_task(session, task_id).column
        if in_column in ("now", "done"):
            refuse_agent(
                author,
                f"move a Task that is in {in_column.capitalize()}; "
                "it moves between Later and Next only",
            )
    if body.column == "done":
        refuse_agent(author, "move a Task to Done by moving it; finish it with `cdeck task finish`")
    task = tasks.move_task(
        session,
        host,
        git,
        changed,
        task_id,
        body.column,
        body.position,
        body.swap_out_task_id,
        body.swap_destination,
        body.stop_session,
        body.finish_children,
        agent_name=launcher.display_name,
        wip_limit=wip_limit,
        runs_answered=body.runs_answered,
    )
    return _read_task(task, host)


class TaskFinish(BaseModel):
    wontfix: bool = False
    # What to do with open Child Tasks, which only you may say; an Agent is refused instead.
    children: ChildrenAnswer | None = None
    # The Queued Runs you agreed to start or Cancel, the answer to the refusal `queued_runs`;
    # an Agent's is ignored.
    runs_answered: list[int] | None = None


@router.post(
    "/tasks/{task_id}/finish",
    response_model=TaskRead,
    dependencies=[agent_may("it may finish a Task")],
)
def finish_task(
    task_id: int,
    body: TaskFinish,
    session: SessionDep,
    host: SessionHostDep,
    git: GitDep,
    changed: ChangedDep,
    author: RequestAuthor,
    caller_session: CallerSession,
):
    """Your finish that starts or Cancels a Queued Run is refused with `queued_runs` until you
    answer with every such Run in `runs_answered`. An Agent's that Cancels one, finishing as
    `wontfix` or a Task that carries it, is refused with `agent_forbidden`; its plain finish never
    asks, as it frees only the Runs a Task with no branch, or with merged work, held.
    """
    if author is Author.AGENT:
        _refuse_agent_dropping_blocker(session, task_id, body.wontfix)
    task = finishing.finish_task(
        session,
        host,
        git,
        changed,
        task_id,
        wontfix=body.wontfix,
        children=body.children,
        author=author,
        caller_session=caller_session,
        runs_answered=None if author is Author.AGENT else body.runs_answered,
    )
    return _read_task(task, host)


def _refuse_agent_dropping_blocker(session: Session, task_id: int, wontfix: bool) -> None:
    """Refuse an Agent's finish that Cancels Queued Runs by putting a blocker in Done as
    `wontfix`, whether it gives the Label or the Task carries it already (ADR-0039).
    """
    lock_out_other_changes(session)  # what the Runs wait for must not change before it's saved
    task = tasks.read_task(session, task_id)
    act = queued_runs.Act(
        done_by_you=(task_id,) if task.column != "done" else (),
        wontfix_added=(task_id,) if wontfix else (),
    )
    if not (act.done_by_you or act.wontfix_added):
        return
    # Only the Cancels: the Runs an Agent's finish frees are freed by the Unmerged rule alone.
    runs = queued_runs.affected(session, task.project_id, act)
    cancels = [r for r in runs if r.effect == "cancel"]
    what = (
        f"finish T-{task.number} as wontfix"
        if wontfix
        else f"finish T-{task.number}, which is wontfix"
    )
    refuse_agent_affecting_runs(Author.AGENT, what, cancels)


@router.post(
    "/tasks/{task_id}/stop", response_model=TaskRead, dependencies=[user_only("stop a Session")]
)
def stop_session(
    task_id: int, session: SessionDep, host: SessionHostDep, git: GitDep, changed: ChangedDep
):
    task = sessions.stop_session(session, host, git, changed, task_id)
    return _read_task(task, host)


@router.post(
    "/tasks/{task_id}/start",
    response_model=TaskRead,
    dependencies=[user_only("move a Task into Now by starting a Session")],
)
def start_session(
    task_id: int,
    body: TaskStart,
    session: SessionDep,
    github: GitHubDep,
    host: SessionHostDep,
    agents: AgentsDep,
    git: GitDep,
    changed: ChangedDep,
    wip_limit: WipLimitDep,
):
    options = sessions.OpenOptions(**body.model_dump(exclude={"starter_skill", "model", "agent"}))
    task = sessions.start_session(
        session,
        github,
        host,
        agents,
        git,
        changed,
        task_id,
        options,
        starter_skill=body.starter_skill,
        model=body.model,
        agent=body.agent,
        wip_limit=wip_limit,
    )
    return _read_task(task, host)


@router.post(
    "/projects/{project_id}/new-session",
    response_model=TaskRead,
    status_code=201,
    dependencies=[user_only("move a Task into Now with a new Session")],
)
def new_session(
    project_id: int,
    body: NewSession,
    session: SessionDep,
    host: SessionHostDep,
    agents: AgentsDep,
    git: GitDep,
    changed: ChangedDep,
    wip_limit: WipLimitDep,
):
    options = sessions.OpenOptions(**body.model_dump(exclude={"model", "agent"}))
    task = sessions.new_session(
        session,
        host,
        agents,
        git,
        changed,
        project_id,
        options,
        model=body.model,
        agent=body.agent,
        wip_limit=wip_limit,
    )
    return _read_task(task, host)


@router.post(
    "/tasks/{task_id}/resume",
    response_model=TaskRead,
    dependencies=[user_only("move a Task into Now by resuming a Session")],
)
def resume_session(
    task_id: int,
    body: TaskOpenSession,
    session: SessionDep,
    host: SessionHostDep,
    agents: AgentsDep,
    git: GitDep,
    changed: ChangedDep,
    wip_limit: WipLimitDep,
):
    options = sessions.OpenOptions(**body.model_dump())
    task = sessions.resume_session(
        session, host, agents, git, changed, task_id, options, wip_limit=wip_limit
    )
    return _read_task(task, host)
