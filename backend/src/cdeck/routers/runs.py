import contextlib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import func
from sqlmodel import Session, col, select

from cdeck.agents.registry import CLAUDE_CODE, Agent
from cdeck.board import (
    backends,
    blockers,
    default_agent,
    default_model,
    intake,
    sessions,
    track_workflow,
)
from cdeck.board.errors import NotFound, RuleViolation, UpstreamFailure
from cdeck.board.models import AssessmentSource, Task, Track
from cdeck.board.parent_rules import ChildrenAnswer
from cdeck.board.projects import get_project
from cdeck.board.sessions import resume_refusal
from cdeck.board.task_lookup import get_task
from cdeck.board.task_numbers import numbers_of, with_task_numbers
from cdeck.git import Git, GitError, GitTooOld, deleted_by_hand
from cdeck.github import GitHubError
from cdeck.note_category import Category
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    AgentsDep,
    ChangedDep,
    GitDep,
    GitHubDep,
    ReadPathsDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
    WipLimitDep,
)
from cdeck.routers.finding_reads import (
    GateFindingsRead,
    StepFindingsRead,
    read_findings,
    read_gate_findings,
)
from cdeck.routers.outline import OutlineStep, outline
from cdeck.routers.tasks import TaskOpenSession, TaskRead, _read_task
from cdeck.workflows import (
    activity,
    approval,
    branch_merging,
    extending,
    files,
    old_branch,
    parallel_work,
    queue_wait,
    readiness,
    records,
    repeating,
    retry_plan,
    suggestion,
    task_text,
)
from cdeck.workflows.delegating import delegations_at
from cdeck.workflows.merge_verdict import MergeVerdict
from cdeck.workflows.models import Attempt, Run, RunState, Step, WaitingFor
from cdeck.workflows.queue_wait import HeldBy
from cdeck.workflows.runs import (
    Runs,
    answer_effects,
    asking_attempt,
    can_accept,
    can_steer,
    reached_file_changing_step,
    waiting_gate,
)
from cdeck.workflows.step_facts import is_superseded
from cdeck.workflows.step_kinds import holds_at_gate_types
from cdeck.workflows.suggestion import SuggestionRead

router = APIRouter(tags=["runs"])


class ApprovedComment(BaseModel):
    author: str | None
    text: str


class ApprovedNote(BaseModel):
    author: str  # "user", "agent" or "cdeck"
    text: str
    id: int | None = None  # the Note's number
    category: Category | None = None  # None for a plain Note
    # What superseded it, as `Note 245` or `T-99`; None for a current one. A Superseded Note is
    # left out of what the Steps are given.
    superseded_by: str | None = None


class ApprovedText(BaseModel):
    """The Task's text as the user was shown it, which they approve by Dispatching: the Issue's
    title, body and Comments for a Linked Task, its title and body for a Local one, and the Notes,
    each with its Category and Superseded mark.
    """

    title: str
    body: str | None = None
    comments: list[ApprovedComment] = []
    notes: list[ApprovedNote] = []

    @classmethod
    def from_read(cls, read: approval.TaskText) -> "ApprovedText":
        """The text cdeck read, as the user is shown it and sends it back."""
        return cls(
            title=read.title,
            body=read.body,
            comments=[ApprovedComment(author=a, text=t) for a, t in read.comments],
            notes=[ApprovedNote.model_validate(note._asdict()) for note in read.notes],
        )


class RunDispatch(BaseModel):
    workflow_id: str
    # Needed for every Task: the text the user was shown, as the Dispatch sheet gives it.
    approved: ApprovedText | None = None
    # The model for the Agent `model_agent`'s steps, one of its Launcher's `models`; None leaves
    # each step to its own `model:`, or the Default model. `model_agent` is the key of an Agent,
    # Claude Code where omitted.
    model: str | None = None
    model_agent: str | None = None


class TrackRunDispatch(BaseModel):
    # Needed for every Task, as for a Dispatch by hand.
    approved: ApprovedText | None = None
    # As for a Dispatch by hand; the follow-on Run after a Track change inherits it.
    model: str | None = None
    model_agent: str | None = None


class RaisedLimits(BaseModel):
    """What a Retry may set for its Attempt; a limit left out stays as the last Attempt had it,
    or as the Workflow file gives it where there is none.
    """

    minutes: float | None = Field(default=None, gt=0)
    usd: float | None = Field(default=None, gt=0)
    turns: int | None = Field(default=None, ge=1)
    tokens: int | None = Field(default=None, ge=1)  # of a Codex step; Claude Code takes none


class RunRetry(BaseModel):
    limits: RaisedLimits = RaisedLimits()
    # Needed for every Task, as at Dispatch, since Retrying is an Approval too.
    approved: ApprovedText | None = None
    # For a Parent Run cancelled At a Join: the text approved for each Child Run it brings back,
    # by the id of its Task (`GET /runs/{id}/parent-retry` says which).
    children: dict[int, ApprovedText] | None = None


class AttemptMergeRead(BaseModel):
    """The merge an Attempt of a Combine step is for (ADR-0038)."""

    child_branch: str
    branch: str  # the Parent Task's, which it is merged onto
    files: list[str]  # those in Conflict


class VerifyCommandRead(BaseModel):
    run: str
    dir: str  # relative to the Worktree's root
    exit_code: int | None  # None for one stopped at the time limit or that could not be run
    timed_out: bool
    output: str  # the end of what it printed; empty past the cap on what an Attempt keeps


class VerificationRead(BaseModel):
    """The Verify commands run after an Attempt (ADR-0052)."""

    passed: bool
    commands: list[VerifyCommandRead]
    uncommitted: list[str]  # files left uncommitted in the Worktree, which is a failure


class VerifyRoundRead(BaseModel):
    """That the Attempt is a Verify round (ADR-0053), and which."""

    number: int
    rounds: int  # how many rounds the step's `verify` allows


