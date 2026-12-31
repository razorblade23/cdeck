"""What cdeck stores of Runs (ADR-0015): each Run, the Steps it has reached, and each Attempt of
an Agent step. The event log of an Attempt is a file, in the directory the Attempt names.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import JSON, Column, Index, text, true
from sqlmodel import AutoString, Field, SQLModel, col

from cdeck.board.models import AssessmentSource, Track, utcnow

# The id of the Workflow cdeck makes a Parent Run of Run children from (ADR-0037).
RUN_CHILDREN_WORKFLOW_ID = "cdeck:run-children"
# That of the Run cdeck supplies when you ask an Agent to resolve a Conflict (ADR-0068). What reads
# a Task's latest Run for the work done on it looks past such a Run.
RESOLVE_CONFLICT_WORKFLOW_ID = "cdeck:resolve-conflict"
# The `Step.type` of its one Step.
RESOLVE_STEP_TYPE = "resolve"
# And that of the Merge step (ADR-0042).
MERGE_STEP_TYPE = "merge"

RunState = Literal[
    "queued", "running", "at_gate", "at_join", "asking", "completed", "failed", "cancelled"
]
StepState = Literal["waiting", "running", "succeeded", "failed", "cancelled", "skipped"]
# What an Agent step waits for before it starts.
WaitingFor = Literal[
    "stopping",
    "cap",
    "read_only_cap",
    "ceiling",
    "session",
    "worktree",
    "plan_limit",
    "blocker",
    "task_blocked",
]
AttemptState = Literal["running", "succeeded", "failed", "stopped_by_plan_limit", "cancelled"]

# The kinds of Step that put a model to work as an Attempt: an Agent step and a Model step.
# A Combine step has Attempts too, but only for a merge that conflicts (ADR-0038), so it is in none
# of the places that take every Step of this kind to have one, such as the summary of a Run.
# Written out here, as this module cannot import the registry of Step kinds (ADR-0056, which
# imports it); a test checks them against the facts of the kinds.
ATTEMPT_STEP_TYPES = ("agent", "model")
# The kinds of Step whose Attempts an Agent with tools works on, which can be Steered and has an
# Activity line.
AGENT_STEP_TYPES = ("agent", "combine", "merge", "blockers", "resolve")

# An unfinished Run (see GLOSSARY.md): the states a Task has at most one Run in.
UNFINISHED_RUN_STATES: tuple[RunState, ...] = (
    "queued",
    "running",
    "at_gate",
    "at_join",
    "asking",
)


class Run(SQLModel, table=True):
    """One carrying out of a Workflow, about one Task. It keeps the copy of the Workflow file it
    began with and, for a Linked Task, the Issue text that was approved, which Steps are given.
    """

    __table_args__ = (
        # The rule that a Task never has more than one unfinished Run, held by the database.
        Index(
            "ix_run_one_unfinished_per_task",
            "task_id",
            unique=True,
            sqlite_where=text("state IN ('queued', 'running', 'at_gate', 'at_join', 'asking')"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id", index=True)
    workflow_id: str  # the file name without `.yaml` or `.yml`
    workflow_name: str
    # The Workflow file as it was read at Dispatch, parsed.
    workflow: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    state: str = "queued"
    # What `{{ task.title }}` renders: the Task's title, or for a Linked Task the Issue's.
    task_title: str
    # The Issue's text as approved: empty for a Local Task. The Comments are those not hidden, as
    # {author, text} each, oldest first, and kept as read, with their HTML comments.
    issue_number: int | None = None
    issue_url: str | None = None
    issue_title: str | None = None
    issue_body: str | None = None
    issue_comments: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # What a Local Task was approved with, as `{{ task }}` shows it: its body, and for any Task its
    # Notes as {author, text} each, oldest first. Notes added after the Approval are not in it.
    task_body: str | None = None
    task_notes: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Set where a Trigger began the Run (ADR-0018): the label that was gained, and when you added it
    # in cdeck.
    trigger_label: str | None = None
    trigger_detected_at: datetime | None = None
    # Of a Child Run (ADR-0024): the Run whose Delegate step began it and that step's id, and its
    # Approval, which is the user's Answer at the Gate the step names: the Gate's id, the Answer,
    # and when it was given. None for any other Run. No foreign key: a Run's id is given out again,
    # so a Parent Run that is deleted leaves its children with none.
    parent_run_id: int | None = Field(default=None, index=True)
    parent_step_key: str | None = None
    approved_by_gate: str | None = None
    approved_answer: str | None = None
    approved_at: datetime | None = None
    # Whether taking the Task on approved it (ADR-0082). A Retry keeps it, and a Run that follows
    # this one does not get it.
    approved_by_take_on: bool = False
    # Of a stacked Child Run (ADR-0024, ADR-0037): the first of the Child Runs it waits to
    # Complete and builds on, which is None for any other Run (all of them are in `RunBlocker`);
    # the commit where its own work begins, recorded when its Worktree is made from the first
    # blocker's branch tip and moved after the other blockers are merged in; and, of a Child Run
    # that Completed, the tip of its Task's branch then, which a Child Run stacked on it must still
    # find on that branch.
    # Of a Child Run whose Delegate step has a `resolve` (ADR-0038): a copy of it as the Parent Run
    # held it when the Child Run began, {"resolve": the block, "grants": the Grants it names, from
    # the parent's file}. Never changed after, not by a Retry. None for any other Run.
    blocker_resolve: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    blocked_by_run_id: int | None = None
    base: str | None = None
    end_commit: str | None = None
    # Of a Child Run: what the user is told if its Issue was edited after cdeck wrote it, found
    # when its first step began; None if it was not (ADR-0024).
    issue_edit_note: str | None = None
    # What the Run recorded as it began (ADR-0061), so that a changed rule list never changes an
    # Unfinished Run: the Track the Task was on (None while untriaged), the place of the rule that
    # matched, the Assessment then ({kind, effort, areas}), what set that Assessment (triage,
    # escalation or you) and the reason given.
    track: Track | None = Field(default=None, sa_type=AutoString)
    track_place: int | None = None
    assessment: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    assessment_source: AssessmentSource | None = Field(default=None, sa_type=AutoString)
    assessment_reason: str | None = None
    # The Assessment changes an Escalate made in this Run that left the Task's Track as it was
    # (the Run carried on), oldest first, each {before, after, reason, source, track, place}.
    # None where there were none.
    assessment_changes: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of a Run that ended at a Step whose Assessment moved the Task to another Track (ADR-0061):
    # the Track it moved to and the reason, and where it changed nothing, a note saying why. The
    # Track it moved from is `track`. None for any other Run.
    track_to: Track | None = Field(default=None, sa_type=AutoString)
    track_to_reason: str | None = None
    track_note: str | None = None
    # The Run that began after this one ended at such a Step, and, of that Run, the Run whose
    # Approval it carries over. No foreign key: a Run's id is given out again.
    follow_on_run_id: int | None = None
    carried_from_run_id: int | None = None
    # The model chosen at Dispatch, one of the models its Agent offers, which beats a step's own
    # `model:` for the steps of that Agent only; None leaves each step to its `model:`, or the
    # Default model. `model_agent` is the key of that Agent, None where there is no model.
    model: str | None = None
    model_agent: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    # Who Cancelled it: "user", or what else did, as a code ("task_done", "task_deleted"); None
    # for a Run that was not Cancelled. Only a Cancel by something other than the user notifies.
    cancelled_by: str | None = None
    # Of a Run Cancelled for `blocker_dropped` (ADR-0039): the blocker's Task and its title then.
    dropped_blocker_id: int | None = None
    dropped_blocker_number: int | None = None  # kept: that Task may be deleted afterwards
    dropped_blocker_title: str | None = None
    # Whether the Run is ready to merge (ADR-0073), as `merge_verdict.MergeVerdict` stores it;
    # None for a Run that is not judged.
    merge_verdict: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )


class Step(SQLModel, table=True):
    """A Step the Run has reached, or one a Condition passed by, which is Skipped."""

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True)
    key: str  # its `id` in the Workflow file
    position: int  # in the order the Run recorded its Steps, from 0
    type: str
    # The Step's definition as the Run recorded it, initialised from the Run's file copy. A Step
    # that cdeck writes itself (a Gate) is defined only here; None for a Step recorded before this
    # existed, whose definition is then read from the Run's file copy.
    definition: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    state: str = "running"
    # What an Agent step returned, as its `output` schema describes.
    output: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    # Of a Condition step: the case it matched, or None with took_otherwise where none did.
    branch: str | None = None
    took_otherwise: bool = False
    failure_reason: str | None = None  # a code
    failure_message: str | None = None  # for the user
    # Of an Agent step waiting to start its next Attempt, which holds the limits that Attempt is
    # to have, over the Workflow's own (a Retry may raise them). None otherwise. Of a Combine step
    # they are for each Attempt since the last Retry, and stay until the next.
    waiting_limits: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of an Agent step waiting to start: what it waits for, `stopping` (a cancelled step of the
    # Task), `cap`, `session`, `worktree` or `plan_limit`, and for `plan_limit` when the limit
    # holding it resets, as UTC text.
    waiting_for: str | None = None  # a WaitingFor; SQLModel cannot map a Literal column
    waiting_reset: str | None = None
    # Of an Agent step whose local Attempt failed and whose fallback Attempt on Claude is yet to
    # start (ADR-0028): the note saying why, which that Attempt then keeps. None otherwise, so a
    # Retry starts on the Backend again.
    fallback_note: str | None = None
    # Of an Agent step that failed because branches or tags changed (ADR-0013): each ref's old and
    # new value as {ref, old, new}, kept so that Accept can show them.
    ref_changes: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    accepted: bool = False  # the user accepted those changes, so the Step counts as succeeded
    # Whether a Retry went back over this record, to run the Step again as a new one (`retest`).
    # It is kept, with its Attempts and Answers, and no longer counts as what the Step did.
    replaced: bool = False
    # Of a Merge step that was Retried: the commits it made itself before, by `resolve` or
    # `fix_checks`, which its output no longer lists, as its rounds begin anew. None otherwise.
    made_before: list[str] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    # Of a Combine step whose Conflicts an Agent may resolve (ADR-0038), from before its first merge
    # until it has ended: where it has got to, which is how cdeck knows where to put the branch back
    # and whether that is still as cdeck left it. `branch` and `worktree`; `start`, the commit the
    # branch began at; `left_at`, the one cdeck last left it at; `merges`, `combined` and
    # `left_out`, what is to be merged and listed, as the children were then; `waits`, whether a
    # merge that conflicts waits for its Attempt to start; `open`, whether a merge is open
    # for one, so that the files are the Attempt's; `doing`, the commit being merged, from before
    # git is asked until what it made is recorded, so that cdeck, if it stopped in between, can
    # tell its own
    # merge from a commit of the user's; `seen`, the merge commits that a Gate has shown; and
    # `resolved`, the Resolutions so far. After an Accept, `rebuild` is the commit the branch is to
    # be moved up to, with the Resolution of the Attempt that was Accepted, until it is there, with
    # `open` for once that has begun. A Cancelled Step that still has it is one whose branch is
    # yet to be put back (see `occupancy`). None otherwise. Its keys are read and written only in
    # `branch_merging.record` (`Combining`, `combining_of`).
    combining: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of a Combine step whose Conflicts an Agent may resolve: every move of a branch that cdeck made
    # itself, putting it back included, oldest first, as {branch, old, new, at}, `at` in ISO form.
    # The branch check after another Task's step leaves them out (ADR-0035, ADR-0038).
    branch_moves: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # The head of the Task's branch after an Agent step that changes files was applied (and after
    # Accept), which a later Merge step compares the branch with. Of a Merge step, the head the
    # user's Retry took as accepted. None for any other Step (ADR-0042).
    end_commit: str | None = None
    # Of a Skipped step that has a reason the user is shown, in words; None for any other Step.
    skip_reason: str | None = None
    # The Pass of a Repeat step the Step ran in, from 1 (ADR-0063); None outside a Repeat. Each
    # Pass records its Steps anew, so the earlier Passes' Attempts, outputs and Answers stay. A
    # Repeat step itself has none: its output is {pass, met}, the Pass it is in and whether
    # `until` matched.
    pass_number: int | None = None
    # Of a Step whose Guard stopped the Run, which it succeeded: the Guard's message, as the Run's
    # Notification said it (ADR-0063); None for any other Step.
    guard_message: str | None = None
    # Of a Merge step that recorded a merge: the Task is yet to be finished, which is done once the
    # Run has ended, however it ended (moving a Task to Done cancels its unfinished Run).
    finish_owed: bool = False
    # Of a Merge step that waits for checks (ADR-0042): when the wait began (the commit was
    # prepared), when GitHub was last asked, and whether a check was seen, so that one that
    # appeared and is gone is not taken for none. All reset by a Retry.
    checks_wait_started_at: datetime | None = None
    checks_looked_at: datetime | None = None
    checks_seen: bool = False
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None

    @classmethod
    def skipped(
        cls,
        run_id: int,
        position: int,
        definition: dict[str, Any],
        pass_number: int | None = None,
        skip_reason: str | None = None,
    ) -> "Step":
        """The record of a Step of the file that the Run passed by: Skipped."""
        return cls(
            run_id=run_id,
            key=definition["id"],
            position=position,
            type=definition["type"],
            state="skipped",
            pass_number=pass_number,
            skip_reason=skip_reason,
            finished_at=utcnow(),
        )

    def clear_waiting(self) -> None:
        """The Step waits for nothing, and holds no limits for a next Attempt."""
        self.waiting_for = self.waiting_reset = None


def live(steps: Sequence[Step]) -> list[Step]:
    """The records that count: all but those a Retry replaced."""
    return [step for step in steps if not step.replaced]


def last_reached(steps: Sequence[Step], key: str) -> Step | None:
    """The latest record of the Step `key` among `steps` that is not Skipped, or None."""
    return next((s for s in reversed(steps) if s.key == key and s.state != "skipped"), None)


class Attempt(SQLModel, table=True):
    """One carrying out of an Agent step, with its own conversation, record, cost and limits."""

    id: int | None = Field(default=None, primary_key=True)
    step_id: int = Field(foreign_key="step.id", index=True)
    number: int  # from 1; a Retry is the next, and so is an Answer
    state: str = "running"
    reason: str | None = None  # why it failed, as a code, or None
    reset: str | None = None  # when the Plan limit that stopped it resets, as UTC text
    # The Agent it ran on, by key (ADR-0030), which is Claude Code for any Attempt before there
    # was another. The id is None until the Agent says it, which some do only after launch, and
    # for good for one that never did: an Attempt with none is never offered for Resume.
    agent: str = "claude-code"
    conversation_id: str | None = None
    directory: str  # of its record
    supervisor_pid: int | None = None
    # The local Backend it ran on (ADR-0028), None for one on Claude, and the model it ran with,
    # None where it was left to the Agent. A local Attempt costs none, which is not unknown.
    backend: str | None = None
    model: str | None = None
    # The Thinking level it was told to use, None where that was left to the Agent.
    thinking: str | None = None
    # Of the fallback to Claude after a local Attempt failed: why it failed. None for any other.
    note: str | None = None
    # The limits it ran under: `minutes` and `usd` and `turns`, or for an Agent that counts tokens
    # in place of spend, `minutes` and `tokens`.
    limits: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    # As the Agent reported, an estimate: None for a step that ended before it said.
    cost_usd: float | None = None
    turns: int | None = None
    duration_ms: int | None = None
    tokens: dict[str, int] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    # Of an Attempt on an Agent with a token limit (ADR-0030): that limit, and the tokens used so
    # far as the Agent's record counts them. None for any other.
    token_limit: int | None = None
    tokens_used: int | None = None
    # The Plan limit readings in the Agent's stream, as {start, end}, each `{five_hour, seven_day,
    # status, resets_at}` as far as it gave them; None if it gave none. Never the Attempt's own
    # use: the user's Sessions draw on the same limits.
    plan_limits: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of a step that changes files, as it began: every branch and tag by its full name, and a hash
    # of each nested Agent configuration file, which the checks after it are made against.
    refs_before: dict[str, str] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    configuration_before: dict[str, str] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # And what the checks need to leave out ignored paths (ADR-0013): `rules`, a hash of each file
    # of ignore rules by path (they leave them out only if none of these was changed or removed, and
    # a file added since grants no exemption), and `tracked`, the paths of configuration git tracked
    # (which they never leave out). None for an Attempt made before they were kept.
    ignore_rules_before: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of a step that changes files, as it began: the ids of the other Tasks of the Project with a
    # live Session or a step still stopping (ADR-0035), as cdeck keeps no history of Sessions. The
    # branch check leaves out a move of the branch of a Task that was busy. None for an Attempt
    # made before, where none are known.
    busy_tasks_before: list[int] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )
    # Of an Attempt of a Combine step (ADR-0038), the merge it is for: the `branch` merged onto, the
    # `child_branch`, the `entry` of its Child Run as the step's result lists it, and the
    # `conflict`, an `OpenConflict` as stored; once it is resolved also the `resolution`. If it
    # failed only because other branches or tags changed, `kept` is what Accept goes on from: the
    # step's `combining` as it is to be then (`at`), the `resolution`, and the `note` on what had
    # changed. The commits are in the file `resolution.pack` of its record, and `kept` stays until
    # Accept is through. None for any other. Its keys, and those of an Attempt of a Merge step, are
    # read and written only in `branch_merging.record` (`CombineMerge`, `merge_of`).
    merging: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True)))
    # Of a step that a Merge step's `reviewed` or `tested` names (ADR-0073): the commit the
    # Task's branch was at as the Attempt began, and as it ended. None for any other.
    head_before: str | None = None
    head_after: str | None = None
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    # A round of asking (ADR-0021): what this Attempt asked, and the user's Answer to it. Both
    # None where it did not ask; the Answer is None until there is one.
    questions: str | None = None
    answer: str | None = None
    # The latest Activity line of a running Agent step (ADR-0034), overwritten each time, and when
    # it was made (UTC). Shown only while the Attempt runs; there is no history.
    activity_line: str | None = None
    activity_at: datetime | None = None

    # The verifying that followed it (ADR-0052): `passed`, `commands` (each `run`, `dir`,
    # `exit_code`, `timed_out`, `output`) and `uncommitted`. While the commands run, only `by`,
    # the cdeck that started them. None where none were run.
    verification: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )

    # Of a Verify round (ADR-0053): its `number`, the `rounds` there are and, once it has ended,
    # its `summary`. None for an Attempt that does the step's work.
    verify_round: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True))
    )

    def record_facts(self, facts: dict[str, Any]) -> None:
        """Keep what the outcome reports the Agent used. What it does not report stays None."""
        self.cost_usd = facts.get("cost_usd")
        self.turns = facts.get("turns")
        self.duration_ms = facts.get("duration_ms")
        self.tokens = facts.get("tokens")
        self.tokens_used = facts.get("tokens_used")
        if facts.get("plan_limits") or facts.get("plan_limits_start"):
            self.plan_limits = {
                "start": facts.get("plan_limits_start"),
                "end": facts.get("plan_limits"),
            }


class StoppingAgent(SQLModel, table=True):
    """The supervisor of a cancelled Attempt. For as long as it lives, the Agent step is stopping
    and counts as running (ADR-0011, ADR-0012). It is kept apart from the Attempt, which is
    removed with its Task while the Agent may go on.
    """

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(index=True)
    # None once the Task is gone. No foreign key, as the Agent may outlive its Task's row.
    task_id: int | None = Field(default=None, index=True)
    supervisor_pid: int
    directory: str  # of the Attempt's record, by which its supervisor is told from other processes
    backend: str | None = None  # the local Backend it ran on, which has its own cap
    # Whether the step changed files, so which limit it counts under. Rows from before it was
    # kept count as file-changing.
    changes_files: bool = Field(default=True, sa_column_kwargs={"server_default": true()})


class TriggerFiring(SQLModel, table=True):
    """A Label you added in cdeck that a live Trigger names, not yet carried into a Run or dropped
    (ADR-0036). It holds the Task's title and body as cdeck held them when you added the Label, and
    `detected_at` is that moment: what a Run leaves out is whatever came after it. It is saved
    with the Label, so that a gain is neither lost nor doubled by a restart.
    """

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(index=True)
    task_id: int
    issue_number: int | None = None  # of the Linked Task's Issue; None for a Local Task
    label: str  # as you wrote it
    workflow_id: str
    detected_at: datetime
    title: str
    body: str


class TriggerNote(SQLModel, table=True):
    """The note left on a Task's Card by a gain that was dropped, until it is dismissed."""

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(index=True)
    workflow_name: str
    label: str
    reason: str  # a code
    message: str
    created_at: datetime = Field(default_factory=utcnow)


def in_start_order(statement: Any) -> Any:
    """Order a query of Runs the way they start: the oldest Run first for a free place. The
    scheduler and the Queue a Project lists share it, so the order shown is the order run. Only a
    Run going straight on to its next Agent step may take a free place ahead of older Queued
    Runs, and a Queued Run that can't start for a reason of its own holds up no other.
    """
    return statement.order_by(col(Run.id))
