import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel
from sqlalchemy import Index, event, select, text, update
from sqlmodel import JSON, AutoString, Column, Field, SQLModel

from cdeck.board.built_in_kinds import with_built_ins
from cdeck.board.priority import Priority
from cdeck.board.routing import (
    Assessment,
    TrackRule,
    never_matches,
    new_project_tracks,
    rules_from_json,
    rules_to_json,
)

ColumnName = Literal["intake", "now", "next", "later", "done"]
COLUMNS: tuple[ColumnName, ...] = get_args(ColumnName)
# The Columns the Board lists, and the only ones you can put a Task in by hand (ADR-0082).
BoardColumnName = Literal["now", "next", "later", "done"]
BOARD_COLUMNS: tuple[BoardColumnName, ...] = get_args(BoardColumnName)
IssueState = Literal["open", "closed"]
# A Track's name (ADR-0061): the name of a rule in a Project's list (`board.routing`).
Track = str
# What set a Task's Assessment: Triage, a later Run revising it (escalation), or you.
AssessmentSource = Literal["triage", "escalation", "you"]


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(moment: datetime) -> datetime:
    """The moment with its zone: SQLite hands times back without one, having saved them as UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    working_dir: str
    github_repo: str | None = None
    archived: bool = False
    # The number the next new Task of the Project takes: see `_number_new_task`, which alone
    # moves it on. It only rises, so no number is given out again after its Task is deleted.
    next_task_number: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    parallel_sessions: bool = False  # the Parallel Sessions switch
    merge_method: str = "merge"  # how Merge merges: merge, squash or rebase (ADR-0042)
    # Whether a Run's Merge step may merge without you; off until you say so (ADR-0042).
    merge_without_you: bool = False
    # Whether a Merge step (ADR-0042) and your press of Merge (ADR-0086) wait for the checks of the
    # commit they merge.
    wait_for_checks: bool = True
    colour: str | None = None  # `#rrggbb` the user chose; none: the automatic one, by id
    # The Workflow (file id) picked for Triage (ADR-0026). Whether a pick is usable is read afresh
    # from its file whenever a Run would begin.
    triage_workflow: str | None = None
    # The Project's Tracks (ADR-0061), in order: a rule each, as `board.routing` keeps them.
    tracks: list[dict[str, Any]] = Field(
        default_factory=lambda: rules_to_json(new_project_tracks()),
        sa_column=Column(JSON, nullable=False, server_default="[]"),
    )
    # The Project's Areas (ADR-0061), in order: `{"name", "description"}` each.
    areas: list[dict[str, str]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, server_default="[]")
    )
    # The Project's Kinds (ADR-0064) as saved (`board.kinds`): `{"name", "description"}` each, the
    # description of a built-in one null while it is the shipped one. Read them as `kinds`.
    stored_kinds: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column("kinds", JSON, nullable=False, server_default="[]"),
    )
    # Left when a Workflow file renamed or deleted through the web emptied a pick; it stays until
    # the Tracks or the Triage pick are next saved.
    track_pick_warning: str | None = None
    # The Workflow (file id) last chosen for Run children in this Project, offered first next time
    # (ADR-0037).
    run_children_workflow: str | None = None
    # Sync status: the last Sync that succeeded, and the latest one's error if it failed.
    last_synced_at: datetime | None = None
    last_sync_error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def kinds(self) -> list[dict[str, Any]]:
        """The Project's Kinds, in order: `name`, `description` and `built_in` each."""
        return with_built_ins(self.stored_kinds)

    @property
    def track_rules(self) -> list[TrackRule]:
        """The Project's Tracks as rules."""
        return rules_from_json(self.tracks)

    @property
    def lists_version(self) -> str:
        """A short hash of the Project's Kinds, Areas and Tracks as read, which no other setting
        changes: a Draft of the lists written against another one is stale.
        """
        read = [self.kinds, self.areas, rules_to_json(self.track_rules)]
        text = json.dumps(read, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    @property
    def tracks_never_match(self) -> list[dict[str, int]]:
        """The rules that can never match, each as its place and the place of the rule above that
        catches all it would: a warning for Edit project, not a refusal.
        """
        return [
            {"place": found.place, "caught_by": found.caught_by}
            for found in never_matches(self.track_rules)
        ]


class Dismissal(SQLModel, table=True):
    """An Issue the user dismissed: Sync never brings it back to this Project's board."""

    project_id: int = Field(foreign_key="project.id", primary_key=True)
    issue_number: int = Field(primary_key=True)


class StarterSkill(SQLModel, table=True):
    """A skill of an Agent switched on as a Starter skill: for one Project, or with none,
    globally. The same name can be one for each Agent.
    """

    __table_args__ = (
        # Two indexes, as SQLite takes no two empty `project_id`s for the same.
        Index(
            "ix_starterskill_global_name",
            "agent",
            "name",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
        ),
        Index("ix_starterskill_project_name", "project_id", "agent", "name", unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    project_id: int | None = Field(default=None, foreign_key="project.id")
    agent: str = "claude-code"  # the key of the Agent whose skill it is
    name: str


class VapidKeyPair(SQLModel, table=True):
    """cdeck's VAPID key pair, with which it signs what it sends by web push. There is one."""

    id: int | None = Field(default=None, primary_key=True)
    private_key: str
    public_key: str


class PushSubscription(SQLModel, table=True):
    """A browser enabled for Notifications: where to reach it by web push, and its keys."""

    endpoint: str = Field(primary_key=True)  # the push address, a secret: never logged in full
    p256dh: str
    auth: str


class AppSetting(SQLModel, table=True):
    """A setting of cdeck's own, kept in the database so that it can be changed from any browser,
    under its key. A setting with no row, or no value, is unset.
    """

    key: str = Field(primary_key=True)
    value: str | None = None


class Idea(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    text: str
    project_id: int | None = Field(default=None, foreign_key="project.id")
    state: str = "open"  # open | promoted | dropped
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class HandoffNote(BaseModel):
    """A Task's Handoff note."""

    text: str
    is_excerpt: bool  # the start of the Agent's last reply, not a summary of the work
    by_user: bool
    # When the user's edit was made, or when the turn of an automatic note finished.
    at: datetime


class Note(SQLModel, table=True):
    """A message on a Task, kept in cdeck and never sent to GitHub. It belongs to the Task, so it
    outlives an Unlink and goes with the Task's deletion.
    """

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id", index=True)
    author: str  # "user" or "agent" (`board.authors.Author`), or "cdeck" for a Run's
    text: str
    created_at: datetime = Field(default_factory=utcnow)
    edited_at: datetime | None = None  # None until it is edited
    # The Run and its Task step that wrote it, for cdeck's own; a repeat of that step is told by it.
    run_id: int | None = None
    step_key: str | None = None
    # A `note_category.Category`, or None for a plain Note.
    category: str | None = None
    # The Superseded mark (`board.note_marks`): the Note or the Task that superseded this one, who
    # set it ("user", "agent" or "cdeck") and since when it has been Superseded, which marking it
    # anew keeps. All None for a current Note.
    superseded_by_note_id: int | None = Field(default=None, index=True)
    superseded_by_task_id: int | None = Field(default=None, index=True)
    superseded_marked_by: str | None = None
    superseded_at: datetime | None = None


class TaskAlias(SQLModel, table=True):
    """A number a Task had before its Project was renumbered. It still finds the Task, and the
    Project never gives it out again, also once the Task is deleted.
    """

    __tablename__ = "task_alias"

    project_id: int = Field(foreign_key="project.id", primary_key=True)
    number: int = Field(primary_key=True)
    # None once the Task is deleted.
    task_id: int | None = Field(default=None, foreign_key="task.id", index=True)


class Task(SQLModel, table=True):
    __table_args__ = (
        Index("ix_task_project_issue", "project_id", "issue_number", unique=True),
        Index("ix_task_project_number", "project_id", "number", unique=True),
        # A Task's id is never given to another Task once deleted.
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    # What `T-42` means, unique within the Project. Every Task has one once it is saved: see
    # `_number_new_task`. Never take it for the id (`board.task_numbers`).
    number: int | None = None
    title: str
    body: str | None = None
    column: str = "later"  # intake | now | next | later | done
    position: int = 0
    # When the Task was taken on (ADR-0082): as it was made, unless it was made into Intake. A
    # Task in Now, Next or Later always has it.
    taken_on_at: datetime | None = None
    # Whether an Agent made the Task, set as it is made: what its Card in Intake then says.
    made_by_agent: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    finished_at: datetime | None = None
    source_idea_id: int | None = Field(default=None, foreign_key="idea.id")
    # The Parent Task of this Child Task, in the same Project; None for a Task with no parent.
    # The rules over the tree are in `board.task_tree`.
    parent_id: int | None = Field(default=None, foreign_key="task.id", index=True)
    # The Issue of a Linked Task; all empty for a Local Task.
    issue_number: int | None = None
    issue_state: IssueState | None = Field(default=None, sa_type=AutoString)  # as last seen by Sync
    # When the Issue was closed, as of the last close Sync acted on. It says nothing unless the
    # Issue was last seen closed, and is empty there for a close recorded before it was kept.
    issue_closed_at: datetime | None = None
    issue_url: str | None = None
    # The login of who filed the Issue, as of the last Sync; None for a deleted account.
    issue_author: str | None = None
    # Whether the Issue's labels were copied onto the Task as Labels; cleared when it is unlinked.
    labels_copied: bool = False
    # Whether the Issue's parent and blockers were read, to be copied (`board.link_copy`); cleared
    # when it is unlinked. Whether you set or removed the Task's parent, or any of its blockers,
    # yourself, which GitHub's links then never replace.
    links_read: bool = False
    parent_touched: bool = False
    blockers_touched: bool = False
    # The Agent's conversation in the last Session that launched, which Resume continues.
    conversation_id: str | None = None
    # The key of the Agent that conversation ran on, which Resume runs again.
    agent: str = "claude-code"
    # The Task's Worktree, its top directory, and the branch made for it; both empty without one.
    worktree_path: str | None = None
    worktree_branch: str | None = None
    # Whether the Worktree was kept, when last it was to be removed from a Done Task, because it
    # holds unfinished work. It says nothing once the Task has left Done or has no Worktree.
    worktree_unfinished: bool = False
    # The Pull request last known for the Worktree's branch, only a cache of what GitHub shows
    # (ADR-0020): None until one was opened or found.
    pull_request_url: str | None = None
    # The merged Pull request that Sync last acted on for this Task (`board.merged_pull_requests`):
    # a merge is acted on once, so a Task you move out of Done stays put. It says that the Pull
    # request was merged even where the Task was not moved, as a Parent Task with Child Tasks open.
    merged_pull_request_url: str | None = None
    # When the Task last left Done, by any path; Sync counts only a Pull request merged after it.
    left_done_at: datetime | None = None
    # Whether you put the Task in Done yourself, from cdeck's pages (ADR-0040): then it holds no
    # Run back, merged or not. An Agent's finish and a Sync of a closed Issue leave it False.
    # These four are cleared once the Task leaves Done.
    done_by_user: bool = False
    # When the Pull request merged into the repo's default branch was merged, and its merge
    # commit's oid: only such a merge is recorded here, whatever else Sync acted on.
    merged_pull_request_at: datetime | None = None
    merge_commit: str | None = None
    # Whether git found the tip of its branch in the history of the commit a new Worktree would
    # start at. Only ever set by a check that read it; an unreadable one leaves it as it was.
    branch_in_default: bool = False
    # The Assessment (ADR-0061); no Kind means untriaged. Where it came from is the Run that set it
    # and its reason, or the user and their optional reason; all empty while untriaged. The Track
    # is never stored: routing works it out from the Project's rules.
    kind: str | None = Field(default=None, sa_type=AutoString)
    effort: str | None = Field(default=None, sa_type=AutoString)
    areas: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, server_default="[]")
    )
    assessment_source: AssessmentSource | None = Field(default=None, sa_type=AutoString)
    assessment_run_id: int | None = None
    assessment_reason: str | None = None
    # The Priority you set on the Task itself (ADR-0087); None leaves it to `board.priority`'s rule.
    priority: Priority | None = Field(default=None, sa_type=AutoString)
    # Whether a local Backend set the Assessment, so no Run began from it and the Task waits for
    # your Dispatch (ADR-0028). Cleared by your change or any Run beginning.
    track_awaits_dispatch: bool = False
    # The model its last conversation was started with, one of the Launcher's `models`, which
    # Resume runs with; None to leave it to the Agent.
    model: str | None = None
    # The Handoff note. Its time is that of the user's edit, or of the turn of an automatic note,
    # and tells what may replace it. A cleared note has no text, but keeps who cleared it and when.
    handoff_text: str | None = None
    handoff_is_excerpt: bool = False
    handoff_by_user: bool = False
    handoff_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def assessment(self) -> Assessment | None:
        """The Task's Assessment; None for an untriaged Task."""
        if self.kind is None or self.effort is None:
            return None
        return Assessment(self.kind, self.effort, frozenset(self.areas))

    def write_handoff_note(
        self, text: str | None, *, is_excerpt: bool, by_user: bool, at: datetime
    ) -> None:
        """Replace the Handoff note, or clear it with no text."""
        self.handoff_text = text
        self.handoff_is_excerpt = is_excerpt
        self.handoff_by_user = by_user
        self.handoff_at = at
        self.updated_at = utcnow()

    @property
    def handoff_note(self) -> HandoffNote | None:
        """The Handoff note; None for a Task without one."""
        if self.handoff_text is None:
            return None
        return HandoffNote(
            text=self.handoff_text,
            is_excerpt=self.handoff_is_excerpt,
            by_user=self.handoff_by_user,
            at=self.handoff_at,
        )


@event.listens_for(Task, "before_insert")
def _take_on_new_task(_mapper: object, _connection: Any, task: Task) -> None:
    """A Task made anywhere but into Intake is taken on as it is made."""
    if task.column != "intake" and task.taken_on_at is None:
        task.taken_on_at = utcnow()


@event.listens_for(Task, "before_insert")
def _number_new_task(_mapper: object, connection: Any, task: Task) -> None:
    """Give a new Task the next number of its Project, whichever path made it.

    Taking the number and moving the counter on is one UPDATE in the transaction that creates the
    Task. It holds the database's write lock until that ends, so two Tasks made at once can't take
    the same number, and one that is rolled back takes none. A number that is an alias is passed
    over.
    """
    if task.number is not None:
        return
    projects = Project.__table__  # type: ignore[attr-defined]
    aliases = TaskAlias.__table__  # type: ignore[attr-defined]
    while True:
        number = connection.execute(
            update(projects)
            .where(projects.c.id == task.project_id)
            .values(next_task_number=projects.c.next_task_number + 1)
            .returning(projects.c.next_task_number - 1)
        ).scalar_one()
        alias = select(aliases.c.number).where(
            aliases.c.project_id == task.project_id, aliases.c.number == number
        )
        if connection.execute(alias).first() is None:
            break
    task.number = number