class AttemptRead(BaseModel):
    id: int
    number: int
    state: str
    reason: str | None
    reset: str | None  # when the Plan limit that stopped it resets
    agent: str  # its key, such as `claude-code` (ADR-0030)
    # None until the Agent says it; an Attempt with none is never offered for Resume.
    conversation_id: str | None
    # Whether its conversation can be Resumed in a Session now: the one rule `resume_attempt` keeps.
    can_resume: bool = False
    limits: dict[str, Any]
    # The local Backend it ran on (ADR-0028), None for an Attempt on Claude, and the model it ran
    # with. Where there is a Backend, the cost is none and `cost_usd` is None for that reason.
    backend: str | None = None
    model: str | None = None
    thinking: str | None = None  # the Thinking level it was told to use; None for the Agent's
    # Of the fallback to Claude after a local Attempt failed: why it failed. None for any other.
    note: str | None = None
    cost_usd: float | None  # an estimate; None for a step that ended before it was reported
    turns: int | None
    duration_ms: int | None
    tokens: dict[str, int] | None
    token_limit: int | None = None  # of an Agent that limits tokens, with those used so far
    tokens_used: int | None = None
    # The Plan limit readings the Agent gave, as {start, end}; None if it gave none.
    plan_limits: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
    merge: AttemptMergeRead | None = None  # of an Attempt of a Combine step; None for any other
    # A round of asking: what this Attempt asked and the user's Answer, None where there is none.
    questions: str | None
    answer: str | None
    # Steering (ADR-0027): whether it may be sent a Steering message now, and the state of its
    # latest one, `pending`, `delivered` or `not_delivered`, None where it has had none.
    can_steer: bool = False
    steering: str | None = None
    # Its Time limit (ADR-0044): whether it may be given more time now, and where it can't for the
    # moment though it could later, as while it is being cancelled, why not. Both unset where it
    # never can: no time limit, an Attempt that ended, or a supervisor from an earlier cdeck.
    can_extend: bool = False
    extend_blocked: str | None = None
    # The latest Activity line of a running Agent step (ADR-0034) and when it was made (UTC);
    # None for an Attempt that has ended, while Activity lines are Off, and before the first.
    activity_line: str | None = None
    activity_at: str | None = None
    # None where no Verify commands were run, and while they run.
    verification: VerificationRead | None = None
    # None for an Attempt that does the step's work.
    verify_round: VerifyRoundRead | None = None


class RefChangeRead(BaseModel):
    """A branch or tag that changed while a step ran: None where it did not exist, or is gone."""

    ref: str
    old: str | None
    new: str | None


class ConflictChildRead(BaseModel):
    """A Child Task whose work one side of a Conflict held."""

    task_id: int
    task_number: int | None
    run_id: int | None  # None where no Run worked on a Task merged into the default branch
    issue_number: int | None
    title: str


class ConflictSideRead(BaseModel):
    branch: str
    children: list[ConflictChildRead]


class DifferenceRead(BaseModel):
    """How one file differs from one commit to another."""

    path: str
    change: Literal["changed", "added", "deleted", "same", "absent"]  # `absent`: in neither
    binary: bool  # there is no text to show of it
    text: str  # as `git diff` writes the hunks
    lines_left_out: int  # of a very long one, which is cut; 0 for a whole one


class ResolvedFileRead(BaseModel):
    """A file that was in Conflict: the Agent's reason, and how the Resolution differs from each
    side, so that work dropped from either shows.
    """

    path: str
    reason: str
    against_onto: DifferenceRead
    against_merged: DifferenceRead


class ResolutionRead(BaseModel):
    """One Conflict an Agent resolved (ADR-0038)."""

    merge_commit: str
    onto: ConflictSideRead  # the Parent Task's branch, with the Child Tasks it held by then
    merged: ConflictSideRead  # the Child Run's branch, with those the merge brought
    files: list[ResolvedFileRead]
    other_files: list[DifferenceRead]  # what the Agent changed elsewhere, from how git merged it


class ResolutionsRead(BaseModel):
    """What the Gate after a Combine step shows, and goes on showing once it is answered."""

    resolutions: list[ResolutionRead]
    left_at: str  # the commit cdeck left the branch at
    # Where the branch is, or was when the Gate was answered; None if it is gone.
    tip: str | None
    # Whether that is not where cdeck left it, as `go` then takes the branch as it is; None if it
    # can't be told.
    moved: bool | None


class StepRead(BaseModel):
    id: int
    key: str
    type: str
    state: str
    output: dict[str, Any] | None
    # Of a Condition: the case it took, or took_otherwise where none matched. A Skipped Step has
    # state "skipped" and no attempts; the Run page hides it unless asked.
    branch: str | None
    took_otherwise: bool
    failure_reason: str | None
    failure_message: str | None
    # The branches and tags a file-changing step changed, which Accept shows; kept once accepted.
    ref_changes: list[RefChangeRead] | None
    accepted: bool
    # Whether a Retry went back over this record, to run the Step again as a later one (ADR-0073).
    replaced: bool
    can_accept: bool = False  # whether Accept is offered, as the Step failed only for those
    accept_note: str | None = None  # what Accepting does beyond that, where the Step is special
    # Of a Skipped step that says why, as a Merge step does (ADR-0042); the Run page shows it.
    skip_reason: str | None
    # Of a Step whose Guard stopped the Run (ADR-0063): the Guard's message, as the Run's
    # Notification said it. None for any other Step.
    guard_message: str | None = None
    # The Pass of a Repeat step the Step ran in, from 1; None outside a Repeat (ADR-0063).
    pass_number: int | None = None
    # Of a Repeat step: the most Passes it may run, for the "Pass n of max" headings.
    max_passes: int | None = None
    # Of a Merge step waiting for checks: since when, and whether any check has been seen.
    checks_wait_started_at: datetime | None
    checks_seen: bool
    started_at: datetime
    finished_at: datetime | None
    attempts: list[AttemptRead]
    # Of the Gate after a Combine step in which an Agent resolved Conflicts; None for any other.
    resolutions: ResolutionsRead | None = None


class ChildItemRead(BaseModel):
    """One Child Task a creating step will make, as it will be made."""

    title: str
    body: str


class DelegationRead(BaseModel):
    """What cdeck itself shows at a Gate that a Delegate step names in `approved_by`, whatever the
    Gate's message says: the Workflow the Child Runs will carry out and the Child Tasks they work
    on.
    """

    workflow_id: str
    workflow_name: str
    items: list[ChildItemRead]
    problem: str | None  # why the list can't be made into Tasks, where it can't


class RunAssessmentRead(BaseModel):
    kind: str
    effort: str
    areas: list[str]


class TrackChangeRead(BaseModel):
    """What a Gate that cdeck added asks about a Track change. The reason is text from an Agent."""

    from_track: Track | None
    to_track: Track
    reason: str
    workflow_name: str | None
    # The Assessment before and after, and the places of the rules that matched (ADR-0061); None
    # on a Gate that was added before Assessments.
    assessment_before: RunAssessmentRead | None = None
    assessment_after: RunAssessmentRead | None = None
    from_place: int | None = None
    to_place: int | None = None


def _track_now(db: Session, run: Run) -> Track | None:
    """The Track the Task's Assessment gives under its Project's rules now."""
    task = get_task(db, run.task_id)
    routed = track_workflow.routed(task, get_project(db, task.project_id))
    return routed.track.name if routed else None


class AnswerEffectRead(BaseModel):
    """What an Answer will do: cdeck's words where it knows, else the file's `does`, else None.
    For an answer the Gate's Guard stops, the file's `does`, else that the Run ends.
    """

    answer: str
    effect: str | None


class GateRead(BaseModel):
    """The Gate a Run At a Gate waits at: what the pinned dock asks."""

    step_key: str
    message: str  # with its references filled
    answers: list[str]  # the names, in the order of the file
    effects: list[AnswerEffectRead]  # one for each of `answers`, in the same order
    track: Track | None  # the Task's Track now
    workflow_name: str
    workflow_gate_count: int  # the Gates of the Workflow as the Run began with it
    # Empty unless a Delegate step names this Gate as the one whose Answer approves its Child Runs.
    delegations: list[DelegationRead]
    # Set only for the Gate cdeck adds to a Track change that needs your go.
    track_change: TrackChangeRead | None = None
    # Set only for the Gate after a Combine step in which an Agent resolved Conflicts (ADR-0038).
    resolutions: ResolutionsRead | None = None
    # Set only for a Gate with an answer that has `findings` (ADR-0075).
    findings: GateFindingsRead | None = None


class RunLinkRead(BaseModel):
    """A Run as a link from another: a Parent Run or a Child Run."""

    run_id: int
    task_id: int
    task_number: int | None  # None for a Task that is gone
    task_title: str
    workflow_name: str
    state: RunState
    # What a Child Run's line on the Run page shows: the commit its branch started from, once
    # its Worktree is made (None otherwise), and when it began and ended.
    base: str | None
    created_at: datetime
    finished_at: datetime | None


class ApprovalRead(BaseModel):
    """What approved a Child Run: the user's Answer at a Gate of its Parent Run."""

    gate: str
    answer: str | None
    at: datetime | None


class AskingRead(BaseModel):
    """What a Run that is Asking asks: what the pinned dock shows."""

    step_key: str
    attempt_id: int  # the Attempt that asked, which an Answer names
    questions: str
    # Whether carrying on without answering fails the Step, as it does a Combine step, instead of
    # letting it succeed (ADR-0038).
    carry_on_fails: bool


class FindingMark(BaseModel):
    """What you say of one finding a Gate lists, over what your Answer does."""

    step_key: str
    number: int
    state: Literal["rejected", "deferred"]


class RunAnswer(BaseModel):
    answer: str
    note: str | None = Field(default=None, max_length=2000)
    # Accepting a Close suggestion finishes the Task, and may be refused with that finish's
    # questions (ADR-0089): what to do with open Child Tasks, and the Queued Runs you agreed to
    # start or Cancel. Nothing else reads them.
    children: ChildrenAnswer | None = None
    runs_answered: list[int] | None = None
    # The Gate's Step, as a Notification was told: refused if the Run waits at another Gate now.
    expected_step: int | None = None
    # The marks on single findings, which count only with an Answer that has `findings`.
    findings: list[FindingMark] | None = None


# What "Go with recommended" answers, before anything the user typed (ADR-0021).
RECOMMENDED = "Go with recommended"
# The most characters an Answer to a Run that is Asking holds, the phrase above included.
ANSWER_MAX_LENGTH = 10_000


class AskingReply(BaseModel):
    """What the user does about the questions of a Run that is Asking."""

    # The Attempt whose questions this is about, as the Run was served, so that a stale press
    # can't answer a later round's.
    attempt_id: int
    choice: Literal["answer", "recommended", "carry_on"]
    # Required to answer, may follow "Go with recommended", and is ignored when carrying on.
    text: Annotated[str, StringConstraints(strip_whitespace=True)] | None = None

    def answer(self) -> str | None:
        """The Answer as it is kept and the next Attempt is given it, or None to carry on."""
        if self.choice == "carry_on":
            return None
        if self.choice == "answer":
            return self.text or ""
        return f"{RECOMMENDED}\n\n{self.text}" if self.text else RECOMMENDED

    @model_validator(mode="after")
    def _an_answer_holds_1_to_10000_characters(self) -> Self:
        answer = self.answer()
        if answer is not None and not 1 <= len(answer) <= ANSWER_MAX_LENGTH:
            raise ValueError(f"An Answer holds from 1 to {ANSWER_MAX_LENGTH:,} characters.")
        return self


class IssueChangeRead(BaseModel):
    """Whether the Issue now differs from the copy the Run holds; None where that can't be said,
    for an Issue that can't be read now.
    """

    changed: bool | None


class BlockerLink(BaseModel):
    id: int
    number: int
    title: str


class OldBranchRead(BaseModel):
    """The blockers, in Done and merged, whose work the Task's branch lacks (ADR-0039)."""

    blockers: list[BlockerLink]


class RetryRefusalRead(BaseModel):
    """Why a Retry of the Run is refused: the fine code and the Run's-own-Retry message."""

    code: str
    message: str


class RetryRefused(BaseModel):
    offered: Literal[False] = False
    refusal: RetryRefusalRead


class RetryOffered(BaseModel):
    """A Retry of the Run, from `step_key`, with the limits its Attempt starts from and those its
    Agent takes (none for a Step with no Attempt). `brings_children` is whether it brings back the
    Child Runs the Run's Cancel took with it (a Parent Run Cancelled At its Join).
    """

    offered: Literal[True] = True
    step_key: str
    # The earlier Step the Retry goes back to, where the branch moved since the step named by
    # `tested` ran (ADR-0073); else None. `note` says what the Retry then does, or why it fails.
    from_key: str | None = None
    note: str | None = None
    base_limits: dict[str, Any]
    limit_names: list[files.LimitName]
    brings_children: bool


RetryRead = RetryOffered | RetryRefused


def _read_retry(db: Session, run: Run, git: Git) -> RetryOffered | RetryRefused:
    decided = retry_plan.decide(db, run, git)
    if isinstance(decided, retry_plan.Refusal):
        return RetryRefused(refusal=RetryRefusalRead(code=decided.code, message=decided.message))
    return RetryOffered(
        step_key=decided.step.key,
        from_key=None if decided.back_to is None else decided.back_to.key,
        note=None if decided.going_back is None else decided.going_back.note,
        base_limits=decided.base_limits,
        limit_names=list(decided.limit_names),
        brings_children=decided.children is not None,
    )


class AssessmentChangeRead(BaseModel):
    """An Escalate that kept the Track: the Assessment before and after, and why."""

    before: RunAssessmentRead
    after: RunAssessmentRead
    reason: str
    source: AssessmentSource
    track: Track
    place: int


class RunRead(BaseModel):
    id: int
    task_id: int
    task_number: int
    # The Task's Project, which the header links to for its Track picks.
    project_id: int
    workflow_id: str
    workflow_name: str
    # How many Gates the Workflow, as the Run began with it, has.
    gate_count: int
    state: RunState
    task_title: str
    issue_number: int | None
    issue_url: str | None
    # Set where a Trigger began the Run: its label, and when Sync saw the label gained.
    trigger_label: str | None
    trigger_detected_at: datetime | None
    # What the Run recorded as it began (ADR-0061): the Track it runs under, the place of the rule
    # that matched, the Assessment then, what set it (triage, escalation or you) and its reason;
    # all None for a Run on an untriaged Task.
    track: Track | None
    track_place: int | None
    assessment: RunAssessmentRead | None
    assessment_source: AssessmentSource | None
    assessment_reason: str | None
    # Escalates in this Run that left the Track as it was, each as the Run carried on.
    assessment_changes: list[AssessmentChangeRead] | None = None
    # Of a Run that ended at a Step naming a Track: the Track it named and the reason (it moved
    # from `track`), and a note where it changed nothing. None for any other Run.
    track_to: Track | None
    track_to_reason: str | None
    track_note: str | None
    # The Run that began once this one ended with a Track change, and the Run whose Approval this
    # one carries over; None for any other.
    follow_on: RunLinkRead | None
    carried_from: RunLinkRead | None
    # The model chosen at Dispatch, and the key of the Agent whose steps it is for; None if none.
    model: str | None
    model_agent: str | None
    created_at: datetime
    finished_at: datetime | None
    # Of a Queued Run, what it waits for: stopping, cap, session, worktree, blocker, task_blocked
    # or plan_limit, and for plan_limit when the limit resets; None otherwise.
    queued_for: WaitingFor | None
    queued_reset: str | None
    # Of a Queued Run with `queued_for` `task_blocked`: the Tasks it waits for, and what holds each.
    held_by: list[HeldBy]
    # Who Cancelled it: "user", or a code for what else did; None if it was not Cancelled.
    cancelled_by: str | None
    # Of a Run Cancelled for `blocker_dropped`: the blocker's Task and its title then.
    dropped_blocker_id: int | None
    dropped_blocker_number: int | None
    dropped_blocker_title: str | None
    steps: list[StepRead]
    gate: GateRead | None
    # The suggestion of Triage's this Run waits at, or had your Answer on (ADR-0089).
    suggestion: SuggestionRead | None = None
    asking: AskingRead | None
    # Of a Child Run, the Run that began it and the Answer that approved it; None for any other.
    parent: RunLinkRead | None
    approval: ApprovalRead | None
    # Of a Child Run that builds on another: that Child Run, and the commit its branch started
    # from, once its Worktree has been made from the branch of that one; None otherwise.
    blocked_by_run_id: int | None
    base: str | None
    # Of a Child Run whose Issue was edited after cdeck wrote it, a note saying so; else None.
    issue_edit_note: str | None
    # The Child Runs a Delegate step of this Run began, in the order of its list.
    children: list[RunLinkRead]
    # Whether the Task has a later Run than this one, which a Failed or Cancelled Run can't
    # then be retried or accepted from (both are of the latest only).
    superseded: bool
    # Whether the Run reached a step that may change files: the Run page then tells the user to
    # review the code like a stranger's pull request (ADR-0013).
    reached_file_changing_step: bool
    # The Steps of the Workflow as the Run began with it, so that the Run page can show those not
    # reached, which `steps` leaves out.
    outline: list[OutlineStep]
    # Whether a Retry is offered, decided in full for every Run (ADR-0047): the page formats it.
    retry: RetryRead
    # Each step's latest list of findings (ADR-0075), for a Run with a step that has `findings`:
    # empty before any gave one. None for any other Run.
    findings: list[StepFindingsRead] | None
    # Whether the Run is ready to merge (ADR-0073) and why not; None where it is not judged.
    merge_verdict: MergeVerdict | None


class EventsRead(BaseModel):
    """What an Attempt has done so far, in cdeck's own vocabulary, oldest first."""

    events: list[dict[str, Any]]


def _read_attempt(run: Run, step: Step, attempt: Attempt, activity_on: bool) -> AttemptRead:
    read = AttemptRead(
        **{
            **attempt.model_dump(),
            "activity_line": None,
            "activity_at": None,
            "verification": None,
        }
    )
    if attempt.verification is not None and "passed" in attempt.verification:
        read.verification = VerificationRead(**attempt.verification)
    read.activity_line, read.activity_at = activity.shown(attempt, activity_on)
    if (merging := branch_merging.merge_of(attempt)) is not None:
        read.merge = AttemptMergeRead(
            child_branch=merging.child_branch,
            branch=merging.branch,
            files=merging.conflict.paths,
        )
    directory = Path(attempt.directory)
    read.can_steer = can_steer(run, step, attempt)
    read.can_resume = resume_refusal(run, attempt) is None
    refused = extending.refusal(run, step, attempt)
    read.can_extend = refused is None
    if refused is not None and refused[0] == "step_stopping":
        read.extend_blocked = refused[1]
    if attempt.state == "running" and attempt.token_limit is not None:
        # Not in the record until the step ends: the supervisor follows it as it runs.
        used = [
            e["used"]
            for e in records.read_events(directory)
            if e.get("kind") == "tokens_used" and isinstance(e.get("used"), int)
        ]
        read.tokens_used = used[-1] if used else None
    read.steering = records.steering_state(directory, ended=attempt.state != "running")
    return read


def read_run(db: Session, run: Run, runs: Runs) -> RunRead:
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    reads = []
    superseded = is_superseded(db, run)
    activity_on = backends.get_activity_backend(db) is not None
    for step in steps:
        attempts = db.exec(
            select(Attempt).where(Attempt.step_id == step.id).order_by(col(Attempt.number))
        ).all()
        reads.append(
            StepRead(
                **{**step.model_dump(), "output": with_task_numbers(db, step.output)},
                max_passes=repeating.max_passes(step),
                can_accept=not superseded and can_accept(step, attempts[-1] if attempts else None),
                accept_note=(
                    None
                    if superseded
                    else branch_merging.accept_note(step, attempts[-1] if attempts else None)
                ),
                attempts=[_read_attempt(run, step, a, activity_on) for a in attempts],
                resolutions=with_task_numbers(
                    db, branch_merging.resolutions_shown(runs, db, run, step)
                ),
            )
        )
    gate = None
    if (found := waiting_gate(db, run)) is not None:
        step, definition, message = found
        gate = GateRead(
            step_key=step.key,
            message=message,
            answers=files.answer_names(definition),
            effects=[
                AnswerEffectRead(answer=name, effect=effect)
                for name, effect in answer_effects(
                    db, run, steps, step.key, definition, runs.at_a_time()
                )
            ],
            track=_track_now(db, run),
            workflow_name=run.workflow_name,
            workflow_gate_count=_gate_count(run),
            track_change=definition.get("track_change"),
            resolutions=with_task_numbers(
                db, branch_merging.resolutions_shown(runs, db, run, step)
            ),
            findings=read_gate_findings(db, run, definition),
            delegations=[
                DelegationRead(
                    workflow_id=d.workflow_id,
                    workflow_name=d.workflow_name,
                    items=[ChildItemRead(title=t, body=b) for t, b in d.items],
                    problem=d.problem,
                )
                for d in delegations_at(db, run, steps, step.key)
            ],
        )
    asking = None
    if (asked := asking_attempt(db, run)) is not None:
        step, attempt = asked
        asking = AskingRead(
            step_key=step.key,
            attempt_id=attempt.id,
            questions=attempt.questions,
            carry_on_fails=branch_merging.carry_on_fails(step),
        )
    waiting = [s for s in steps if s.waiting_for] if run.state == "queued" else []
    task = db.get(Task, run.task_id)
    project_id = task.project_id
    held = queue_wait.held_by(run, bool(steps), blockers.Blockers.load(db, [project_id]))
    parent = db.get(Run, run.parent_run_id) if run.parent_run_id is not None else None
    children = db.exec(select(Run).where(Run.parent_run_id == run.id).order_by(col(Run.id)))
    follow_on = db.get(Run, run.follow_on_run_id) if run.follow_on_run_id is not None else None
    carried = db.get(Run, run.carried_from_run_id) if run.carried_from_run_id is not None else None
    return RunRead(
        **run.model_dump(),
        task_number=task.number,
        project_id=project_id,
        gate_count=_gate_count(run),
        follow_on=_link(db, follow_on) if follow_on else None,
        carried_from=_link(db, carried) if carried else None,
        parent=_link(db, parent) if parent else None,
        approval=(
            ApprovalRead(gate=run.approved_by_gate, answer=run.approved_answer, at=run.approved_at)
            if run.approved_by_gate
            else None
        ),
        children=[_link(db, child) for child in children],
        superseded=superseded,
        queued_for=queue_wait.queued_for(held, waiting[-1].waiting_for if waiting else None),
        queued_reset=waiting[-1].waiting_reset if waiting else None,
        held_by=held,
        steps=reads,
        gate=gate,
        suggestion=suggestion.of_run(db, run),
        asking=asking,
        outline=outline(run.workflow["steps"]),
        retry=_read_retry(db, run, runs.git),
        findings=read_findings(db, run),
        reached_file_changing_step=reached_file_changing_step(db, run, steps),
    )


def _gate_count(run: Run) -> int:
    """The Gates of the Workflow as the Run began with it."""
    at_gates = holds_at_gate_types()
    return sum(1 for step in files.walk(run.workflow["steps"]) if step["type"] in at_gates)


def _link(db: Session, run: Run) -> RunLinkRead:
    return RunLinkRead(
        run_id=run.id,
        task_id=run.task_id,
        task_number=numbers_of(db, [run.task_id]).get(run.task_id),
        task_title=run.task_title,
        workflow_name=run.workflow_name,
        state=run.state,
        base=run.base,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


def _get_run(db: Session, run_id: int) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise NotFound("run_not_found", f"Run {run_id} does not exist.")
    return run


def _check_model(agents: Mapping[str, Agent], model: str | None, key: str | None) -> str | None:
    """The key of the Agent the Dispatch model belongs to (Claude Code where none is named), None
    with no model. Raises InvalidInput `unknown_model` unless that Agent offers the model.
    """
    if model is None:
        return None
    key = key or CLAUDE_CODE
    default_model.check_model(default_agent.launcher_of(agents, key), model)
    return key


@router.post(
    "/tasks/{task_id}/runs",
    response_model=RunRead,
    status_code=201,
    dependencies=[user_only("Dispatch a Task")],
)
def dispatch_run(
    task_id: int,
    body: RunDispatch,
    session: SessionDep,
    github: GitHubDep,
    runs: RunsDep,
    agents: AgentsDep,
):
    """Dispatch a Workflow on the Task, which is the Approval of a Run. A model its Agent doesn't
    offer is refused with InvalidInput `unknown_model`, and begins nothing.
    """
    model_agent = _check_model(agents, body.model, body.model_agent)
    approved = approval.Approved.from_issue(body.approved)
    run_id = runs.dispatch(
        session, github, task_id, body.workflow_id, approved, body.model, model_agent
    )
    return read_run(session, _get_run(session, run_id), runs)


@router.post(
    "/tasks/{task_id}/track-run",
    response_model=RunRead,
    status_code=201,
    dependencies=[user_only("Dispatch a Task")],
)
def run_on_track(
    task_id: int,
    body: TrackRunDispatch,
    session: SessionDep,
    github: GitHubDep,
    runs: RunsDep,
    read_paths: ReadPathsDep,
    agents: AgentsDep,
):
    """`▷ Run`: Dispatch the Workflow picked for the Task's Track (Triage while untriaged). It is
    refused, with no fallback, where the Track is `human` or the pick is empty or unusable. A model
    its Agent doesn't offer is refused with InvalidInput `unknown_model`, and begins nothing.
    """
    model_agent = _check_model(agents, body.model, body.model_agent)
    task = get_task(session, task_id)
    intake.refuse_in_intake(session, task)  # said before whatever is wrong with the Track
    workflow_id = track_workflow.read_for(session, task, read_paths).require()
    approved = approval.Approved.from_issue(body.approved)
    run_id = runs.dispatch(session, github, task_id, workflow_id, approved, body.model, model_agent)
    return read_run(session, _get_run(session, run_id), runs)


@router.get("/tasks/{task_id}/runs", response_model=list[RunRead])
def list_runs(task_id: int, session: SessionDep, runs: RunsDep):
    """The Task's Runs, the newest first."""
    get_task(session, task_id)
    found = session.exec(select(Run).where(Run.task_id == task_id).order_by(col(Run.id).desc()))
    return [read_run(session, run, runs) for run in found]


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(run_id: int, session: SessionDep, runs: RunsDep):
    return read_run(session, _get_run(session, run_id), runs)


@router.get("/runs/{run_id}/readiness", response_model=readiness.ReadinessRead | None)
def get_readiness(run_id: int, session: SessionDep, git: GitDep):
    """Whether the Run is ready to merge, as far as known, for its page. Writes nothing."""
    return readiness.of_run(session, git, _get_run(session, run_id))


class FileChangeRead(BaseModel):
    path: str
    added: int
    removed: int


class ConflictRead(BaseModel):
    """Another Task whose branch conflicts with the Run's Task branch, and the files that clash."""

    task_id: int
    task_number: int
    issue_number: int | None
    title: str
    files: list[str]
    run_id: int | None  # the Task's latest Run


class EvidenceRead(BaseModel):
    """What the Run page shows besides the Run itself: what the Task's branch changes, its
    Pull request, and the other Tasks whose branch conflicts with it (ADR-0035). Empty for a Task
    with no Worktree branch.
    """

    files: list[FileChangeRead]
    added: int
    removed: int
    pull_request_url: str | None
    conflicts: list[ConflictRead]
    # Why the conflicts could not all be checked, as a sentence to show; None if they all were.
    conflicts_unchecked: str | None


def _other_branches(session: Session, task: Task) -> dict[str, ConflictRead]:
    """The other Tasks of the Project that are not Done and have a Worktree branch, by branch,
    each as a ConflictRead with no files yet. Plain values, as the session is closed before git
    is asked.
    """
    others = parallel_work.other_tasks(session, task)
    latest = dict(
        session.exec(
            select(Run.task_id, func.max(Run.id))
            .where(col(Run.task_id).in_([t.id for t in others]))
            .group_by(Run.task_id)
        ).all()
    )
    return {
        other.worktree_branch: ConflictRead(
            task_id=other.id,
            task_number=other.number,
            issue_number=other.issue_number,
            title=other.title,
            files=[],
            run_id=latest.get(other.id),
        )
        for other in others
        if other.worktree_branch
    }


def _conflicts_with_others(
    git: Git, directory: str, branch: str, others: dict[str, ConflictRead]
) -> tuple[list[ConflictRead], str | None]:
    """The other Tasks whose branch conflicts with this one, and why not all could be checked.
    This never fails: what can't be read is said in the sentence.
    """
    try:
        checked = git.conflicting_files(directory, branch, list(others))
    except GitTooOld:
        return [], "Conflicts with other Tasks can't be checked: this needs git 2.38 or newer."
    except GitError as error:
        return [], f"Conflicts with other Tasks can't be checked: {error}"
    conflicts = [
        others[name].model_copy(update={"files": files}) for name, files in checked.files.items()
    ]
    unchecked = None
    if checked.unreadable:
        names = ", ".join(checked.unreadable)
        unchecked = f"Conflicts with some Tasks can't be checked: could not read {names}."
    return conflicts, unchecked


@router.get("/runs/{run_id}/evidence", response_model=EvidenceRead)
def get_evidence(run_id: int, session: SessionDep, git: GitDep, github: GitHubDep):
    """The diff stats of the Task's branch against the default branch, and the Task's Pull
    request if GitHub shows one. Read when asked, never kept; a read that fails is UpstreamFailure.
    """
    run = _get_run(session, run_id)
    task = get_task(session, run.task_id)
    project = get_project(session, task.project_id)
    repo, directory = project.github_repo, project.working_dir
    branch, worktree, cached = task.worktree_branch, task.worktree_path, task.pull_request_url
    others = _other_branches(session, task) if task.column != "done" and branch else {}
    session.commit()  # no transaction stays open while git or GitHub is asked
    if branch is None or worktree is None:
        return EvidenceRead(
            files=[],
            added=0,
            removed=0,
            pull_request_url=None,
            conflicts=[],
            conflicts_unchecked=None,
        )
    changed = []
    if not deleted_by_hand(worktree):
        try:
            changed = git.diff_stat(worktree, branch)
        except GitError as error:
            raise UpstreamFailure(
                "git_unavailable", f"Could not read what the branch {branch} changes: {error}"
            ) from error
    url = cached
    if repo is not None:
        with contextlib.suppress(GitHubError):  # the link last known stands
            url = github.open_pull_request(repo, branch)
    conflicts, unchecked = (
        _conflicts_with_others(git, directory, branch, others) if others else ([], None)
    )
    return EvidenceRead(
        files=[FileChangeRead(path=f.path, added=f.added, removed=f.removed) for f in changed],
        added=sum(f.added for f in changed),
        removed=sum(f.removed for f in changed),
        pull_request_url=url,
        conflicts=conflicts,
        conflicts_unchecked=unchecked,
    )


@router.post(
    "/runs/{run_id}/cancel", response_model=RunRead, dependencies=[user_only("cancel a Run")]
)
def cancel_run(run_id: int, session: SessionDep, runs: RunsDep):
    """Cancel an unfinished Run, which stops its Agent step. It is the user's doing."""
    runs.cancel(session, run_id)
    return read_run(session, _get_run(session, run_id), runs)


class SteeringMessage(BaseModel):
    attempt_id: int  # the Attempt the sender saw running, which the message is for
    text: str


@router.post(
    "/runs/{run_id}/steer", response_model=RunRead, dependencies=[user_only("steer a Run")]
)
def steer_run(run_id: int, body: SteeringMessage, session: SessionDep, runs: RunsDep):
    """Send the Run's running Agent step a Steering message, which it reads once its current tool
    call finishes. Nothing is stored but a file in the Attempt's directory.
    """
    runs.steer(session, run_id, body.attempt_id, body.text)
    return read_run(session, _get_run(session, run_id), runs)


class TimeExtension(BaseModel):
    attempt_id: int  # the Attempt the sender saw running, which is to be given the time
    minutes: int = Field(ge=1, le=extending.MAX_MINUTES)


@router.post(
    "/runs/{run_id}/extend",
    response_model=RunRead,
    dependencies=[user_only("extend a step's time limit")],
)
def extend_run(run_id: int, body: TimeExtension, session: SessionDep, runs: RunsDep):
    """Give the Run's running Agent step more time before its time limit, which its supervisor
    takes up as it runs. The Attempt's stored limit is raised too, so that a Retry starts with it.
    """
    runs.extend(session, run_id, body.attempt_id, body.minutes)
    return read_run(session, _get_run(session, run_id), runs)


@router.get("/runs/{run_id}/attempts/{attempt_id}/log", response_model=EventsRead)
def get_attempt_log(run_id: int, attempt_id: int, session: SessionDep):
    """The log of an Attempt, which is read-only and kept until the Task is deleted."""
    attempt = session.get(Attempt, attempt_id)
    step = session.get(Step, attempt.step_id) if attempt else None
    if attempt is None or step is None or step.run_id != run_id:
        raise NotFound("attempt_not_found", f"Run {run_id} has no Attempt {attempt_id}.")
    return EventsRead(events=records.read_events(Path(attempt.directory)))


@router.post(
    "/runs/{run_id}/attempts/{attempt_id}/resume",
    response_model=TaskRead,
    dependencies=[user_only("resume a Run")],
)
def resume_attempt(
    run_id: int,
    attempt_id: int,
    body: TaskOpenSession,
    session: SessionDep,
    host: SessionHostDep,
    agents: AgentsDep,
    git: GitDep,
    changed: ChangedDep,
    wip_limit: WipLimitDep,
):
    """Resume an Agent step's conversation in a Session, once its Run has ended."""
    options = sessions.OpenOptions(**body.model_dump())
    task = sessions.resume_attempt(
        session, host, agents, git, changed, run_id, attempt_id, options, wip_limit=wip_limit
    )
    return _read_task(task, host)


@router.post(
    "/runs/{run_id}/retry", response_model=RunRead, dependencies=[user_only("retry a Run")]
)
def retry_run(run_id: int, body: RunRetry, session: SessionDep, github: GitHubDep, runs: RunsDep):
    """Retry a Failed or Cancelled Run from the Step where it ended, which is an Approval."""
    runs.retry(
        session,
        github,
        run_id,
        body.limits.model_dump(exclude_none=True),
        approval.Approved.from_issue(body.approved),
        {task_id: approval.Approved.from_issue(text) for task_id, text in body.children.items()}
        if body.children is not None
        else None,
    )
    return read_run(session, _get_run(session, run_id), runs)


class RunAccept(BaseModel):
    # Needed for every Task, as at Dispatch, since Accepting is an Approval too.
    approved: ApprovedText | None = None


@router.post(
    "/runs/{run_id}/accept", response_model=RunRead, dependencies=[user_only("accept a Run")]
)
def accept_run(run_id: int, body: RunAccept, session: SessionDep, github: GitHubDep, runs: RunsDep):
    """Accept the branch and tag changes a failed Step made and carry the Run on, which is an
    Approval. Only for a Step that failed solely because branches or tags changed.
    """
    runs.accept(session, github, run_id, approval.Approved.from_issue(body.approved))
    return read_run(session, _get_run(session, run_id), runs)


@router.post(
    "/runs/{run_id}/answer", response_model=RunRead, dependencies=[user_only("answer a Gate")]
)
def answer_gate(run_id: int, body: RunAnswer, session: SessionDep, runs: RunsDep):
    """Answer the Gate the Run waits at. The Answer is final."""
    marks = {(m.step_key, m.number): m.state for m in body.findings or []}
    runs.answer(
        session,
        run_id,
        body.answer,
        body.note,
        body.expected_step,
        marks,
        children=body.children,
        runs_answered=body.runs_answered,
    )
    return read_run(session, _get_run(session, run_id), runs)


@router.post(
    "/runs/{run_id}/asking",
    response_model=RunRead,
    dependencies=[user_only("answer an Agent that is asking")],
)
def reply_to_asking(run_id: int, body: AskingReply, session: SessionDep, runs: RunsDep):
    """Answer the questions the Run is Asking, which runs the Step again, or carry on without
    answering, which lets the Step succeed as it stands. Either is final.
    """
    if (answer := body.answer()) is None:
        runs.carry_on(session, run_id, body.attempt_id)
    else:
        runs.answer_questions(session, run_id, body.attempt_id, answer)
    return read_run(session, _get_run(session, run_id), runs)


@router.get("/runs/{run_id}/text-change", response_model=IssueChangeRead)
def get_issue_change(run_id: int, session: SessionDep, github: GitHubDep):
    """Whether the Task's title, body, Notes or the Issue's Comments differ from the Run's copy,
    which a Gate or an Asking Run shows as a warning that does not block its Answer.
    """
    run = _get_run(session, run_id)
    task = session.get(Task, run.task_id)
    if task is None or task_text.issue_moved(run, task):
        return IssueChangeRead(changed=None)
    try:
        read = task_text.read(session, github, task)
    except (RuleViolation, UpstreamFailure):
        return IssueChangeRead(changed=None)
    linked = run.issue_number is not None
    held = (
        (run.issue_title if linked else run.task_title) or "",
        (run.issue_body if linked else run.task_body) or "",
        tuple((c.get("author"), c.get("text")) for c in run.issue_comments or []),
    )
    same = (read.title, read.body, read.comments) == held
    return IssueChangeRead(
        changed=not (same and approval.same_notes(read.notes, run.task_notes or []))
    )


@router.get("/runs/{run_id}/old-branch", response_model=OldBranchRead)
def get_old_branch(run_id: int, session: SessionDep, git: GitDep):
    """The blockers known to be merged whose work the Task's existing branch lacks, which the page
    of an unfinished Run shows as a warning. It asks git as it is read.
    """
    run = _get_run(session, run_id)
    lacking = old_branch.lacking_blockers(session, git, run)
    return OldBranchRead(
        blockers=[BlockerLink(id=t.id, number=t.number, title=t.title) for t in lacking]
    )


@router.get("/runs/{run_id}/text", response_model=ApprovedText)
def get_run_issue(run_id: int, session: SessionDep, github: GitHubDep):
    """The Task's text as it is now, which Retrying or Accepting the Run would approve. It asks
    nothing of the Workflow file: both carry on with the Run's own copy.
    """
    run = _get_run(session, run_id)
    task = get_task(session, run.task_id)
    if task_text.issue_moved(run, task):
        raise RuleViolation("task_changed", "The Task is no longer linked to the Issue.")
    return ApprovedText.from_read(task_text.read(session, github, task))


class ReturningChildRead(BaseModel):
    run_id: int
    task_id: int
    task_number: int
    title: str
    text: ApprovedText  # what the Parent's Retry approves for it


class ExcludedReasonRead(BaseModel):
    code: str
    message: str
    blocker_task_id: int | None = None  # the child it builds on, for "builds on" codes
    blocker_task_number: int | None = None


class ExcludedChildRead(BaseModel):
    run_id: int
    task_id: int
    task_number: int | None  # None for a Task that is gone
    title: str
    reason: ExcludedReasonRead


class ParentRetryRead(BaseModel):
    """What a Retry of a Parent Run cancelled At a Join brings back: `offered` is False for any
    other Run, and for a Parent with no Child Run that was cancelled with it.
    """

    offered: bool
    returning: list[ReturningChildRead] = []
    excluded: list[ExcludedChildRead] = []


@router.get("/runs/{run_id}/parent-retry", response_model=ParentRetryRead)
def get_parent_retry(run_id: int, session: SessionDep, github: GitHubDep):
    """Which Child Runs a Retry of the Parent Run would bring back, with the text each would be
    approved with, and which stay Cancelled and why.
    """
    parent = _get_run(session, run_id)
    outcome = retry_plan.parent_plan(session, parent)
    if not outcome.offered:
        return ParentRetryRead(offered=False)
    returning = []
    for child in outcome.returning:
        task = get_task(session, child.task_id)
        text = ApprovedText.from_read(task_text.read(session, github, task))
        returning.append(
            ReturningChildRead(
                run_id=child.id,
                task_id=task.id,
                task_number=task.number,
                title=task.title,
                text=text,
            )
        )
    excluded = []
    blocker_numbers = numbers_of(session, [i.reason.blocker_task_id for i in outcome.excluded])
    for item in outcome.excluded:
        task = session.get(Task, item.run.task_id)
        excluded.append(
            ExcludedChildRead(
                run_id=item.run.id,
                task_id=item.run.task_id,
                task_number=task.number if task is not None else None,
                title=task.title if task is not None else (item.run.task_title or ""),
                reason=ExcludedReasonRead(
                    code=item.reason.code,
                    message=item.reason.message,
                    blocker_task_id=item.reason.blocker_task_id,
                    blocker_task_number=blocker_numbers.get(item.reason.blocker_task_id),
                ),
            )
        )
    return ParentRetryRead(offered=True, returning=returning, excluded=excluded)
