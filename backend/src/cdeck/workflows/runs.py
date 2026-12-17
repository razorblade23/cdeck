"""Runs: Dispatch, and carrying a Run through its Steps (ADR-0011, ADR-0012, ADR-0015).

An Agent step is put in the hands of a supervisor that outlives cdeck, so cdeck only starts it and
then looks, now and when it is back up, at what the supervisor has recorded. A Run never moves a
Card, counts toward the WIP limit or stops a Session, so nothing here touches those.
"""

import json
import logging
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, NamedTuple, cast
from uuid import uuid4
from weakref import WeakValueDictionary

from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match
from sqlalchemy import Engine, event, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as SASession
from sqlmodel import Session, col, select

from cdeck.agents.launcher import Launcher
from cdeck.agents.ollama.stepping import LocalModelStepAdapter
from cdeck.agents.skill_lister import SkillLister, skill_is_known
from cdeck.agents.step_adapter import StepAdapter
from cdeck.board import (
    backends,
    default_model,
    labels,
    merge_check,
    merging,
    track_workflow,
    tracks,
)
from cdeck.board.errors import DomainError, InvalidInput, NotFound, RuleViolation, UpstreamFailure
from cdeck.board.models import Project, Task, Track, TrackSource, as_utc, utcnow
from cdeck.board.projects import get_project, require_repo
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_same_task, get_task, identity_of
from cdeck.board.turns import TurnTaken, project_turn, turn_to_open
from cdeck.board.uploaded_files import owner_of, scope_of
from cdeck.board.workflow_listing import unusable_reason, validation_context
from cdeck.board.worktrees import (
    add_worktree,
    branch_name,
    needs_new_worktree,
    remove_done_worktree,
    session_directory,
)
from cdeck.db import lock_out_other_changes
from cdeck.git import BranchNotRestored, Git, GitError, MergeConflict
from cdeck.github import GitHub, GitHubError
from cdeck.session_errors import SessionHostError
from cdeck.session_host import SessionHost
from cdeck.workflows import (
    approval,
    cancelling,
    checks,
    extending,
    files,
    label_triggers,
    local_steps,
    merge_steps,
    moved_issue_keys,
    occupancy,
    plan_hold,
    queue_wait,
    records,
    rendering,
    run_blockers,
    run_children,
    stacking,
    task_creating,
    task_steps,
    task_text,
    triggered_text,
)
from cdeck.workflows import (
    context as local_context,
)
from cdeck.workflows.activity import ActivityLines
from cdeck.workflows.models import (
    ATTEMPT_STEP_TYPES,
    UNFINISHED_RUN_STATES,
    Attempt,
    Run,
    Step,
    StoppingAgent,
    TriggerFiring,
    TriggerNote,
    WaitingFor,
    in_start_order,
)
from cdeck.workflows.notifications import RunEvent, RunNotification, RunNotifier
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.validation_context import ValidationContext

logger = logging.getLogger(__name__)

# What an Agent step is held to when its file names no limit: the time and spend limit can never
# be dropped (ADR-0013).

DEFAULT_LIMITS = {"minutes": 30, "usd": 5.0, "turns": None}
DEFAULT_CODEX_TOKENS = 2_000_000


def _agent_of_step(run: Run, definition: dict[str, Any]) -> str:
    """The key of the Agent a step of the Run is run by: only an Agent step may name one."""
    if definition["type"] != "agent":
        return files.CLAUDE_CODE
    return files.agent_of(run.workflow, definition)


def default_limits(agent: str) -> dict[str, Any]:
    """What an Agent step is held to where its file names no limit: Codex counts tokens, with no
    spend or turns to limit (ADR-0030).
    """
    if agent == files.CODEX:
        return {"minutes": 30, "tokens": DEFAULT_CODEX_TOKENS}
    return dict(DEFAULT_LIMITS)


# Why a Step failed, in words for the user, by the code of its reason.
FAILURE_TEXT = {
    "error_result": "The Agent reported an error.",
    "no_structured_output": "The Agent finished without the structured output the step asks for.",
    "unknown_skill": "The Agent has no such skill.",
    "abandoned_background_work": "The Agent left work running in the background.",
    "sandbox_unavailable": "The sandbox could not be used, so nothing was run.",
    "time_limit": "The step ran out of time.",
    "spend_limit": "The step reached its spend limit.",
    "token_limit": "The step reached its token limit.",
    "turn_limit": "The step reached its limit of turns.",
    "interrupted": "The step was interrupted before it finished, such as by a reboot.",
    "stopped_by_plan_limit": "The Agent could not go on because a Plan limit was reached.",
    "output_not_matching_schema": "What the Agent returned does not match the step's output.",
    "fails_on": "The step's outcome is one the Workflow says fails it.",
    "condition_without_value": "The Condition reads a value that there is none of.",
    "prompt_not_rendered": "The step's text names a value that there is none of.",
    "issue_not_writable": "The Task is no longer Linked to the open Issue the Run began with.",
    "task_gone": "The Task is gone.",
    "note_empty": "The step's Note came out empty.",
    "note_too_long": "The step's Note is longer than a Note may be.",
    "issue_step_moved": "An Issue step only comments on the Issue now, so this step wrote nothing.",
    "github_failed": "GitHub could not be written to. What was written is not undone.",
    "list_invalid": "The list the step creates Tasks from is not a list of titles and bodies.",
    "list_too_long": "The list is longer than the step allows, so nothing was created.",
    "children_not_listed": "The step it hands over has no list of Tasks that were created.",
    "blockers_conflict": (
        "The Child Runs this one builds on do not merge: its Worktree is as it was."
    ),
    "child_workflow_unusable": "The Workflow the Child Runs are to carry out can't be used.",
    "child_task_unavailable": "A Task the step hands over can't take a Run.",
    "combine_conflict": "The Child Runs' branches do not merge: nothing was changed.",
    "branch_not_restored": (
        "A merge failed and the Parent Task's branch could not be put back as it was: it may "
        "hold some of the merges."
    ),
    "worktree_dirty": (
        "The Parent Task's Worktree has unfinished work: nothing was merged. Commit or discard "
        "it, then Retry."
    ),
    "parallel_sessions_off": "The step changes files, which needs Parallel Sessions: they are off.",
    "worktree_failed": "The Task's Worktree could not be made or used.",
    "base_unavailable": (
        "A branch the step needs, a Child Run's, is gone, can't be read or no longer holds the "
        "commit that Run Completed with."
    ),
    "nothing_committed": (
        "The Child Run finished with no commit ahead of the branch it began from. The Agent "
        "step has to commit its work: cdeck never does."
    ),
    "refs_changed": "A branch or tag other than the Task's branch changed while the step ran.",
    "nested_configuration_changed": (
        "The step changed Agent configuration below the top of its directory."
    ),
    "checks_unavailable": "Branches, tags and Agent configuration could not be checked.",
    "read_path_refused": "A Grant of the step names a path that no step may read.",
    "backend_not_set": "The Backend the step names is not in the settings any more.",
    "backend_not_answering": "The Backend did not answer.",
    "prompt_too_long": "The prompt does not fit the Backend's context, with room for the answer.",
    # A Merge step holds back rather than guesses (ADR-0042). Each says what to do, and each Retry
    # takes the branch as it then stands.
    "merge_unavailable": (
        "The Task's branch can't be merged now, so nothing was merged. Deal with what is said, "
        "then Retry: it takes the branch as it then stands."
    ),
    "merge_wrong_base": (
        "The Task's open Pull request merges into a branch other than the default branch, and "
        "cdeck merges only into the default branch, so nothing was merged. Merge it on GitHub, "
        "or have it merge into the default branch, then Retry."
    ),
    "merge_conflict": (
        "The branch conflicts with the default branch, so nothing was merged. Resolve the "
        "conflict in a Session on this Task, then Retry: it takes the branch as it then stands."
    ),
    "merge_unchecked": (
        "Git could not say whether the branch is safe to merge, so nothing was merged. Deal with "
        "what is said, then Retry: it takes the branch as it then stands."
    ),
    "merge_github_changes": (
        "The branch changes files under .github/, which can run on GitHub once merged, so nothing "
        "was merged. Look at them. If they are right, Merge the Task yourself, and a Retry then "
        "finds it merged; if not, take them out in a Session, then Retry: it takes the branch as "
        "it then stands."
    ),
    "merge_worktree_dirty": (
        "The Task's Worktree has work that is not committed, so it would not be merged. Commit it "
        "or discard it in a Session, then Retry: it takes the branch as it then stands."
    ),
    "merge_branch_moved": (
        "The branch changed after the last step of this Run that changes files, so nothing was "
        "merged. Look at what was added in a Session. If it is right, Retry: it takes the branch "
        "as it then stands."
    ),
    "merge_branch_unknown": (
        "Where the branch stood after the last step of this Run that changes files was not "
        "recorded, so nothing was merged. Look at the branch in a Session, then Retry: it takes "
        "the branch as it then stands."
    ),
    "merge_check_failed": (
        "A check failed on the commit that would be merged, so nothing was merged. Fix it in a "
        "Session, then Retry: it takes the branch as it then stands."
    ),
    "merge_checks_timeout": (
        "The checks of the commit that would be merged had not finished after 60 minutes, so "
        "nothing was merged. Look at them on GitHub, then Retry."
    ),
    "merge_checks_unread": (
        "GitHub could not be asked for the checks of the commit that would be merged in the 60 "
        "minutes the step waited, so nothing was merged. Retry once GitHub answers."
    ),
    "merge_github_unavailable": (
        "GitHub could not be asked, so nothing was merged. Retry once it answers: it takes the "
        "branch as it then stands."
    ),
    "merge_push_failed": (
        "The branch could not be pushed, so nothing was merged. Deal with what is said, then "
        "Retry: it takes the branch as it then stands."
    ),
    "merge_refused": (
        "GitHub did not merge the Pull request, so the branch is as it was. Deal with what is "
        "said, or Merge it yourself, then Retry: it takes the branch as it then stands. If GitHub "
        "took the request but has not merged it yet, as with a merge queue, nothing was "
        "recorded: once GitHub merges it, a Sync finishes the Task."
    ),
}


# The Steps cdeck carries out itself when the Run is looked at, with no transaction open.
_CARRIED_OUT_STEP_TYPES = ("issue", "task", "delegate", "combine", "merge")


def merged_record(task: Task) -> dict[str, Any] | None:
    """What a Task in Done records of its merge into the default branch, in the shape of a
    Merge step's output; None if it records none, or is not in Done.
    """
    if (
        task.column != "done"
        or task.merged_pull_request_at is None
        or task.merged_pull_request_url is None
        or task.merge_commit is None
    ):
        return None
    return {"pull_request": task.merged_pull_request_url, "merge_commit": task.merge_commit}


def merged_grants(document: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """The grants a Step names, added up: domains and paths together, a switch on if any is,
    and the longest command timeout.
    """
    merged: dict[str, Any] = {
        "domains": [],
        "read": [],
        "web_tools": False,
        "unix_sockets": False,
        "command_minutes": None,
    }
    for name in names:
        grant = document.get("grants", {}).get(name, {})
        for key in ("domains", "read"):
            merged[key] += [item for item in grant.get(key, []) if item not in merged[key]]
        merged["web_tools"] = merged["web_tools"] or bool(grant.get("web_tools"))
        merged["unix_sockets"] = merged["unix_sockets"] or bool(grant.get("unix_sockets"))
        minutes = grant.get("command_minutes")
        if minutes is not None:
            merged["command_minutes"] = max(minutes, merged["command_minutes"] or 0)
    return merged


def schema_problem(schema: dict[str, Any] | None, output: Any) -> str | None:
    """What is wrong with the output by the step's `output` schema, or None if nothing is."""
    if not schema:
        return None
    error = best_match(Draft202012Validator(schema).iter_errors(output))
    if error is None:
        return None
    where = "".join(f"[{part}]" for part in error.absolute_path)
    return f"{where}: {error.message}" if where else error.message


def matching_field(named: dict[str, list[str]] | None, output: Any) -> str | None:
    """The field of the output that has one of the values `named` gives for it, or None. It is how
    a step's `fails_on` and its `ask.when` are matched: values as text, as a Condition matches its
    cases.
    """
    if not named or not isinstance(output, dict):
        return None
    for field, values in named.items():
        if field in output and rendering.as_text(output[field]) in values:
            return field
    return None


def fails_on_problem(fails_on: dict[str, list[str]] | None, output: Any) -> str | None:
    """Which field of the output has a value the step's `fails_on` names, in words, or None."""
    if (field := matching_field(fails_on, output)) is None:
        return None
    return f"{field} is {rendering.as_text(output[field])}."


def questions_of(ask: dict[str, Any] | None, output: Any) -> str | None:
    """The questions the output asks by the step's `ask`, or None if it asks nothing."""
    if not ask or matching_field(ask["when"], output) is None:
        return None
    return rendering.as_text(output[ask["questions"]])


def track_change(track: dict[str, Any] | None, output: Any) -> tuple[Track, str] | None:
    """The Track and reason an output gives by the step's `track`, or None if it gives none."""
    if not track or matching_field(track["when"], output) is None:
        return None
    # The file's `enum` for the value is held to Tracks when the file is read.
    named = cast(Track, rendering.as_text(output[track["value"]]))
    reason = rendering.as_text(output[track["reason"]])
    # `overlaps` is an advisory hint: it only adds to the reason, never changes the Track.
    numbers = output.get(track["overlaps"]) if "overlaps" in track else None
    if isinstance(numbers, list):
        seen = list(dict.fromkeys(n for n in numbers if isinstance(n, int)))
        if seen:
            reason = f"{reason.rstrip()} Overlaps open {', '.join(f'#{n}' for n in seen)}."
    return named, reason


# The key of the Gate cdeck adds to a Run whose Track change needs the user's go. A file's Step
# can't have a colon in its id, so no file's Step has this key.
TRACK_GATE_KEY = "cdeck:track"
# The Answers of the Track Gate: `go` changes the Track, `no` leaves it.
TRACK_GO, TRACK_NO = "go", "no"


def offering_tracks(schema: dict[str, Any] | None, track: dict[str, Any] | None, names: list[str]):
    """The step's `output` schema as an Attempt is given it: the field its `track.value` names
    holds only the Tracks `names` (ADR-0043). A hand-written `enum` keeps its order, less any
    Track removed since; a text field without one is given them all.
    """
    if not schema or not track or track.get("value") not in schema.get("properties", {}):
        return schema
    field = dict(schema["properties"][track["value"]])
    if isinstance(field.get("enum"), list):
        kept = [v for v in field["enum"] if rendering.as_text(v) in names]
        field["enum"] = kept or names
    else:
        field["enum"] = list(names)
    return {**schema, "properties": {**schema["properties"], track["value"]: field}}


def values_of(
    run: Run, steps: list[Step], context: Callable[[str], str] | None = None
) -> rendering.Values:
    """What `{{ ... }}` may name: the Task's text (as `task` and `issue`), the Task's title,
    what earlier Steps gave, which for a Gate is its `answer` and `note`, and, where there is a
    `context`, the local context names it works out when a text first names one.
    """
    values: dict[str, Any] = {"task.title": run.task_title}
    if run.issue_number is not None:
        heading, title, body = f"Issue #{run.issue_number}", run.issue_title, run.issue_body
    else:
        heading, title, body = f"Task T-{run.task_id}", run.task_title, run.task_body
    values["task"] = values["issue"] = rendering.task_text(
        heading, title, body, run.task_notes, run.issue_comments
    )
    for step in steps:
        for name, value in (step.output or {}).items():
            values[f"{step.key}.{name}"] = value
    return rendering.Values(values, context)


def reached_file_changing_step(run: Run, steps: list[Step]) -> bool:
    """Whether the Run has reached an Agent step that may change files, which is what the Run page
    tells the user to review the code of like a stranger's pull request (ADR-0013).
    """
    return any(
        step.type == "agent"
        and step.state != "skipped"
        and _definition(run, step.key).get("changes_files", True)
        for step in steps
    )


def last_attempt(db: Session, step_id: int) -> Attempt | None:
    """The newest Attempt of a Step, or None where it has had none."""
    query = select(Attempt).where(Attempt.step_id == step_id).order_by(col(Attempt.number).desc())
    return db.exec(query).first()


# Why a Run in a state other than running refuses a Steering message, as reason and message.
_NOT_STEERABLE_RUN = {
    "queued": ("run_queued", "The Run is Queued, with no step running to steer."),
    "asking": ("run_asking", "The Run is Asking. Answer its questions instead."),
    "at_gate": ("run_at_gate", "The Run is At a Gate. Answer the Gate instead."),
    "at_join": ("run_at_join", "The Run is At a Join, with no step running to steer."),
}


def steering_refusal(
    run: Run, step: Step | None, attempt: Attempt | None, attempt_id: int | None = None
) -> tuple[str, str] | None:
    """The reason and message with which a Steering message is refused, or None where the Attempt
    may be sent one (ADR-0027): it runs, in an Agent step of a Run that runs, its supervisor takes
    Steering messages, it has not been told to stop, and no earlier message is still Pending.
    With an `attempt_id`, it must be that of this Attempt, the one the sender saw.
    """
    if run.state in _NOT_STEERABLE_RUN:
        return _NOT_STEERABLE_RUN[run.state]
    if (
        attempt is None
        or step is None
        or step.type != "agent"
        or run.state != "running"
        or step.state != "running"
        or attempt.state != "running"
    ):
        return "not_steerable", "The Run has no running Agent step to steer."
    if attempt_id is not None and attempt.id != attempt_id:
        return "attempt_superseded", "That Attempt is not the one running now."
    directory = Path(attempt.directory)
    if (directory / "cancel").exists():
        return "step_stopping", "The step is stopping, so it can't be steered."
    if not records.takes_steering(directory):
        return (
            "steering_unsupported",
            "This Attempt's supervisor is from an earlier cdeck, which takes no Steering messages.",
        )
    if records.steering_state(directory) == "pending":
        return "steering_pending", "A Steering message is still Pending. Wait until it is read."
    return None


def can_steer(run: Run, step: Step, attempt: Attempt) -> bool:
    """Whether the Attempt may be sent a Steering message now."""
    return steering_refusal(run, step, attempt) is None


def asking_attempt(db: Session, run: Run) -> tuple[Step, Attempt] | None:
    """The Step of a Run that is Asking and the Attempt that asked, whose questions await the
    user's Answer, or None for a Run that is not Asking.
    """
    if run.state != "asking":
        return None
    query = select(Step).where(
        Step.run_id == run.id, col(Step.type).in_(ATTEMPT_STEP_TYPES), Step.state == "waiting"
    )
    step = db.exec(query).first()
    if step is None:
        return None
    attempt = last_attempt(db, step.id)
    return None if attempt is None else (step, attempt)


def waiting_gate(db: Session, run: Run) -> tuple[Step, dict[str, Any], str] | None:
    """The Step a Run At a Gate waits at, its definition and its message as the user is shown it,
    or None for a Run that is not At a Gate.
    """
    if run.state != "at_gate":
        return None
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    step = next((s for s in steps if s.type == "gate" and s.state == "waiting"), None)
    if step is None:
        return None
    definition = step_definition(run, step)
    if step.key == TRACK_GATE_KEY:  # cdeck wrote it, with an Agent's reason in it: no references
        return step, definition, definition["message"]
    try:
        message = rendering.render(definition["message"], values_of(run, steps))
    except rendering.RenderError:  # the file's check makes this unlikely; show the text as it is
        message = definition["message"]
    return step, definition, message


# The `Runs` of each database, for the listeners below, which hear the commits of every app in the
# process. Held weakly, so that an app no longer used is freed.
_runs_on: WeakValueDictionary[Engine, "Runs"] = WeakValueDictionary()


class Runs:
    """Dispatches Runs and carries them on. `changed` tells open pages of a change made apart
    from a request.
    """

    def __init__(
        self,
        engine: Engine,
        adapter: StepAdapter,
        git: Git,
        changed: Callable[[], object],
        notifier: RunNotifier | None = None,
        github: GitHub | None = None,
        sync: Callable[[int], object] | None = None,
        session_host: SessionHost | None = None,
        agent_step_limit: int = 1,
        plan_hold_percent: int | None = None,
        agent_step_ceiling: int | None = None,
        *,
        read_only_step_limit: int = 3,
        read_paths: ReadPathPolicy,
        local_adapter: LocalModelStepAdapter | None = None,
        agent_adapters: Mapping[str, StepAdapter] | None = None,
        skill_listers: Mapping[str, SkillLister] | None = None,
        launchers: Mapping[str, Launcher] | None = None,
        stopping: threading.Event | None = None,
    ) -> None:
        """`github` is what an Issue step writes through, and `sync(project_id)` is how a Sync of
        the Project is run after it (ADR-0010, ADR-0003). Without them Issue steps fail.

        `session_host` tells which Tasks have a Session, which an Agent step waits for;
        `agent_step_limit` is how many Agent steps that change files may run at once in each
        Project, `read_only_step_limit` how many read-only steps (Agent steps that don't change
        files, Model steps on Claude), and `agent_step_ceiling` how many of both across all
        Projects, None for no ceiling (ADR-0012, ADR-0035). Without a
        host, no Task has a Session. `plan_hold_percent` holds a step while a Plan limit is at or
        above it (ADR-0017); None holds nothing. `read_paths` is what the read paths of a Grant are
        held to, when its file is read and again when a step is about to start (ADR-0013).
        `local_adapter` is the one a Model step on a local Backend is run by (ADR-0028).
        `adapter` runs the steps of Claude Code, and `agent_adapters` those of the other Agents by
        key (ADR-0030). `skill_listers` lists the skills of the Agents whose adapters check a step's
        skill before launch. `launchers` tells which models each Agent offers: without one, an
        Agent's Default model is taken as stored.
        """
        self._engine = engine
        self._launchers = dict(launchers or {})
        self._adapters: dict[str, StepAdapter] = {
            files.CLAUDE_CODE: adapter,
            **(agent_adapters or {}),
        }
        self._skill_listers = dict(skill_listers or {})
        self._stopping = stopping or threading.Event()
        self._local_adapter = local_adapter or LocalModelStepAdapter()
        self._git = git
        self._changed = changed
        self._steer_lock = threading.Lock()
        self._looking_lock = threading.Lock()
        self._being_looked_at: set[int] = set()  # the Runs a look is at, in memory only
        self._github = github
        self._sync = sync
        self._notifier = notifier
        self._session_host = session_host
        self._agent_step_limit = agent_step_limit
        self._read_only_step_limit = read_only_step_limit
        self._agent_step_ceiling = agent_step_ceiling
        self._plan_hold_percent = plan_hold_percent
        self._read_paths = read_paths
        self.activity = ActivityLines(engine, self._activity_has_room, changed)
        # What a thread's transaction has made due once it has committed (see `_Due`).
        self._due = threading.local()
        # The Projects whose turn is held to make a Queued step's Worktree.
        self._making_worktrees: set[int] = set()
        _runs_on[engine] = self

    def _announce_cancels(self, pending: list[tuple[int, int]]) -> None:
        if self._notifier is None:
            return
        for run_id, task_id in pending:
            self._notifier.send(
                RunNotification("cancelled", run_id, task_id, "The Run was cancelled.")
            )

    def _notify(self, event: RunEvent, run: Run, text: str) -> None:
        """Call for a Notification, to be sent when the transaction in hand commits."""
        assert run.id is not None
        self._what_is_due().notifications.append(RunNotification(event, run.id, run.task_id, text))

    def _what_is_due(self) -> "_Due":
        due: _Due | None = getattr(self._due, "due", None)
        if due is None:
            due = self._due.due = _Due()
        return due

    def _do_what_is_due(self) -> None:
        """After the commit: send the Notifications called for, then ask git about the blockers of
        the Tasks of Follow-on Runs begun in it, which may free them before the observer's look.
        """
        due, self._due.due = self._what_is_due(), _Due()
        for notification in due.notifications:
            if self._notifier is not None:
                self._notifier.send(notification)
        for task_id in due.git_checks:
            with Session(self._engine) as db:
                self._check_merges(db, task_id)

    def _forget_what_is_due(self) -> None:
        """Before a transaction: drop what an earlier one that never committed made due."""
        self._due.due = _Due()

    # --- Dispatch ------------------------------------------------------------------------

    def dispatch(
        self,
        db: Session,
        github: GitHub,
        task_id: int,
        workflow_id: str,
        approved: approval.Approved | None,
        model: str | None,
        model_agent: str | None = None,
    ) -> int:
        """Begin a Run of the Workflow on the Task, which the user approved by Dispatching it,
        and return its id. The Workflow file is read afresh, and so is the Task's Issue, which
        must be as approved. `model`, which the caller has checked its Agent `model_agent` offers
        (Claude Code where none is given), is what that Agent's steps run with, over their own
        `model:` (see `_model`).

        Raises NotFound, RuleViolation, InvalidInput or UpstreamFailure for what stops it.
        """
        task = get_task(db, task_id)
        workflow = self._read_workflow(db, task, workflow_id)
        text = None
        if task.issue_number is not None:
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)
        self._check_merges(db, task_id)  # git is asked before the write lock, not under it

        lock_out_other_changes(db)
        task = get_task(db, task_id)
        if task.issue_number != (text.number if text else None):
            raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
        self._check_task(db, task)
        if text is None:  # a Local Task's text is cdeck's own, read now that changes are locked out
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)
        assert workflow.document is not None
        run = Run(
            task_id=task_id,
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            workflow=workflow.document,
            **task_text.held_text(text),
            model=model,
            model_agent=(model_agent or files.CLAUDE_CODE) if model is not None else None,
            **track_workflow.run_fields(task),
        )
        return self.begin_approved(db, run, task)

    def begin_approved(self, db: Session, run: Run, task: Task) -> int:
        """Begin a Run that the user approved and that the caller prepared with the write lock
        held, and return its id. A Dispatch is one; so is Run children (ADR-0037).
        """
        db.add(run)
        if task.track_awaits_dispatch:  # your Dispatch is what the Task was waiting for
            task.track_awaits_dispatch = False
            db.add(task)
        try:
            db.flush()
        except IntegrityError as error:  # an unfinished Run another request began meanwhile
            db.rollback()
            raise _already_has_a_run() from error
        assert run.id is not None
        self._forget_what_is_due()
        self._begin_next(db, run, task)
        run_id = run.id
        db.commit()
        self._do_what_is_due()
        if run.state == "queued":  # may only be waiting for its Worktree to be made
            self._try_to_start(db, run_id)
        self._changed()
        return run_id

    def _check_merges(self, db: Session, task_id: int) -> None:
        """Ask git whether the blockers in Done of a Task, whose Run is about to begin, are merged.
        It is done where no write lock is held, and never at the observer's looks (ADR-0040): a
        stale answer must not start the Run, and a blocker already merged lets it start at once.
        """
        try:
            merge_check.check_blockers_of(db, self._git, task_id)
        except Exception:
            logger.exception("Checking the merges of the blockers of Task %s", task_id)
            db.rollback()

    # --- Triggers (ADR-0018) -------------------------------------------------------------

    def begin_triggered(self, project_id: int) -> None:
        """Begin a Run for each Label you added that has not been carried out, in the order the
        Labels were added, so they Queue in that order behind the cap on Agent steps. A gain that
        can't begin one is dropped, not queued, with a note on the Task's Card.

        A gain on a Linked Task whose Issue can't be read now stays, and is tried at the next Sync
        or start.
        """
        with Session(self._engine) as db:
            query = (
                select(TriggerFiring.id)
                .where(TriggerFiring.project_id == project_id)
                .order_by(col(TriggerFiring.id))
            )
            ids = list(db.exec(query))
        for firing_id in ids:
            self._begin_one_triggered(firing_id)

    def _triggered_problem(
        self, db: Session, firing: TriggerFiring
    ) -> tuple[Task | None, files.WorkflowFile | None, tuple[str, str] | None]:
        """The Task and Workflow a gain would begin a Run of, or why it can't: a code and the
        words for it. The Task is None where it is gone.
        """
        task = db.get(Task, firing.task_id)
        if task is None:
            return None, None, ("task_gone", "The Task is gone.")
        if task.issue_number != firing.issue_number:
            return task, None, ("task_not_linked", "The Task is no longer Linked to the Issue.")
        if labels.set_by_you_at(db, firing.task_id, firing.label) is None:
            return task, None, ("label_gone", "The Label was taken off again.")
        if task.column == "done" or task.issue_state == "closed":
            return task, None, ("task_done", "The Task is in Done.")
        if task.id in occupancy.unfinished_task_ids(db):
            return task, None, ("already_has_a_run", "The Task has an unfinished Run.")
        try:
            workflow = self._read_workflow(db, task, firing.workflow_id)
        except DomainError as error:
            return task, None, (error.reason, error.message)
        if workflow.trigger_label is None or not workflow.trigger_enabled:
            return task, None, ("trigger_off", "The Workflow no longer has a live Trigger.")
        return task, workflow, None

    def _drop_gain(self, db: Session, firing: TriggerFiring, task: Task | None, problem) -> None:
        """Forget a gain that can't begin a Run, leaving a note on the Task's Card if it has one."""
        code, message = problem
        if task is not None:
            workflow = files.read(firing.workflow_id, self._validation_context(db))
            db.add(
                TriggerNote(
                    task_id=task.id,
                    workflow_name=workflow.name if workflow else firing.workflow_id,
                    label=firing.label,
                    reason=code,
                    message=f"Label {firing.label!r} was added, but no Run began: {message}",
                )
            )
        db.delete(firing)
        db.commit()
        self._changed()

    def _begin_one_triggered(self, firing_id: int) -> None:
        with Session(self._engine) as db:
            firing = db.get(TriggerFiring, firing_id)
            if firing is None:
                return
            if label_triggers.is_superseded(db, firing):
                db.delete(firing)  # you took the Label off and added it again: that one counts
                db.commit()
                return
            task, _, problem = self._triggered_problem(db, firing)
            if problem is not None:
                lock_out_other_changes(db)
                self._drop_gain(db, firing, task, problem)
                return
            assert task is not None
            task_id = task.id  # read now: the Task may be deleted while GitHub and git are asked
            issue = None
            if task.issue_number is not None:  # the Issue is read as the Run begins
                if self._github is None:
                    return
                repo, number = require_repo(get_project(db, task.project_id)), task.issue_number
                db.commit()  # no transaction stays open while GitHub is read
                try:
                    issue = triggered_text.read_issue(self._github, repo, number)
                except UpstreamFailure:
                    return  # tried again at the next Sync or start
                except RuleViolation as error:
                    lock_out_other_changes(db)
                    firing = db.get(TriggerFiring, firing_id)
                    if firing is not None:
                        task = db.get(Task, firing.task_id)
                        self._drop_gain(db, firing, task, (error.reason, error.message))
                    return
            self._check_merges(db, task_id)  # git is asked before the write lock, not under it
            lock_out_other_changes(db)
            firing = db.get(TriggerFiring, firing_id)
            if firing is None:
                return
            task, workflow, problem = self._triggered_problem(db, firing)
            if problem is None:
                try:
                    held = triggered_text.held_fields(db, firing, issue)
                except RuleViolation as error:
                    problem = (error.reason, error.message)
            if problem is not None or task is None or workflow is None:
                self._drop_gain(db, firing, task, problem or ("task_gone", "The Task is gone."))
                return
            assert workflow.document is not None
            run = Run(
                task_id=task.id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                workflow=workflow.document,
                **held,
                trigger_label=firing.label,
                trigger_detected_at=firing.detected_at,
                **track_workflow.run_fields(task),
            )
            db.add(run)
            if task.track_awaits_dispatch:  # a Trigger you began is your Approval
                task.track_awaits_dispatch = False
                db.add(task)
            db.delete(firing)
            try:
                db.flush()
            except IntegrityError:  # an unfinished Run begun meanwhile
                db.rollback()
                firing = db.get(TriggerFiring, firing_id)
                if firing is not None:
                    self._drop_gain(
                        db, firing, task, ("already_has_a_run", "The Task has an unfinished Run.")
                    )
                return
            assert run.id is not None
            self._forget_what_is_due()
            self._begin_next(db, run, task)
            run_id = run.id
            db.commit()
            self._do_what_is_due()
            if run.state == "queued":
                self._try_to_start(db, run_id)
        self._changed()

    def begin_all_triggered(self) -> None:
        """Begin the Runs of every firing still waiting, as after a restart between a Label being
        added and its Run beginning.
        """
        with Session(self._engine) as db:
            projects = list(db.exec(select(TriggerFiring.project_id).distinct()))
        for project_id in projects:
            self.begin_triggered(project_id)

    def _validation_context(self, db: Session) -> ValidationContext:
        """What a Workflow file is checked against, read now: built where it is used, never kept
        across a commit, a GitHub read or the taking of the write lock.
        """
        return validation_context(db, self._read_paths)

    def _read_workflow(self, db: Session, task: Task, workflow_id: str) -> files.WorkflowFile:
        project = get_project(db, task.project_id)
        workflow = files.read(workflow_id, self._validation_context(db))
        if workflow is None or not workflow.names_project(project.name):
            raise NotFound("workflow_not_found", f"There is no Workflow {workflow_id!r} here.")
        reason = unusable_reason(workflow, task, project)
        if reason is not None:
            raise RuleViolation("workflow_unusable", reason)
        return workflow

    def _check_task(self, db: Session, task: Task, *, may_be_done: bool = False) -> None:
        if task.column == "done" and not may_be_done:
            raise RuleViolation("task_done", "No Run begins on a Task in Done.")
        if task.id in occupancy.unfinished_task_ids(db):
            raise _already_has_a_run()

    # --- Cancel --------------------------------------------------------------------------

    def cancel(self, db: Session, run_id: int) -> None:
        """Cancel the Run, at the user's bidding: refused once it has ended. A Run At a Gate or
        Asking is cancelled too, its waiting Step with it.
        """
        lock_out_other_changes(db)
        run = db.get(Run, run_id)
        if run is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        if run.state not in UNFINISHED_RUN_STATES:
            raise RuleViolation("run_finished", "The Run has ended, so it can't be cancelled.")
        cancelling.cancel_run(db, run, cancelling.USER)
        db.commit()
        self._changed()

    # --- Steer ---------------------------------------------------------------------------

    def steer(self, db: Session, run_id: int, attempt_id: int, text: str) -> None:
        """Hand the Run's running Agent step a Steering message, as a file in the Attempt's
        directory for its supervisor (ADR-0027). `attempt_id` is the Attempt the sender saw
        running. It changes nothing in the database.
        """
        run = db.get(Run, run_id)
        if run is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        text = text.strip()
        # Held from the check that none is Pending to the file that makes one so.
        with self._steer_lock:
            attempt = self._running_attempt(db, run_id)
            step = db.get(Step, attempt.step_id) if attempt else None
            if refusal := steering_refusal(run, step, attempt, attempt_id):
                raise RuleViolation(*refusal)
            assert attempt is not None
            if not text:
                raise InvalidInput("steering_empty", "A Steering message can't be empty.")
            if len(text) > records.STEERING_LIMIT:
                raise InvalidInput(
                    "steering_too_long",
                    f"A Steering message can have at most {records.STEERING_LIMIT} characters.",
                )
            records.write_steering(Path(attempt.directory), str(uuid4()), text)
        self._changed()

    # --- Extend --------------------------------------------------------------------------

    def extend(self, db: Session, run_id: int, attempt_id: int, minutes: int) -> None:
        """Give the Run's running Agent step `minutes` more before its time limit (ADR-0044).
        `attempt_id` is the Attempt the sender saw running. Under the write lock, so that the step
        can't be ended as it is extended.
        """
        lock_out_other_changes(db)
        run = db.get(Run, run_id)
        if run is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        attempt = self._running_attempt(db, run_id)
        step = db.get(Step, attempt.step_id) if attempt else None
        if refusal := extending.refusal(run, step, attempt, attempt_id):
            raise RuleViolation(*refusal)
        assert attempt is not None
        extending.extended(attempt, minutes)
        db.add(attempt)
        db.commit()
        self._changed()

    # --- Retry ---------------------------------------------------------------------------

    def retry(
        self,
        db: Session,
        github: GitHub,
        run_id: int,
        limits: dict[str, Any],
        approved: approval.Approved | None,
    ) -> None:
        """Begin a new Attempt of the Step that failed the Run, which the user approved by
        Retrying: a Linked Task's Issue is read again and must be as approved, and that text is
        what the Run then holds. `limits` raise (or set) what the Attempt may spend.

        Raises NotFound, RuleViolation, InvalidInput or UpstreamFailure for what stops it.
        """
        run = db.get(Run, run_id)
        if run is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        task = get_task(db, run.task_id)
        text = None
        if task.issue_number is not None or run.issue_number is not None:
            if task_text.issue_moved(run, task):
                raise RuleViolation("task_changed", "The Task is no longer linked to the Issue.")
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)

        lock_out_other_changes(db)
        db.refresh(run)
        task = get_task(db, run.task_id)
        if text is None:  # a Local Task's, read with changes locked out
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)
        if run.state != "failed":
            raise RuleViolation("run_not_failed", "Only a Run that failed can be retried.")
        if task_text.issue_moved(run, task):
            raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
        steps = list(
            db.exec(select(Step).where(Step.run_id == run_id).order_by(col(Step.position)))
        )
        step = next(s for s in steps if s.state == "failed")
        # A Merge step that Failed, its Task since merged from cdeck or finished by a Sync: the
        # Retry is the user's word that it is dealt with, and it succeeds from that record.
        recorded = step.type == "merge" and merged_record(task) is not None
        self._check_task(db, task, may_be_done=recorded)
        last = last_attempt(db, step.id)
        if step.type in ATTEMPT_STEP_TYPES:
            agent = _agent_of_step(run, _definition(run, step.key))
            if (refused := files.refused_limit(agent, limits)) is not None:
                raise InvalidInput("limit_not_taken", refused)
        # The file's apply where there is no Attempt yet, or none since the last one was answered:
        # the Attempt after an Answer has the Step's limits from the file (ADR-0021).
        base = last.limits if last is not None and last.answer is None else {}
        task_text.hold_text(run, text)
        step.state, step.finished_at = "running", None
        step.failure_reason = step.failure_message = step.output = step.ref_changes = None
        step.fallback_note = None  # a Retry starts on the Step's own Backend
        step.checks_wait_started_at = step.checks_looked_at = None  # a fresh look at the checks
        step.checks_seen = False
        if recorded:
            step.state, step.finished_at = "succeeded", utcnow()
            step.output = merged_record(task)
            run.state, run.finished_at = "running", None
            self._forget_what_is_due()
            self._begin_next(db, run, task)
            db.commit()
            self._do_what_is_due()
            self._changed()
            return
        # A Merge step takes the branch as it stands at the Retry as the one accepted: the Retry
        # is your word, after you dealt with what stopped it. Another Step is not yet at an end.
        step.end_commit = self._branch_head(db, run) if step.type == "merge" else None
        run.state, run.finished_at = "running", None
        try:
            db.flush()
        except IntegrityError as error:  # an unfinished Run another request began meanwhile
            db.rollback()
            raise _already_has_a_run() from error
        definition = _definition(run, step.key)
        self._forget_what_is_due()
        if step.type in ATTEMPT_STEP_TYPES:
            self._launch(
                db,
                run,
                task,
                step,
                definition,
                steps,
                (last.number if last else 0) + 1,
                {**base, **limits},
            )
        elif step.type == "notify":
            if self._send_message(run, step, definition, self._values(db, run, steps)):
                self._begin_next(db, run, task)
        elif step.type == "condition" and self._take_branch(db, run, step, definition, steps):
            self._begin_next(db, run, task)
        # An Issue step stays Running: it is written to GitHub when the Run is next looked at.
        db.commit()
        self._do_what_is_due()
        self._changed()

    # --- Answer --------------------------------------------------------------------------

    def _locked_run(self, db: Session, run_id: int) -> Run:
        """The Run as it is once other changes are locked out. Raises NotFound."""
        if db.get(Run, run_id) is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        lock_out_other_changes(db)
        run = db.get(Run, run_id)
        assert run is not None
        db.refresh(run)
        return run

    def answer(self, db: Session, run_id: int, answer: str, note: str | None) -> None:
        """Answer the Gate the Run waits at, which is final, and carry the Run on. Only the user
        does this, in cdeck (ADR-0016): there is no other way for a Gate to be passed.

        Raises NotFound, RuleViolation or InvalidInput for what stops it.
        """
        run = self._locked_run(db, run_id)
        found = waiting_gate(db, run)
        if found is None:
            raise RuleViolation("run_not_at_gate", "This Run is not waiting for an Answer.")
        step, definition, _ = found
        offered = files.answer_names(definition)
        if answer not in offered:
            raise InvalidInput(
                "answer_not_offered",
                f"{answer!r} is not one of the answers: {', '.join(offered)}.",
            )
        step.output = {"answer": answer, "note": (note or "").strip()}
        step.state, step.finished_at = "succeeded", utcnow()
        self._forget_what_is_due()
        if step.key == TRACK_GATE_KEY:
            self._settle_track_gate(db, run, step)
        else:
            self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        self._changed()

    # --- Asking (ADR-0021) -----------------------------------------------------------------

    def answer_questions(self, db: Session, run_id: int, attempt_id: int, text: str) -> None:
        """Answer the questions the Attempt asked, which is final, and run its Step again as a
        new Attempt under the file's limits, which waits its turn like any other. The Run keeps
        the Issue as it was approved: GitHub is not read. Only the user does this, in cdeck.

        Raises NotFound or RuleViolation for what stops it.
        """
        run, step, attempt = self._lock_asking_round(db, run_id, attempt_id)
        attempt.answer = text
        # As at a Retry: what the Step last gave is not its result while it runs again.
        step.state, step.finished_at = "running", None
        step.output = step.ref_changes = None
        step.accepted = False
        run.state = "running"
        steps = list(
            db.exec(select(Step).where(Step.run_id == run_id).order_by(col(Step.position)))
        )
        self._forget_what_is_due()
        self._launch(
            db,
            run,
            get_task(db, run.task_id),
            step,
            _definition(run, step.key),
            steps,
            attempt.number + 1,
            {},
        )
        db.commit()
        self._do_what_is_due()
        if run.state == "queued":  # may only be waiting for its Worktree to be made
            self._try_to_start(db, run_id)
        self._changed()

    def carry_on(self, db: Session, run_id: int, attempt_id: int) -> None:
        """Carry on without answering the questions the Attempt asked, which is final: its Step
        succeeds with its output as it stands, and the Workflow decides what becomes of them.
        The round is left without an Answer. Only the user does this, in cdeck.

        Raises NotFound or RuleViolation for what stops it.
        """
        run, step, _ = self._lock_asking_round(db, run_id, attempt_id)
        step.state, step.finished_at = "succeeded", utcnow()
        run.state = "running"
        self._forget_what_is_due()
        self._after_output(db, run, step)
        db.commit()
        self._do_what_is_due()
        self._changed()

    def _lock_asking_round(
        self, db: Session, run_id: int, attempt_id: int
    ) -> tuple[Run, Step, Attempt]:
        """The Run, locked against other changes, with the Step and the Attempt whose questions
        await the user. Refused unless the Run is Asking those very questions, so that the first
        choice about a round is final and a stale press can't reach a later one.
        """
        run = self._locked_run(db, run_id)
        found = asking_attempt(db, run)
        if found is None:
            raise RuleViolation("run_not_asking", "This Run is not Asking.")
        step, attempt = found
        if attempt.id != attempt_id:
            raise RuleViolation(
                "questions_superseded",
                "These questions have been dealt with. The Run is Asking new ones.",
            )
        return run, step, attempt

    # --- carrying a Run on ---------------------------------------------------------------

    def look(self) -> None:
        """Look at every unfinished Run and carry on those whose Step has ended. A Run is carried
        on however long cdeck was down. So is what a cancelled step held, once it has stopped.
        """
        records.reap_children()
        records.retry_removals()
        changed = False
        try:
            changed = self._release_stopped()
        except Exception:
            logger.exception("Looking at the cancelled steps")
        with Session(self._engine) as db:
            run_ids = list(
                db.exec(
                    in_start_order(
                        select(Run.id).where(col(Run.state).in_(("queued", "running", "at_join")))
                    )
                )
            )
        for run_id in run_ids:
            try:
                changed |= self._look_at(run_id)
            except Exception:
                logger.exception("Looking at Run %s", run_id)
        try:
            # After the Runs: one that ended in this round, or before cdeck went down, is owed it.
            changed |= self._finish_merged_tasks()
        except Exception:
            logger.exception("Finishing the Tasks of merged Runs")
        try:
            self.activity.look()
        except Exception:
            logger.exception("Looking for Activity lines to make")
        if changed:
            self._changed()

    def _notify_near_limit(self, db: Session, run: Run, attempt: Attempt) -> None:
        """Notify once that the running Agent step has come near its time limit (ADR-0044)."""
        if self._notifier is None or run.state != "running":
            return
        step = db.get(Step, attempt.step_id)
        if step is None or step.type != "agent":
            return
        text = extending.near_limit_text(attempt, step.key)
        if text is None:
            return
        assert run.id is not None
        notification = RunNotification("time_limit", run.id, run.task_id, text)
        db.rollback()  # no transaction is to be open while it is sent
        self._notifier.send(notification)

    def _activity_has_room(self, db: Session) -> bool:
        """Whether an Activity line may be started now (ADR-0034): a slot of the local cap is
        free and no Model step on a local Backend waits for one, which it yields to. A Queued
        local Model step held up by something else (its blocker, a stopping step, a Session) does
        not stop it. Called with the write lock taken, as admission counts the same slots.
        """
        taken = occupancy.running_step_count(db, local=True) + self.activity.in_flight()
        if taken >= backends.get_local_cap(db):
            return False
        for run in db.exec(select(Run).where(Run.state == "queued")):
            step = self._waiting_step(db, run)
            if step is None:
                continue
            definition = local_steps.carried_out_by(_definition(run, step.key), step)
            if not local_steps.names_backend(definition):
                continue
            held = self._held_up_by(db, run, get_task(db, run.task_id), definition)
            if held is None or held[0] == "cap":  # local steps never wait for read_only_cap
                return False  # it would take the slot now, or waits for it
        return True

    def _release_stopped(self) -> bool:
        """Forget the cancelled steps that have stopped, and try to remove the Worktree of each of
        their Tasks that is Done, which a step still stopping kept. Whether any had stopped.
        """
        with Session(self._engine) as db:
            if db.exec(select(StoppingAgent.id)).first() is None:
                return False  # without taking the write lock
            directories = list(db.exec(select(StoppingAgent.directory)))
            db.rollback()
            lock_out_other_changes(db)
            task_ids = cancelling.forget_stopped(db)
            db.commit()
            # Once the lock is released, so that a large removal does not hold the database.
            for directory in directories:
                records.remove_left_temporary_directory(Path(directory))
            if self._session_host is not None:
                for task_id in {t for t in task_ids if t is not None}:
                    remove_done_worktree(db, self._session_host, self._git, self._changed, task_id)
        return bool(task_ids)

    def _look_at(self, run_id: int) -> bool:
        """Carry the Run on if it can be. Whether anything changed. A Run that another look is
        at (the observer's and a request's may overlap) is left to that one, not waited for: a
        step that GitHub or git is asked about must not be carried out twice.
        """
        with self._looking_lock:
            if run_id in self._being_looked_at:
                return False
            self._being_looked_at.add(run_id)
        try:
            return self._look_at_once(run_id)
        finally:
            with self._looking_lock:
                self._being_looked_at.discard(run_id)

    def _look_at_once(self, run_id: int) -> bool:
        with Session(self._engine) as db:
            run = db.get(Run, run_id)
            attempt = self._running_attempt(db, run_id)
            if run is None:
                return False
            if run.state == "at_join":
                return self._carry_out_join_step(db, run)
            if (pending := self._running_issue_step(db, run_id)) is not None:
                if pending.type == "delegate":
                    return self._carry_out_delegate_step(db, run, pending)
                if pending.type == "combine":
                    return self._carry_out_combine_step(db, run, pending)
                if pending.type == "merge":
                    return self._carry_out_merge_step(db, run, pending)
                if pending.type == "task":
                    return self._carry_out_task_step(db, run, pending)
                return self._carry_out_issue_step(db, run, pending)
            if attempt is None and (waiting := self._waiting_step(db, run)) is not None:
                return self._start_waiting(db, run, waiting)
            if attempt is None and queue_wait.waits_for_task(db, run):
                return False  # still held by its Task's blockers
            outcome = None
            if attempt is not None:
                directory = Path(attempt.directory)
                outcome = records.read_json(directory, "outcome.json")
                if outcome is None and records.supervisor_alive(attempt.supervisor_pid, directory):
                    self._notify_near_limit(db, run, attempt)
                    return False
                outcome = outcome or records.read_json(directory, "outcome.json")
                if outcome is None:
                    # Interrupted: what its killed supervisor left is removed before the lock.
                    records.remove_left_temporary_directory(directory)
                    outcome = _INTERRUPTED
            lock_out_other_changes(db)
            self._forget_what_is_due()
            db.refresh(run)
            if run.state not in ("queued", "running"):
                return False
            if attempt is None:
                # That there was no Attempt was read before the lock: a request since, such as
                # an Answer, may have put a Step in hand.
                if self._has_step_in_hand(db, run_id):
                    return False
                self._begin_next(db, run, get_task(db, run.task_id))
            else:
                db.refresh(attempt)
                if attempt.state != "running":
                    return False
                self._apply(db, run, attempt, outcome or _INTERRUPTED)
            db.commit()
            self._do_what_is_due()
            return True

    def _running_attempt(self, db: Session, run_id: int) -> Attempt | None:
        query = (
            select(Attempt)
            .join(Step, col(Step.id) == col(Attempt.step_id))
            .where(Step.run_id == run_id, Attempt.state == "running")
        )
        return db.exec(query).first()

    def _has_step_in_hand(self, db: Session, run_id: int) -> bool:
        """Whether a Step of the Run is yet to end: it runs, or waits to or for the user."""
        query = select(Step.id).where(
            Step.run_id == run_id, col(Step.state).in_(("running", "waiting"))
        )
        return db.exec(query).first() is not None

    def _waiting_step(self, db: Session, run: Run) -> Step | None:
        """The Agent step or Model step a Queued Run waits to start, if there is one."""
        if run.state != "queued":
            return None
        query = select(Step).where(
            Step.run_id == run.id,
            col(Step.type).in_(ATTEMPT_STEP_TYPES),
            Step.state == "running",
        )
        return db.exec(query).first()

    def _try_to_start(self, db: Session, run_id: int) -> None:
        """Start the Run's waiting step if it can be, as when it waited only for a Worktree."""
        try:
            db.expire_all()
            run = db.get(Run, run_id)
            step = self._waiting_step(db, run) if run is not None else None
            if run is not None and step is not None:
                self._start_waiting(db, run, step)
        except Exception:
            logger.exception("Starting the step of Run %s", run_id)
            db.rollback()

    def _start_waiting(self, db: Session, run: Run, step: Step) -> bool:
        """Start the Attempt that the Agent step or Model step waits to start, as soon as nothing
        holds it up: its Task has no Session, there is room under the cap that no older Queued
        Run could use and a step that changes files has its Task's Worktree, which is made now if
        it has none.
        Whether anything changed.
        """
        assert run.id is not None and step.id is not None
        run_id, step_id, task_id = run.id, step.id, run.task_id
        definition = local_steps.carried_out_by(_definition(run, step.key), step)
        failure: tuple[str, str] | None = None
        task = get_task(db, task_id)
        project = get_project(db, task.project_id)
        if (
            _changes_files(definition)
            and project.parallel_sessions
            and needs_new_worktree(project, task)
            and self._waits_for(db, run, task, definition) is None
        ):
            try:
                self._make_worktree(db, task, run)
            except TurnTaken:
                db.rollback()
                return False  # whatever holds the Project's turn is through by the next look
            except RuleViolation as error:
                failure = (
                    "base_unavailable" if error.reason == "base_unavailable" else "worktree_failed",
                    error.message,
                )
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        attempts = self._attempts_of(db, step_id)
        if (
            run.state != "queued"
            or step.state != "running"
            or any(a.state == "running" for a in attempts)
        ):
            db.rollback()
            return False
        if failure is not None:
            self._fail_step(run, step, *failure)
        else:
            steps = list(
                db.exec(select(Step).where(Step.run_id == run_id).order_by(col(Step.position)))
            )
            self._launch(
                db,
                run,
                get_task(db, task_id),
                step,
                definition,
                steps,
                len(attempts) + 1,
                step.waiting_limits or {},
            )
        if run.state == "queued":  # still held up
            if db.is_modified(step) or db.is_modified(run):  # for something else now
                db.commit()
                return True
            db.rollback()
            return False
        db.commit()
        self._do_what_is_due()
        return True

    def _attempts_of(self, db: Session, step_id: int) -> list[Attempt]:
        return list(db.exec(select(Attempt).where(Attempt.step_id == step_id)))

    def _make_worktree(self, db: Session, task: Task, run: Run) -> None:
        """Make the Task a Worktree, as a Session would be given, and store it on the Task. One
        for a Child Run that builds on another starts at the tip of the branch of that one, as it
        is now, which is recorded on the Run. It takes the Project's turn without waiting, raising
        `TurnTaken` if that is taken, and holds no write lock while git works. Raises
        RuleViolation if one can't be made, as `base_unavailable` if that branch can't be built
        on: there is no falling back to the default branch.
        """
        task_id, project_id, run_id = task.id, task.project_id, run.id
        assert task_id is not None and run_id is not None
        db.rollback()
        with project_turn(project_id, wait=False), self._making_worktree(project_id):
            lock_out_other_changes(db)
            task = get_task(db, task_id)
            project = get_project(db, project_id)
            if not needs_new_worktree(project, task):
                db.rollback()
                return
            identity = identity_of(task)
            wanted = (
                project.working_dir,
                branch_name(task),
                task.worktree_branch,
                task.worktree_path,
            )
            first = self._first_blocker(db, run_id)
            db.rollback()  # git is slow, so no write lock is held for it
            base = stacking.start_commit(self._git, project.working_dir, first) if first else None
            made = add_worktree(self._git, task_id, *wanted, base)
            try:
                lock_out_other_changes(db)
                task = get_same_task(db, task_id, identity)
                if (task.worktree_branch, task.worktree_path) != wanted[2:]:
                    raise RuleViolation("task_changed", "The Task's Worktree changed meanwhile.")
                task.worktree_path, task.worktree_branch = made.path, made.branch
                db.add(task)
                if first and (stacked := db.get(Run, run_id)) is not None:
                    stacked.base = made.base  # None where the Task's own branch was restored
                    db.add(stacked)
                db.commit()
            except BaseException:
                db.rollback()
                self._git.discard_worktree(made)
                raise

    def _first_blocker(self, db: Session, run_id: int) -> stacking.BlockerTip | None:
        """For a Run that builds on other Child Runs, the first of them, whose branch's tip the
        Worktree starts at; None for any other Run.
        """
        run = db.get(Run, run_id)
        tips = self._blocker_tips(db, run) if run is not None else []
        return tips[0] if tips else None

    def _blocker_tips(self, db: Session, run: Run) -> list[stacking.BlockerTip]:
        """The Child Runs the Run builds on, in order, each with the branch of its Task and the
        commit it Completed with.
        """
        tips = []
        for blocker_id in run_blockers.blockers_of(db, run):
            blocker = db.get(Run, blocker_id)
            task = db.get(Task, blocker.task_id) if blocker is not None else None
            tips.append(
                stacking.BlockerTip(
                    task.worktree_branch if task else None,
                    blocker.end_commit if blocker else None,
                    _named(blocker) if blocker else f"Run {blocker_id}",
                )
            )
        return tips

    def _stack_blockers(self, db: Session, run: Run, task: Task, step: Step) -> bool:
        """Before a step that changes files, make the Worktree of a Child Run that builds on
        Child Runs hold all of them, the first included, whether cdeck made it for this Run or it
        was there before, and set its `base` after them. False, the step failed,
        if they do not merge. Merges while the caller holds the write lock, as a Combine step
        does, so a Cancel never meets half a merge.
        """
        if not run_blockers.blockers_of(db, run):
            return True
        if task.worktree_path is None or task.worktree_branch is None:
            return True
        directory = get_project(db, task.project_id).working_dir
        try:
            base = stacking.settle(
                self._git,
                directory,
                task.worktree_path,
                task.worktree_branch,
                run.base,
                self._blocker_tips(db, run),
            )
        except stacking.StackingFailed as error:
            self._fail_step(run, step, error.reason, error.message)
            return False
        if base is not None:
            run.base = base
        return True

    @contextmanager
    def _making_worktree(self, project_id: int) -> Iterator[None]:
        self._making_worktrees.add(project_id)
        try:
            yield
        finally:
            self._making_worktrees.discard(project_id)

    def _waits_for(
        self, db: Session, run: Run, task: Task, definition: dict[str, Any], *, continuing=False
    ) -> tuple[WaitingFor, str | None] | None:
        """What the Run's step (an Agent step or a Model step) waits for before it takes a place, as
        `_held_up_by` gives it; None if it may take one now. A free place that an older Queued Run
        could use is that Run's, so this one waits for the limit of its own kind too, unless it is
        `continuing` straight on from its last step.
        """
        waiting = self._held_up_by(db, run, task, definition)
        if (
            waiting is None
            and not continuing
            and self._older_run_could_start(db, run, task, definition)
        ):
            return ("read_only_cap" if _limit_of(definition) == "read_only" else "cap"), None
        return waiting

    def _older_run_could_start(
        self, db: Session, run: Run, task: Task, definition: dict[str, Any]
    ) -> bool:
        """Whether a Queued Run ahead of this one could use a free place that this one would
        otherwise take: it competes for it, under the same limit in their shared Project, under
        the ceiling, or on local Backends.
        """
        query = select(Run).where(Run.state == "queued", col(Run.id) < run.id)
        for older in db.exec(in_start_order(query)):
            if self._could_start(db, older) and self._compete(db, older, task, definition):
                return True
        return False

    def _compete(self, db: Session, older: Run, task: Task, definition: dict[str, Any]) -> bool:
        """Whether the older Queued Run, were it to start, would leave a step of `task` with
        `definition` no place.
        """
        older_task = get_task(db, older.task_id)
        older_definition = self._coming_definition(db, older)
        limit = _limit_of(definition)
        older_limit = _limit_of(older_definition) if older_definition else None
        if limit == "local" or older_limit == "local":
            return limit == older_limit  # the local cap is one for all Projects, and its own
        if older_limit is None:
            return False
        if (
            older_limit == limit
            and older_task.project_id == task.project_id
            and (
                occupancy.running_step_count(
                    db, changing=limit == "changing", project_id=task.project_id
                )
                + 1
                >= self._limit_of_kind(limit)
            )
        ):
            return True
        return (
            self._agent_step_ceiling is not None
            and occupancy.running_step_count(db) + 1 >= self._agent_step_ceiling
        )

    def at_a_time(self) -> int:
        """How many steps that change files may run at once in a Project, so how many Child Runs
        go side by side: the Agent step limit, or the ceiling if that is lower.
        """
        if self._agent_step_ceiling is None:
            return self._agent_step_limit
        return min(self._agent_step_limit, self._agent_step_ceiling)

    def _limit_of_kind(self, limit: str) -> int:
        return self._read_only_step_limit if limit == "read_only" else self._agent_step_limit

    def _coming_definition(self, db: Session, run: Run) -> dict[str, Any] | None:
        """The definition of the Agent step or Model step a Queued Run waits to start. For a Run
        freed from its Task's blockers that has not reached a Step yet, that is its first Step if
        it is one, so that a younger Run begun before the observer's next look does not take the
        place it could use.
        """
        step = self._waiting_step(db, run)
        if step is not None:
            return local_steps.carried_out_by(_definition(run, step.key), step)
        if run.state != "queued" or run.parent_run_id is not None:
            return None
        if not queue_wait.reached_no_step(db, run) or queue_wait.waits_for_task(db, run):
            return None
        first = _next_definition(run.workflow["steps"], [])
        return first if first is not None and first["type"] in ATTEMPT_STEP_TYPES else None

    def _could_start(self, db: Session, run: Run) -> bool:
        """Whether nothing of its own keeps the Queued Run's step from starting."""
        definition = self._coming_definition(db, run)
        if definition is None:
            return False
        task = get_task(db, run.task_id)
        if self._held_up_by(db, run, task, definition) is not None:
            return False
        if not _changes_files(definition):
            return True
        project = get_project(db, task.project_id)
        if not project.parallel_sessions:
            return False  # it is going to fail, without taking a place
        # Its Worktree can't be made while something else holds the Project's turn. Where that is
        # cdeck making a Worktree for a Queued step, the Run is not passed meanwhile.
        return not (
            needs_new_worktree(project, task)
            and turn_to_open(task.project_id).locked()
            and task.project_id not in self._making_worktrees
        )

    def _held_up_by(
        self, db: Session, run: Run, task: Task, definition: dict[str, Any]
    ) -> tuple[WaitingFor, str | None] | None:
        """What an Agent step or Model step of the Run waits for, `blocker` (the Child Run it
        builds on has not Completed), `stopping`, `cap` (the Project's Agent step limit, for steps
        that change files), `read_only_cap` (the Project's Read-only step limit), `ceiling` (the
        Agent step ceiling across Projects), `session` or `plan_limit`, and for the last when the
        limit resets (UTC text); None if nothing holds it. A Run held up by its blocker takes no
        place and holds up no other. A Model step on a local Backend is held by the cap on local
        Attempts, not the Agent step limit or ceiling, and never by the Plan limits (ADR-0028).
        """
        limit = _limit_of(definition)
        local = limit == "local"
        if run_blockers.is_held_back(db, run):
            return "blocker", None
        if occupancy.has_stopping_step(db, task.id):  # first: the cap may well have room
            return "stopping", None
        if local:
            # An Activity line being made holds a slot, so a Model step waits for at most one.
            taken = occupancy.running_step_count(db, local=True) + self.activity.in_flight()
            if taken >= backends.get_local_cap(db):
                return "cap", None
        else:
            taken = occupancy.running_step_count(
                db, changing=limit == "changing", project_id=task.project_id
            )
            if taken >= self._limit_of_kind(limit):
                return ("read_only_cap" if limit == "read_only" else "cap"), None
            if (
                self._agent_step_ceiling is not None
                and occupancy.running_step_count(db) >= self._agent_step_ceiling
            ):
                return "ceiling", None
        if self._session_holds(task):
            return "session", None
        if self._plan_hold_percent is not None and not local:
            agent = _agent_of_step(run, definition)
            readings = plan_hold.current_readings(db, self._session_host, agent)
            if (reading := plan_hold.holding(readings, self._plan_hold_percent)) is not None:
                return "plan_limit", reading.resets_at.isoformat()
        return None

    def _session_holds(self, task: Task) -> bool:
        """Whether the Task has a Session, or may have: it can't be told that there is none."""
        if self._session_host is None:
            return False
        try:
            return task.id in live_task_ids(self._session_host)
        except UpstreamFailure:
            return True

    def _running_issue_step(self, db: Session, run_id: int) -> Step | None:
        query = select(Step).where(
            Step.run_id == run_id,
            col(Step.type).in_(_CARRIED_OUT_STEP_TYPES),
            Step.state == "running",
        )
        return db.exec(query).first()

    def _begin_next(self, db: Session, run: Run, task: Task, *, continuing: bool = False) -> None:
        """Reach the Run's next Step, or complete it if there is none. `continuing` says that an
        step has just succeeded and the Run goes straight on by itself, so the next one it
        reaches may take the free place ahead of older Queued Runs.
        """
        assert run.id is not None
        steps = list(
            db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position)))
        )
        if not steps and queue_wait.waits_for_task(db, run):
            # Queued with no Step, until its Task's blockers are all in Done and merged (ADR-0039)
            return
        while True:
            definition = _next_definition(run.workflow["steps"], steps)
            if definition is None:
                if run.parent_run_id is None or self._committed_something(db, run, task, steps):
                    run.state = "completed"
                    run.finished_at = utcnow()
                return
            run.state = "running"
            step = Step(
                run_id=run.id,
                key=definition["id"],
                position=len(steps),
                type=definition["type"],
                definition=definition,
            )
            db.add(step)
            steps.append(step)
            if definition["type"] == "notify":
                if not self._send_message(run, step, definition, self._values(db, run, steps)):
                    return
            elif definition["type"] == "condition":
                if not self._take_branch(db, run, step, definition, steps):
                    return
            elif definition["type"] == "gate":
                self._wait_at_gate(db, run, step)
                return
            elif definition["type"] == "join":
                run.state = "at_join"  # carried on when the Run is next looked at
                return
            else:
                break
        db.flush()
        if definition["type"] in _CARRIED_OUT_STEP_TYPES:
            return  # carried out when the Run is next looked at, with no transaction open
        self._launch(db, run, task, step, definition, steps, 1, {}, continuing=continuing)

    def _committed_something(self, db: Session, run: Run, task: Task, steps: list[Step]) -> bool:
        """Whether the Child Run that is about to Complete has a commit ahead of where its branch
        began, which is then noted as its end. If not, or if that can't be told, the last Agent
        step it carried out is failed, so that a Retry runs it again, and this is False.
        """
        tip: str | None = None
        problem: tuple[str, str | None] | None = None
        try:
            if task.worktree_path is not None and task.worktree_branch is not None:
                directory = get_project(db, task.project_id).working_dir
                tip = self._git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
                if tip is not None:
                    if run.base is not None:
                        ahead = tip != run.base
                    else:
                        ahead = (
                            self._git.commits_ahead_of_default(
                                task.worktree_path, task.worktree_branch
                            )
                            > 0
                        )
                    if not ahead:
                        tip = None
            if tip is None:
                problem = ("nothing_committed", None)
        except GitError as error:
            problem = ("checks_unavailable", str(error))
        if problem is None:
            run.end_commit = tip
            return True
        agents = [s for s in steps if s.type in ATTEMPT_STEP_TYPES and s.state == "succeeded"]
        self._fail_step(run, (agents or steps)[-1], *problem)
        return False

    def _launch(
        self,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        definition: dict[str, Any],
        steps: list[Step],
        number: int,
        limits: dict[str, Any],
        *,
        continuing: bool = False,
    ) -> None:
        """Begin Attempt `number` of an Agent step or Model step, in a conversation of its own,
        under its limits as the Workflow gives them with `limits` raised or set over them.
        """
        assert run.id is not None and step.id is not None
        definition = local_steps.carried_out_by(definition, step)
        project = get_project(db, task.project_id)
        changes_files = _changes_files(definition)
        if changes_files and not project.parallel_sessions:
            # It was refused at Dispatch where they were off; the switch went off since.
            self._fail_step(run, step, "parallel_sessions_off", None)
            return
        agent = _agent_of_step(run, definition)
        if agent not in self._adapters:
            self._fail_step(
                run, step, "agent_not_available", f"There is no step adapter for {agent}."
            )
            return
        # A Run going straight on passes older Queued Runs only to a step under the limit of the
        # one it just finished; any other step queues by age (ADR-0035).
        continuing = continuing and self._same_limit_as_before(db, run, steps, step, definition)
        waiting = self._waits_for(db, run, task, definition, continuing=continuing)
        if waiting is None and changes_files and needs_new_worktree(project, task):
            waiting = ("worktree", None)
        if waiting is None and changes_files and not self._stack_blockers(db, run, task, step):
            return
        if waiting is not None:
            # Waits for a cancelled step of the Task to stop, for a place under the cap, for the
            # Task's Session to end, for the Plan limits to fall or for its Worktree to be made,
            # which the next look at the Run finds; it then starts by itself (ADR-0012, ADR-0017).
            run.state, step.waiting_limits = "queued", limits
            step.waiting_for, step.waiting_reset = waiting
            return
        run.state, step.waiting_limits = "running", None
        step.clear_waiting()
        # The Run's copy of the file passed this when it was read, but links change.
        grants = run.workflow.get("grants", {})
        refused = self._read_paths.grants_problem(grants, definition.get("grants", []))
        if refused is not None:
            self._fail_step(run, step, "read_path_refused", refused)
            return
        values = self._values(db, run, [s for s in steps if s is not step])
        rounds = self._answered_rounds(db, step.id)
        steering = self._steering_messages(db, run, step.id)
        try:
            request = self._request(db, run, task, definition, values, rounds, steering)
        except rendering.RenderError as error:
            self._fail_step(run, step, "prompt_not_rendered", str(error))
            return
        except _BackendNotSet as error:
            self._fail_step(run, step, "backend_not_set", str(error))
            return
        except RuleViolation as error:  # the Task's Worktree can't be used
            self._fail_step(run, step, "worktree_failed", error.message)
            return
        problem = self._unknown_skill(db, run, step, agent, request)
        if run.state != "running" or step.state != "running":
            return  # something else ended the step while the skills were listed
        if problem is not None:
            self._fail_step(run, step, "unknown_skill", problem)
            return
        if local_steps.awaits_fallback(step):
            request["model"] = local_steps.fallback_model(run, definition)
        request["limits"] = {**request["limits"], **limits}
        if local_steps.request_is_local(request):  # which has no spend or turns to limit
            request["limits"] = {**request["limits"], "usd": None, "turns": None}
        before: tuple[dict[str, str], dict[str, str], dict[str, Any]] | None = None
        if changes_files:
            try:
                before = self._snapshot(request["directory"])
            except (GitError, OSError) as error:
                self._fail_step(run, step, "checks_unavailable", str(error))
                return
        directory = records.attempt_directory(run.id, step.id, number, request["conversation_id"])
        attempt = Attempt(
            step_id=step.id,
            number=number,
            agent=agent,
            # An Agent that makes its own id gives it later, in its output (see `_apply`).
            conversation_id=(
                request["conversation_id"] if self._adapters[agent].gives_conversation_id else None
            ),
            token_limit=request["limits"].get("tokens"),
            directory=str(directory),
            backend=(request.get("backend") or {}).get("name"),
            model=request["model"],
            note=step.fallback_note,
            limits=request["limits"],
            refs_before=before[0] if before else None,
            busy_tasks_before=self._busy_tasks(db, task) if before else None,
            configuration_before=before[1] if before else None,
            ignore_rules_before=before[2] if before else None,
        )
        db.add(attempt)
        step.fallback_note = None  # the Attempt has it now
        try:
            records.write_request(directory, request)
            adapter_path = (
                self._local_adapter.module_path
                if local_steps.ran_locally(attempt)
                else self._adapters[agent].module_path
            )
            attempt.supervisor_pid = records.start_supervisor(directory, adapter_path)
        except OSError as error:
            attempt.state, attempt.reason = "failed", "error_result"
            attempt.finished_at = utcnow()
            self._fail_step(run, step, "error_result", f"The step could not be started: {error}")

    def _same_limit_as_before(
        self, db: Session, run: Run, steps: list[Step], step: Step, definition: dict[str, Any]
    ) -> bool:
        """Whether the Attempt step before `step` (Condition, Notify and the like don't count)
        counted under the limit that `definition` does.
        """
        for before in reversed(steps[: steps.index(step)]):
            if before.type in ATTEMPT_STEP_TYPES:
                done = step_definition(run, before)
                if local_steps.any_ran_locally(
                    sorted(self._attempts_of(db, before.id), key=lambda a: a.number)[-1:]
                ):
                    done = {**done, "backend": True}  # it ran on a local Backend
                else:
                    done = {k: v for k, v in done.items() if k != "backend"}  # or fell back
                return _limit_of(done) == _limit_of(definition)
        return False

    def _after_output(self, db: Session, run: Run, step: Step, *, continuing: bool = False) -> None:
        """Carry the Run on once the output of its Step is final, however it came to be (it
        passed, or the user carried on or accepted it): where the output matches the Step's
        `track` the Track changes (ADR-0026), otherwise the next Step begins.
        """
        change = track_change(_definition(run, step.key).get("track"), step.output)
        if change is not None:
            # A Step that had an Attempt on a local Backend only proposes: a Claude Attempt that
            # fell back after it does not pass Approval on either.
            assert step.id is not None
            local = local_steps.any_ran_locally(self._attempts_of(db, step.id))
            self._change_track(db, run, step, change, local=local)
        else:
            self._begin_next(db, run, get_task(db, run.task_id), continuing=continuing)

    def _note_head(self, db: Session, run: Run, step: Step) -> None:
        """A Step that changes files notes where the Task's branch stands as its work is applied
        (and, if it asks, before the user answers), which a later Merge step compares the branch
        with: commits made since, in a Session, count as the branch having moved.
        """
        if _changes_files(_definition(run, step.key)):
            step.end_commit = self._branch_head(db, run)

    def _branch_head(self, db: Session, run: Run) -> str | None:
        """Where the Run's Task's branch is now, or None if it has none or git can't say."""
        task = get_task(db, run.task_id)
        if task.worktree_branch is None:
            return None
        try:
            directory = get_project(db, task.project_id).working_dir
            return self._git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
        except GitError:
            return None

    def _change_track(
        self, db: Session, run: Run, step: Step, change: tuple[Track, str], *, local: bool = False
    ) -> None:
        """Apply the Track change that the output of the Step the Run is at named (ADR-0026). A
        move up, and any change that would begin a Run from a Run whose Approval was carried over,
        holds the Run At a Gate that cdeck adds; any other change ends the Run Completed at once,
        with every later Step Skipped, and begins the Project's pick for the new Track as a new Run
        on the ending Run's Approval. Where a Step had an Attempt on a local Backend (`local`), the
        Track is set but the Approval does not pass on and no Run begins (ADR-0028); a move up
        still waits At the Gate, whose `go` is your own Approval.
        """
        track, reason = change
        task = get_task(db, run.task_id)
        before = task.track
        known = tracks.list_tracks(db)
        if track not in {t.name for t in known}:
            # Removed from Settings while the step worked: the step can be retried.
            assert step.id is not None
            if (last := last_attempt(db, step.id)) is not None:
                last.state, last.reason = "failed", "track_removed"
            message = f"The Track {track} was removed while this Run worked. Retry the step."
            self._fail_step(run, step, "track_removed", message)
            return
        if (
            track != before
            and track != "human"
            and self._needs_go(run, known, before, track, local)
        ):
            self._wait_for_go(db, run, task, track, reason)
            return
        run.track_to, run.track_to_reason = track, reason
        self._end_run_at_step(db, run)
        if track != before:
            self._set_track(db, run, task, track, reason, local=local)

    @staticmethod
    def _needs_go(
        run: Run,
        known: list[tracks.TrackEntry],
        before: Track | None,
        track: Track,
        local: bool = False,
    ) -> bool:
        """Whether the change needs the user's go: a move up, to or from an added Track apart from
        the size order (ADR-0043), or one by a Run begun by an Approval that was carried over (it
        has none of its own) that would begin another Run.
        """
        carried = run.carried_from_run_id is not None and run.approved_by_gate is None
        if local:
            carried = False  # nothing begins from a local Track, so there is no Approval to guard
        return tracks.move_needs_go(known, before, track) or carried

    def _end_run_at_step(self, db: Session, run: Run) -> None:
        """Complete the Run where it is, with every Step it has not reached Skipped."""
        assert run.id is not None
        rows = list(db.exec(select(Step).where(Step.run_id == run.id)))
        recorded = {step.key for step in rows}
        position = max((step.position for step in rows), default=-1) + 1
        for skipped in files.walk(run.workflow["steps"]):
            if skipped["id"] not in recorded:
                db.add(
                    Step(
                        run_id=run.id,
                        key=skipped["id"],
                        position=position,
                        type=skipped["type"],
                        definition=skipped,
                        state="skipped",
                        finished_at=utcnow(),
                    )
                )
                position += 1
        run.state, run.finished_at = "completed", utcnow()

    def _wait_for_go(self, db: Session, run: Run, task: Task, track: Track, reason: str) -> None:
        """Hold the Run At the Gate cdeck records itself, which is in no file: it shows the old
        Track, the new one, the reason and the Workflow that would run, and answers `go` or `no`.
        The Run's copy of the file is not edited.
        """
        assert run.id is not None
        project = get_project(db, task.project_id)
        found = track_workflow.resolve(task, project, self._validation_context(db), track=track)
        workflow = found.workflow_name or f"none ({found.refusal_reason})"
        message = (
            f"Move the Task from {task.track or 'untriaged'} to {track}? "
            f"Reason given: {reason}\n"
            f"The Workflow that would run: {workflow}."
        )
        step = Step(
            run_id=run.id,
            key=TRACK_GATE_KEY,
            position=len(list(db.exec(select(Step).where(Step.run_id == run.id)))),
            type="gate",
            definition={
                "id": TRACK_GATE_KEY,
                "type": "gate",
                "message": message,
                "answers": [TRACK_GO, TRACK_NO],
                "track_change": {
                    "from_track": task.track,
                    "to_track": track,
                    "reason": reason,
                    "workflow_name": found.workflow_name,
                },
            },
        )
        db.add(step)
        run.track_to, run.track_to_reason = track, reason
        self._wait_at_gate(db, run, step)

    def _settle_track_gate(self, db: Session, run: Run, step: Step) -> None:
        """Carry the Run on after the Answer to its Track Gate: `go` changes the Track and begins
        the follow-on Run approved by it, `no` leaves the Track; the Run is Completed either way.
        """
        task = get_task(db, run.task_id)
        self._end_run_at_step(db, run)
        assert run.track_to is not None and run.track_to_reason is not None
        if (step.output or {}).get("answer") == TRACK_GO:
            self._set_track(db, run, task, run.track_to, run.track_to_reason, step)
        else:
            run.track_note = f"You answered no, so the Track stays {task.track or 'untriaged'}."

    def _set_track(
        self,
        db: Session,
        run: Run,
        task: Task,
        track: Track,
        reason: str,
        gate: Step | None = None,
        local: bool = False,
    ) -> None:
        """Set the Task's Track as the ending Run's change, then begin the Project's pick for it as
        a new Run, approved by the ending Run's Approval, or by the Answer at `gate` where one was
        given. Where `local` (a local Backend had an Attempt of the Step) and no Gate was
        answered, no Run begins: the Task waits for your Dispatch (ADR-0028).
        """
        before = task.track
        source: TrackSource = "triage" if before is None else "escalation"
        task.track, task.track_source, task.track_run_id = track, source, run.id
        task.track_reason, task.updated_at = reason, utcnow()
        task.track_awaits_dispatch = False
        db.add(task)
        if track == "human":
            self._notify("notify", run, "The Task moved to the human Track.")
            return
        if local and gate is None:
            task.track_awaits_dispatch = True
            run.track_note = (
                f"The {track} Track came from a local Backend, so its Approval did not pass on. "
                "It is waiting for you to Dispatch the Track's Workflow (▷ Run)."
            )
            return
        db.flush()  # the ending Run is Completed before the next begins
        project = get_project(db, task.project_id)
        found = track_workflow.resolve(task, project, self._validation_context(db))
        if found.workflow_id is None:
            return  # the Card shows why
        workflow = self._read_workflow(db, task, found.workflow_id)
        assert workflow.document is not None
        approval: dict[str, Any] = {}
        if gate is not None:
            approval = {
                "approved_by_gate": gate.key,
                "approved_answer": (gate.output or {}).get("answer"),
                "approved_at": gate.finished_at,
            }
        follow = Run(
            task_id=task.id,
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            workflow=workflow.document,
            task_title=run.task_title,
            issue_number=run.issue_number,
            issue_url=run.issue_url,
            issue_title=run.issue_title,
            issue_body=run.issue_body,
            issue_comments=run.issue_comments,
            task_body=run.task_body,
            task_notes=run.task_notes,
            track=track,
            track_source=source,
            track_reason=reason,
            carried_from_run_id=run.id,
            # The model chosen at Dispatch carries on with its Agent, as it does to a Child Run,
            # even if the Agent no longer offers it.
            model=run.model,
            model_agent=run.model_agent,
            **approval,
        )
        db.add(follow)
        db.flush()
        run.follow_on_run_id = follow.id
        self._begin_next(db, follow, task)
        if follow.state == "queued":  # git is asked once this is committed
            self._what_is_due().git_checks.append(task.id)

    def _wait_at_gate(self, db: Session, run: Run, step: Step) -> None:
        """Put the Run At a Gate, where it waits for the user's Answer however long it takes. The
        Notification names the Task only: the Gate's message is shown in cdeck.
        """
        step.state = "waiting"
        run.state = "at_gate"
        db.flush()
        self._notify("gate", run, "A Run is waiting for your Answer.")

    def _wait_while_asking(self, run: Run, step: Step, attempt: Attempt, questions: str) -> None:
        """Leave the Run Asking, where it waits for the user's Answer however long it takes. The
        Notification names the Task only: the questions are shown in cdeck.
        """
        attempt.questions = questions
        step.state = "waiting"
        run.state = "asking"
        self._notify("asking", run, "A Run has questions for you.")

    def _values(self, db: Session, run: Run, steps: list[Step]) -> rendering.Values:
        """What the Run's Steps may name, with the local context filled in from the Project."""
        return values_of(run, steps, lambda name: self._context_value(db, run, name))

    def _context_value(self, db: Session, run: Run, name: str) -> str:
        task = db.get(Task, run.task_id)
        if task is None:
            raise rendering.RenderError(f"{{{{ {name} }}}} has no value: the Task is gone.")
        project = get_project(db, task.project_id)
        return local_context.context_value(name, db, self._git, run, project)

    def _send_message(
        self, run: Run, step: Step, definition: dict[str, Any], values: dict[str, Any]
    ) -> bool:
        """Settle a Notify step: render its message and call for the Notification. False where
        the Run failed instead.
        """
        try:
            text = rendering.render(definition["message"], values)
        except rendering.RenderError as error:
            self._fail_step(run, step, "prompt_not_rendered", str(error))
            return False
        self._notify("notify", run, text)
        step.state, step.finished_at = "succeeded", utcnow()
        return True

    def _take_branch(
        self, db: Session, run: Run, step: Step, definition: dict[str, Any], steps: list[Step]
    ) -> bool:
        """Settle a Condition step: match its value exactly against its cases, and record the
        Steps of the branches not taken as Skipped. False where the Run failed instead.
        """
        value = values_of(run, steps).get(definition["value"])
        if value is None:
            self._fail_step(
                run, step, "condition_without_value", f"{definition['value']} has no value."
            )
            return False
        text = rendering.as_text(value)
        taken: list[dict[str, Any]] | None = None
        not_taken: list[dict[str, Any]] = []
        for case, branch in definition["cases"].items():
            if taken is None and rendering.as_text(case) == text:
                step.branch, taken = rendering.as_text(case), branch
            else:
                not_taken += branch
        if taken is None:
            step.took_otherwise, taken = True, definition["otherwise"]
        else:
            not_taken += definition["otherwise"]
        step.state, step.finished_at = "succeeded", utcnow()
        for skipped in files.walk(not_taken):
            steps.append(
                Step(
                    run_id=step.run_id,
                    key=skipped["id"],
                    position=len(steps),
                    type=skipped["type"],
                    state="skipped",
                    finished_at=utcnow(),
                )
            )
            db.add(steps[-1])
        return True

    def _answered_rounds(self, db: Session, step_id: int) -> list[tuple[str, str]]:
        """The questions and Answer of each round the Step has been through, oldest first."""
        query = (
            select(Attempt)
            .where(Attempt.step_id == step_id, col(Attempt.answer).is_not(None))
            .order_by(col(Attempt.number))
        )
        return [(a.questions or "", a.answer or "") for a in db.exec(query)]

    def _steering_messages(
        self, db: Session, run: Run, step_id: int
    ) -> list[records.CarriedMessage]:
        """The Steering messages of the Step's earlier Attempts, oldest first, and whether each
        was Delivered. Those of other Steps are never carried over (ADR-0027).
        """
        query = select(Attempt).where(Attempt.step_id == step_id).order_by(col(Attempt.number))
        messages: list[records.CarriedMessage] = []
        for a in db.exec(query):
            messages += records.steering_messages(Path(a.directory))
        return messages

    def _request(
        self,
        db: Session,
        run: Run,
        task: Task,
        step: dict[str, Any],
        values: dict[str, Any],
        rounds: list[tuple[str, str]],
        steering: list[records.CarriedMessage],
    ) -> dict[str, Any]:
        project: Project = get_project(db, task.project_id)
        # The rounds are added after rendering, so that nothing in them is taken for a reference.
        prompt = (
            rendering.render(step.get("prompt", ""), values)
            + rendering.rounds_text(rounds)
            + rendering.steering_text(steering)
        )
        adapter = self._adapters[_agent_of_step(run, step)]
        skill = step.get("skill")  # a Model step has none
        if skill:
            prompt = adapter.skill_invocation(skill) + prompt
        backend = self._backend(db, step)
        return {
            "format": 1,
            "conversation_id": adapter.new_conversation_id(),
            "prompt": prompt,
            "skill": skill,
            # Where a Session of the Task would run: its Worktree, which a step that changes
            # files always has (see `_launch`).
            "directory": session_directory(self._git, project, task, None),
            "changes_files": _changes_files(step),
            "grants": merged_grants(run.workflow, step.get("grants", [])),
            "task_files": None if step["type"] == "model" else self._task_files(task),
            "output_schema": offering_tracks(
                step.get("output"),
                step.get("track"),
                [t.name for t in tracks.offered(db, project)],
            ),
            "limits": {
                **default_limits(_agent_of_step(run, step)),
                **step.get("limits", {}),
            },
            # The model chosen at Dispatch never applies to a local Attempt: the Backend's own does.
            "model": backend.model if backend else self._model(db, run, step, adapter),
            "backend": asdict(backend) if backend else None,
            "no_tools": step["type"] == "model",
        }

    def _task_files(self, task: Task) -> str | None:
        """The directory of the files uploaded for the Task, which its steps may read (ADR-0041);
        None if it has none. It comes from the Task alone, never from what its body says.
        """
        if self._session_host is None:
            return None
        return self._session_host.files_directory(owner_of(task, scope_of(self._engine)))

    def _unknown_skill(
        self, db: Session, run: Run, step: Step, agent: str, request: dict[str, Any]
    ) -> str | None:
        """Why the step's skill is not one the Agent lists in the step's directory, for an Agent
        whose adapter has it checked before launch; None if it is, or needs no check. A listing
        that can't be had checks nothing: the step is then launched, and fails by what it meets.

        The listing takes a while, so no transaction is open for it: what was done so far is
        committed, and other changes are locked out again after it, the Run and the Step read
        afresh: the caller looks whether the step is still the one to launch.
        """
        skill = request.get("skill")
        lister = self._skill_listers.get(agent)
        if not skill or lister is None or not self._adapters[agent].checks_skill_before_launch:
            return None
        db.commit()
        try:
            names = [
                found.name for found in lister.list_skills(request["directory"], self._stopping)
            ]
        except SessionHostError:
            names = None
        finally:
            lock_out_other_changes(db)
            db.refresh(run)
            db.refresh(step)
        if names is None or skill_is_known(skill, names):
            return None
        return f"There is no skill {skill!r}."

    @staticmethod
    def _backend(db: Session, step: dict[str, Any]) -> backends.Backend | None:
        """The local Backend a Model step names, as set now; None for a step on Claude. Raises
        _BackendNotSet if it has been removed since the Workflow file was checked.
        """
        name = step.get("backend")
        if name is None:
            return None
        found = next((b for b in backends.list_backends(db) if b.name == name), None)
        if found is None:
            raise _BackendNotSet(f"There is no Backend {name!r} in the settings.")
        return found

    def _model(
        self, db: Session, run: Run, step: dict[str, Any], adapter: StepAdapter
    ) -> str | None:
        """The model an Agent step runs with. For an Agent that offers models: the one chosen for
        the Run at Dispatch, if it was chosen for this Agent (a model of another Agent's is
        skipped), else the step's own `model:` as it is named, else the Agent's Default model if it
        still offers it. For another, only the step's own `model:`. Else None, which leaves it to
        the Agent.
        """
        if not adapter.offers_models:
            return step.get("model")
        agent = _agent_of_step(run, step)
        launcher = self._launchers.get(agent)
        dispatched = run.model if (run.model_agent or files.CLAUDE_CODE) == agent else None
        chosen = dispatched if dispatched is not None else step.get("model")
        return default_model.resolve(db, agent, launcher, chosen)

    def _apply(self, db: Session, run: Run, attempt: Attempt, outcome: dict[str, Any]) -> None:
        """Record how the Attempt ended, and carry the Run on or end it."""
        step = db.get(Step, attempt.step_id)
        assert step is not None
        facts = outcome.get("facts") or {}
        attempt.record_facts(facts)
        if attempt.conversation_id is None and attempt.backend is None:
            attempt.conversation_id = facts.get("conversation_id")  # which Codex gives late
        attempt.finished_at = utcnow()
        result = outcome.get("result")
        found = None if result == "cancelled" else self._findings(db, run, step, attempt)
        note = found.note() if found else ""
        if found is not None:
            step.ref_changes = list(found.refs) or None
        if result == "succeeded":
            output = facts.get("structured_output")
            definition = _definition(run, step.key)
            # The schema the Attempt was given, with the Tracks it was offered (ADR-0043).
            given = records.read_json(Path(attempt.directory), "request.json") or {}
            schema = given.get("output_schema", definition.get("output"))
            if (problem := schema_problem(schema, output)) is not None:
                attempt.state, attempt.reason = "failed", "output_not_matching_schema"
                if self._fall_back(db, run, step, attempt, problem):
                    return
                self._fail_step(run, step, "output_not_matching_schema", _joined(problem, note))
                return
            step.output = output
            if (failing := fails_on_problem(definition.get("fails_on"), output)) is not None:
                attempt.state, attempt.reason = "failed", "fails_on"
                self._fail_step(run, step, "fails_on", _joined(failing, note))
                return
            if found is not None and (code := found.reason()) is not None:
                # The output is kept, so that Accept can carry the Run on with it.
                attempt.state, attempt.reason = "failed", code
                self._fail_step(run, step, code, note)
                return
            attempt.state = "succeeded"
            self._note_head(db, run, step)
            # Only a Step that passed everything above can ask: a failure wins (ADR-0021).
            if (questions := questions_of(definition.get("ask"), output)) is not None:
                self._wait_while_asking(run, step, attempt, questions)
                return
            step.state, step.finished_at = "succeeded", utcnow()
            self._after_output(db, run, step, continuing=True)
        elif result == "cancelled":
            attempt.state = "cancelled"
            step.state, step.finished_at = "cancelled", utcnow()
            run.state, run.finished_at = "cancelled", utcnow()
            # A step ended by a file nobody here wrote about, as after a restart.
            if records.cancelled_by_user(Path(attempt.directory)):
                run.cancelled_by = cancelling.USER
            else:
                run.cancelled_by = cancelling.OTHER
                self._notify("cancelled", run, "The Run was cancelled.")
            cancelling.cancel_dependants(db, run)
        else:
            reason = (
                "stopped_by_plan_limit"
                if result == "stopped_by_plan_limit"
                else outcome.get("reason") or "error_result"
            )
            attempt.state = (
                "stopped_by_plan_limit" if result == "stopped_by_plan_limit" else "failed"
            )
            attempt.reason = None if result == "stopped_by_plan_limit" else reason
            attempt.reset = outcome.get("reset")
            message = outcome.get("message")
            if result == "stopped_by_plan_limit" and attempt.reset:
                message = f"It resets at {attempt.reset}."
            if self._fall_back(db, run, step, attempt, message):
                return
            self._fail_step(run, step, reason, _joined(message, note))

    def _fall_back(
        self, db: Session, run: Run, step: Step, attempt: Attempt, message: str | None
    ) -> bool:
        """Follow a local Attempt that failed for one of `local_steps.FALLBACK_REASONS` with one
        Attempt of the same Step on Claude, with a note on why, as the Queue and the caps allow
        (ADR-0028).
        Whether it was begun. An Attempt on Claude, and so a failed fallback, is never followed.
        """
        if not local_steps.is_followed_by_fallback(attempt):
            return False
        assert attempt.reason is not None
        why = " ".join(part for part in (FAILURE_TEXT.get(attempt.reason), message) if part)
        step.fallback_note = local_steps.fallback_note(attempt, why)
        steps = list(
            db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position)))
        )
        task = get_task(db, run.task_id)
        self._launch(db, run, task, step, _definition(run, step.key), steps, attempt.number + 1, {})
        return True

    # --- the checks after a step that changes files (ADR-0013) ---------------------------

    def _snapshot(self, directory: str) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
        """Every branch and tag as the repository of the directory has them, the nested Agent
        configuration below it (all of it, ignored or not: the checks after the step may need
        it so) and what the checks need to leave out ignored paths: the hashes of the ignore
        rules in force, and the paths of configuration that git tracks. Raises GitError or
        OSError if any can't be read.
        """
        rules = {
            "rules": self._git.ignore_rules(directory),
            "tracked": sorted(
                path for path in self._git.tracked_files(directory) if checks.is_configuration(path)
            ),
        }
        return (
            self._git.refs(directory),
            checks.nested_configuration(Path(directory)),
            rules,
        )

    def _busy_tasks(self, db: Session, task: Task) -> list[int]:
        """The ids of the other Tasks of the Task's Project with a live Session or a cancelled
        step still stopping now. A Session host that can't be read tells of none, which never
        fails a step.
        """
        live: frozenset[int] = frozenset()
        if self._session_host is not None:
            with suppress(UpstreamFailure):
                live = live_task_ids(self._session_host)
        busy = live | occupancy.stopping_task_ids(db, task.project_id)
        if not busy:
            return []
        query = select(Task.id).where(
            Task.project_id == task.project_id, Task.id != task.id, col(Task.id).in_(busy)
        )
        return sorted(id_ for id_ in db.exec(query) if id_ is not None)

    def _busy_during(self, db: Session, task: Task, attempt: Attempt) -> set[int]:
        """The ids of the other Tasks of the Project that were busy while the Attempt ran
        (ADR-0035): any with an Attempt that overlapped it, or a Combine step carried out in its
        time, or a Session or a stopping step as it began (kept on it) or as it ended.
        """
        busy = set(attempt.busy_tasks_before or []) | set(self._busy_tasks(db, task))
        start, end = attempt.started_at, attempt.finished_at or utcnow()
        others = (
            select(Run.task_id)
            .join(Step, col(Step.run_id) == Run.id)
            .join(Task, col(Task.id) == Run.task_id)
            .where(Task.project_id == task.project_id, Task.id != task.id)
        )
        overlapping = others.join(Attempt, col(Attempt.step_id) == Step.id).where(
            Attempt.id != attempt.id,
            Attempt.started_at <= end,
            or_(col(Attempt.finished_at).is_(None), Attempt.finished_at >= start),
        )
        combined = others.where(
            Step.type == "combine", Step.finished_at >= start, Step.finished_at <= end
        )
        busy |= set(db.exec(overlapping)) | set(db.exec(combined))
        return busy

    def _configuration_after(
        self, directory: str, attempt: Attempt
    ) -> tuple[dict[str, str], dict[str, str]]:
        """The nested Agent configuration before and after the step. Where no ignore rules
        changed since it began, both leave out what git ignores now, so that what a step's
        installs put in a `.venv` or `node_modules` is not a change; otherwise, or for an
        Attempt that kept no rules, both are all there is. Neither leaves out a folder named for
        configuration or one that held tracked configuration as the step began. Raises GitError
        or OSError.
        """
        before = attempt.configuration_before or {}
        kept = attempt.ignore_rules_before
        if kept is None or self._git.ignore_rules(directory) != kept["rules"]:
            return before, checks.nested_configuration(Path(directory))
        ignored = self._git.ignored_paths(directory)
        return checks.without_ignored(before, ignored, kept["tracked"]), (
            checks.nested_configuration(Path(directory), ignored, kept["tracked"])
        )

    def _findings(
        self, db: Session, run: Run, step: Step, attempt: Attempt
    ) -> checks.Findings | None:
        """What changed since the Attempt began, or None if it was not one that is checked: a step
        that may not change files, or an Attempt made before the checks were.
        """
        if not _changes_files(_definition(run, step.key)):
            return None
        if attempt.refs_before is None or attempt.configuration_before is None:
            return None
        request = records.read_json(Path(attempt.directory), "request.json") or {}
        directory = request.get("directory")
        if not isinstance(directory, str):
            return checks.Findings([], [], "The directory the step ran in is not known.")
        try:
            refs = self._git.refs(directory)
            configuration_before, configuration = self._configuration_after(directory, attempt)
        except (GitError, OSError) as error:
            return checks.Findings([], [], f"The branches and tags could not be read: {error}")
        task = get_task(db, run.task_id)
        busy: set[int] | None = None  # worked out once, and only if a branch needs it

        def tolerates(branch: str, old: str) -> bool:
            nonlocal busy
            owner = db.exec(
                select(Task).where(
                    Task.project_id == task.project_id,
                    Task.id != task.id,
                    Task.worktree_branch == branch,
                )
            ).first()
            if owner is None or owner.id is None:
                return False
            if busy is None:
                busy = self._busy_during(db, task, attempt)
            if owner.id not in busy:
                return False
            try:
                return self._git.branch_contains(directory, branch, old)
            except GitError:
                return False

        return checks.Findings(
            checks.ref_changes(attempt.refs_before, refs, task.worktree_branch, tolerates),
            checks.configuration_changes(configuration_before, configuration),
        )

    # --- Accept ---------------------------------------------------------------------------

    def accept(
        self, db: Session, github: GitHub, run_id: int, approved: approval.Approved | None
    ) -> None:
        """Count the Step that failed the Run as succeeded and carry the Run on past it, which the
        user may do only where it failed solely because branches or tags changed (ADR-0013). Where
        its output also asks by its `ask`, the Run is Asking instead (ADR-0021).
        Nothing is restored. Like Retry it is an Approval: a Linked Task's Issue is read again and
        must be as approved.

        Raises NotFound, RuleViolation, InvalidInput or UpstreamFailure for what stops it.
        """
        run = db.get(Run, run_id)
        if run is None:
            raise NotFound("run_not_found", f"Run {run_id} does not exist.")
        self._acceptable_step(db, run)
        task = get_task(db, run.task_id)
        text = None
        if task.issue_number is not None or run.issue_number is not None:
            if task_text.issue_moved(run, task):
                raise RuleViolation("task_changed", "The Task is no longer linked to the Issue.")
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)

        lock_out_other_changes(db)
        db.refresh(run)
        task = get_task(db, run.task_id)
        if text is None:  # a Local Task's, read with changes locked out
            text = task_text.read(db, github, task)
            approval.check_approved(text, approved)
        step = self._acceptable_step(db, run)
        if task_text.issue_moved(run, task):
            raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
        self._check_task(db, task)
        task_text.hold_text(run, text)
        last = last_attempt(db, step.id)
        if last is not None:
            last.state, last.reason = "succeeded", None
        step.state, step.accepted, step.finished_at = "succeeded", True, utcnow()
        step.failure_reason = step.failure_message = None
        self._note_head(db, run, step)  # the branch as it stands at Accept
        run.state, run.finished_at = "running", None
        try:
            db.flush()
        except IntegrityError as error:  # an unfinished Run another request began meanwhile
            db.rollback()
            raise _already_has_a_run() from error
        self._forget_what_is_due()
        ask = _definition(run, step.key).get("ask")
        if last is not None and (questions := questions_of(ask, step.output)) is not None:
            step.finished_at = None
            self._wait_while_asking(run, step, last, questions)
        else:
            self._after_output(db, run, step)
        db.commit()
        self._do_what_is_due()
        self._changed()

    def _acceptable_step(self, db: Session, run: Run) -> Step:
        """The Step of a failed Run that Accept is offered for, or a refusal."""
        step = None
        if run.state == "failed":
            step = db.exec(
                select(Step).where(Step.run_id == run.id, Step.state == "failed")
            ).first()
        if step is None or step.failure_reason != "refs_changed":
            raise RuleViolation(
                "accept_not_offered",
                "Accept is only for a Step that failed because branches or tags changed.",
            )
        return step

    # --- Issue steps (ADR-0010) ---------------------------------------------------------

    def _carry_out_issue_step(self, db: Session, run: Run, step: Step) -> bool:
        """Post the Issue step's Comment to GitHub, then carry the Run on or fail it. Whether
        anything changed.

        A step caught halfway by a restart is run again, which is safe: the Comment is posted only
        if its marker is not on the Issue yet. A step of a file from before an Issue step only
        commented fails, writing nothing, with what a Task step is to say in its place.
        """
        definition = _definition(run, step.key)
        steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
        task = db.get(Task, run.task_id)
        project = db.get(Project, task.project_id) if task else None
        repo = project.github_repo if project else None
        failure: tuple[str, str | None] | None = None
        comment = None
        if (moved := moved_issue_keys.explanation(definition)) is not None:
            failure = ("issue_step_moved", moved)
        else:
            try:
                comment = rendering.render(definition["comment"], self._values(db, run, steps))
            except rendering.RenderError as error:
                failure = ("prompt_not_rendered", str(error))
        if failure is None and (
            task is None
            or repo is None
            or self._github is None
            or run.issue_number is None
            or task.issue_number != run.issue_number
            or task.issue_state != "open"
        ):
            failure = ("issue_not_writable", None)
        wrote = False
        if failure is None:
            assert repo is not None and run.issue_number is not None and comment is not None
            assert self._github is not None
            run_id, number, marker = run.id, run.issue_number, _comment_marker(run, step.key)
            db.commit()  # no transaction stays open while GitHub is written to
            try:
                wrote = True
                self._comment_on_issue(repo, number, run_id, step.key, comment, marker)
            except _RunEnded:  # cancelled meanwhile: nothing further is written
                pass
            except GitHubError as error:
                failure = ("github_failed", str(error))
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        if run.state not in ("queued", "running") or step.state != "running":
            return False
        if failure is not None:
            self._fail_step(run, step, *failure)
        else:
            step.state, step.finished_at = "succeeded", utcnow()
            self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        if wrote and self._sync is not None and project is not None:
            self._sync(project.id)
        return True

    # --- Task steps (ADR-0036) ---------------------------------------------------------------

    def _carry_out_task_step(self, db: Session, run: Run, step: Step) -> bool:
        """Record what the Task step says on the Task, then carry the Run on or fail it. The
        writes and the step's success are saved together, so a step caught by a restart is carried
        out again whole, and its Note is not added twice.
        """
        definition = _definition(run, step.key)
        steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
        failure: tuple[str, str | None] | None = None
        note = None
        items: list[task_creating.Item] = []
        try:
            if "note" in definition:
                note = rendering.render(definition["note"], self._values(db, run, steps))
            if "create" in definition:
                items = task_creating.plan(definition["create"], values_of(run, steps))
        except rendering.RenderError as error:
            failure = ("prompt_not_rendered", str(error))
        except task_creating.BadItems as error:
            failure = (error.reason, str(error))
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        if run.state not in ("queued", "running") or step.state != "running":
            return False
        assert run.id is not None
        if failure is None and db.get(Task, run.task_id) is None:
            failure = ("task_gone", None)
        if failure is None:
            try:
                if "create" in definition:
                    step.output = {
                        "items": task_creating.write(
                            db,
                            run.id,
                            get_task(db, run.task_id),
                            step.key,
                            definition["create"],
                            items,
                        )
                    }
                else:
                    task_steps.write(db, run.id, run.task_id, step.key, definition, note)
            except task_creating.BadItems as error:
                failure = (error.reason, str(error))
            except InvalidInput as error:
                failure = (error.reason, error.message)
        if failure is not None:
            self._fail_step(run, step, *failure)
        else:
            step.state, step.finished_at = "succeeded", utcnow()
            self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        return True

    # --- Merge steps (ADR-0042) --------------------------------------------------------------

    def _carry_out_merge_step(self, db: Session, run: Run, step: Step) -> bool:
        """Merge the Task's branch through its Pull request, if the Project lets Runs merge
        without you and nothing doubtful was found, and carry the Run on; or Skip the step, or
        fail it, leaving the branch as it is. Whether anything changed.

        GitHub and git's network are asked with no transaction open and the write lock free. The
        Run is read again just before anything is written to GitHub, and so is the Project's
        switch: a Cancel or a switch turned off since then is obeyed. A Cancel that comes between
        that and GitHub's merge can't be: the merge is then recorded on the Step, the Run stays
        Cancelled, and the Task is finished all the same, as its code is on the default branch.
        The step only records the merge: the Task is finished once the Run has ended
        (`_finish_merged_tasks`), as moving a Task to Done would Cancel the Run.
        """
        assert run.id is not None
        run_id = run.id
        waiting = step.checks_wait_started_at is not None
        if waiting and self._looked_lately(step) and self._merge_stands(run_id) is None:
            return False  # GitHub is asked about the checks no oftener than that
        facts = merge_steps.facts_of(db, run, step)
        kept = self._kept_wait(step)
        db.commit()  # no transaction stays open while GitHub or git is asked
        outcome: merge_steps.Outcome
        if (skipped := merge_steps.skip_of(facts)) is not None:
            outcome = skipped
        elif self._github is None:
            outcome = merge_steps.Failed("merge_github_unavailable", "cdeck has no GitHub to ask.")
        else:
            outcome = merge_steps.carry_out(
                db,
                self._git,
                self._github,
                facts,
                run_id,
                lambda: self._merge_stands(run_id),
                lambda: utcnow(),
                kept,
            )
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        ended = run.state not in ("queued", "running") or step.state != "running"
        if isinstance(outcome, merge_steps.Merged):
            step.output = outcome.output
            step.finish_owed = True  # in the commit that records the merge
            if not ended:
                step.state, step.finished_at = "succeeded", utcnow()
                self._begin_next(db, run, get_task(db, run.task_id))
        elif ended or isinstance(outcome, merge_steps.Stopped):
            db.rollback()
            return False
        elif isinstance(outcome, merge_steps.Waiting):
            changed = step.checks_wait_started_at is None or step.checks_seen != outcome.wait.seen
            step.output = outcome.output
            step.checks_wait_started_at = outcome.wait.started_at
            step.checks_seen = outcome.wait.seen
            step.checks_looked_at = utcnow()
            db.commit()
            return changed
        elif isinstance(outcome, merge_steps.Skipped):
            step.state, step.finished_at = "skipped", utcnow()
            step.skip_reason = merge_steps.SKIP_TEXT[outcome.reason]
            self._begin_next(db, run, get_task(db, run.task_id))
        else:
            self._fail_step(run, step, outcome.code, outcome.message)
        db.commit()
        self._do_what_is_due()
        self._finish_merged_tasks()
        return True

    @staticmethod
    def _looked_lately(step: Step) -> bool:
        looked = step.checks_looked_at
        return looked is not None and utcnow() - as_utc(looked) < merge_steps.LOOK_EVERY

    @staticmethod
    def _kept_wait(step: Step) -> merge_steps.Wait | None:
        """What a Merge step that waits for checks kept, None for one that does not wait yet."""
        stored = merge_steps.stored_output(step.output)
        if step.checks_wait_started_at is None or stored is None:
            return None
        return merge_steps.Wait(
            stored.url, stored.head, stored.method, step.checks_wait_started_at, step.checks_seen
        )

    def _merge_stands(self, run_id: int) -> merge_steps.Skipped | merge_steps.Stopped | None:
        """Read afresh, just before a Merge step writes to GitHub: whether it may still go on, or
        what it comes to now. The Project is read in a session of its own, with no lock held.
        """
        with Session(self._engine) as fresh:
            run = fresh.get(Run, run_id)
            if run is None or run.state not in ("queued", "running"):
                return merge_steps.Stopped()
            task = fresh.get(Task, run.task_id)
            project = fresh.get(Project, task.project_id) if task else None
            if project is None:
                return merge_steps.Stopped()
            if project.github_repo is None:
                return merge_steps.Skipped("no_repo")
            if not project.merge_without_you:
                return merge_steps.Skipped("switch_off")
        return None

    def _finish_merged_tasks(self) -> bool:
        """Finish each Task whose Run recorded a merge once that Run has ended, however it ended
        (Completed, Failed or Cancelled), as a Sync would on finding the merge: the combined Child
        Tasks, the Worktrees and the Queue are looked at too. Idempotent, and left to the next
        Sync where GitHub can't be read back. Whether any Task was finished.
        """
        if self._session_host is None or self._github is None:
            return False
        with Session(self._engine) as db:
            query = (
                select(Step.id)
                .join(Run, col(Run.id) == Step.run_id)
                .where(
                    Step.finish_owed,
                    col(Run.state).not_in(UNFINISHED_RUN_STATES),
                )
            )
            owed = [step_id for step_id in db.exec(query) if step_id is not None]
        finished = False
        for step_id in owed:
            try:
                with Session(self._engine) as db:
                    finished |= self._finish_merged_task(db, step_id)
            except Exception:
                logger.exception("Finishing the Task of the Merge step %s", step_id)
        if finished:
            self._changed()
        return finished

    def _finish_merged_task(self, db: Session, step_id: int) -> bool:
        """Finish the Task of one Merge step that recorded a merge, then clear what says it is
        owed. Whether the Task was finished.
        """
        assert self._github is not None and self._session_host is not None
        step = db.get(Step, step_id)
        run = db.get(Run, step.run_id) if step else None
        task = db.get(Task, run.task_id) if run else None
        if step is None or run is None or task is None:
            return self._settled(db, step_id, False)
        stored = merge_steps.stored_output(step.output)
        project = get_project(db, task.project_id)
        repo, branch, task_id = project.github_repo, task.worktree_branch, task.id
        db.commit()  # no transaction stays open while GitHub is asked
        if not (stored and repo and branch and task_id):
            return self._settled(db, step_id, False)
        pull = merging.read_back(self._github, repo, branch, stored.url)
        merged = merging.Merged(stored.url, stored.head, stored.method, stored.merge_commit, pull)
        done = merging.finish_after_merge(
            db, self._git, self._session_host, self._changed, task_id, merged
        )
        self._settled(db, step_id, done.finished)
        return done.finished

    def _settled(self, db: Session, step_id: int, finished: bool) -> bool:
        """The Task is owed nothing more by the Step: what a later Sync finds, it finishes."""
        lock_out_other_changes(db)
        step = db.get(Step, step_id)
        if step is not None and step.finish_owed:
            step.finish_owed = False
            db.add(step)
        db.commit()
        return finished

    # --- Delegate steps (ADR-0024) -----------------------------------------------------------

    def _carry_out_delegate_step(self, db: Session, run: Run, step: Step) -> bool:
        """Begin a Child Run on each Task the creating step made, then carry the Run on, or fail
        the step. Whether anything changed.

        The Answer at the Gate the step names is the Approval of every Child Run. Nothing begins
        unless every Child Run can, so a Retry of a failed step begins them all, once.
        """
        definition = _definition(run, step.key)
        failure: tuple[str, str | None] | None = None
        plan: _Delegation | None = None
        try:
            plan = self._plan_delegation(db, run, definition)
        except _BadDelegation as error:
            failure = (error.reason, str(error))
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        if run.state not in ("queued", "running") or step.state != "running":
            return False
        if failure is None:
            try:  # as the database is now, which a request may have changed meanwhile
                plan = self._plan_delegation(db, run, definition)
            except _BadDelegation as error:
                failure = (error.reason, str(error))
        child_ids: list[int] = []
        if failure is not None:
            self._fail_step(run, step, *failure)
        else:
            assert plan is not None
            child_ids = self._begin_child_runs(db, run, step, plan)
            step.state, step.finished_at = "succeeded", utcnow()
            step.output = {
                "runs": [
                    {"index": c.index, "task_id": c.task_id, "run_id": child_ids[n]}
                    for n, c in enumerate(plan.children)
                ]
            }
            self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        for child_id in child_ids:  # one that waited only for its Worktree can start now
            self._try_to_start(db, child_id)
        return True

    # --- Join steps (ADR-0024) ----------------------------------------------------------------

    def _carry_out_join_step(self, db: Session, run: Run) -> bool:
        """Carry on a Run At a Join once every Child Run of the Delegate step it names is
        Completed or Cancelled. Whether anything changed.

        A Failed Child Run holds the Join until it is Retried, and an Asking one keeps it waiting.
        """
        step = db.exec(
            select(Step).where(Step.run_id == run.id, Step.type == "join", Step.state == "running")
        ).first()
        if step is None or not self._children_have_ended(db, run, step):
            return False
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        # As the database is now: a Retry may have begun a Child Run again meanwhile.
        if run.state != "at_join" or step.state != "running":
            return False
        children = self._children_of(db, run, _definition(run, step.key)["delegate"])
        if any(c is not None and c.state not in _ENDED_RUN_STATES for c in children):
            return False
        # A Child Run whose Task was deleted is gone, and counts as Cancelled.
        cancelled = any(c is None or c.state == "cancelled" for c in children)
        step.output = {
            "outcome": "some_cancelled" if cancelled else "completed",
            "summaries": [
                summary for c in children if c is not None and (summary := _summary_of(db, c))
            ],
        }
        step.state, step.finished_at = "succeeded", utcnow()
        run.state = "running"
        self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        return True

    # --- Combine steps (ADR-0029) -------------------------------------------------------------

    def _carry_out_combine_step(self, db: Session, run: Run, step: Step) -> bool:
        """Merge the branches of the Completed Child Runs onto the Parent Task's branch, in its
        Worktree, made now if it has none, and carry the Run on, or fail the step. Whether
        anything changed.

        The step waits like an Agent step that changes files: for a cancelled step of the Task to
        stop, for the Task's Session to end and for the Project's turn to make the Worktree. It
        runs no Agent, so it takes no place under the cap. The merge is made while the write lock
        is held, so that a Cancel waits for it and never meets half of it.
        """
        definition = _definition(run, step.key)
        task = get_task(db, run.task_id)
        project = get_project(db, task.project_id)
        waiting: WaitingFor | None = None
        failure: tuple[str, str | None] | None = None
        if not project.parallel_sessions:
            failure = ("parallel_sessions_off", None)
        elif occupancy.has_stopping_step(db, task.id):
            waiting = "stopping"
        elif self._session_holds(task):
            waiting = "session"
        elif needs_new_worktree(project, task):
            try:
                self._make_worktree(db, task, run)
            except TurnTaken:
                db.rollback()
                waiting = "worktree"
            except RuleViolation as error:
                failure = ("worktree_failed", error.message)
        lock_out_other_changes(db)
        self._forget_what_is_due()
        db.refresh(run)
        db.refresh(step)
        if run.state not in ("queued", "running") or step.state != "running":
            db.rollback()
            return False
        output: dict[str, Any] | None = None
        if failure is None and waiting is None:
            try:  # as the database is now, which a request may have changed meanwhile
                output = self._combine(db, run, definition, get_task(db, run.task_id), project)
            except _BadCombine as error:
                failure = (error.reason, str(error))
        if waiting is not None:
            if (run.state, step.waiting_for) == ("queued", waiting):
                db.rollback()
                return False
            run.state, step.waiting_for, step.waiting_reset = "queued", waiting, None
        elif failure is not None:
            step.clear_waiting()
            self._fail_step(run, step, *failure)
        else:
            step.clear_waiting()
            step.output = output
            step.state, step.finished_at = "succeeded", utcnow()
            run.state = "running"
            self._begin_next(db, run, get_task(db, run.task_id))
        db.commit()
        self._do_what_is_due()
        return True

    def _combine(
        self, db: Session, run: Run, definition: dict[str, Any], task: Task, project: Project
    ) -> dict[str, Any]:
        """Merge, in list order, the tips of the Completed Child Runs of the Delegate step the
        Join names that no other Completed child's tip holds, onto the Task's branch, and what
        the step gives: `combined`, `left_out`, `branch` and `tip`. Raises `_BadCombine`, having
        changed nothing, naming why it can't.
        """
        directory = project.working_dir
        join = _definition(run, definition["join"])
        listed = self._listed_children(db, run, join["delegate"])
        children = [
            (index, child)
            for index, child in listed
            if child is not None and child.state == "completed"
        ]
        # Cancelled children, and those whose Run is gone, are left out.
        left_out = [
            (index, child) for index, child in listed if child is None or child.state == "cancelled"
        ]
        found: list[_ChildTip] = []
        for index, child in children:
            branch = (get_task(db, child.task_id).worktree_branch) if child.task_id else None
            tip = child.end_commit
            try:
                held = bool(branch and tip and self._git.branch_contains(directory, branch, tip))
            except GitError as error:
                raise _BadCombine(
                    "base_unavailable", f"The branch {branch} could not be read: {error}"
                ) from error
            if not held or branch is None or tip is None:
                raise _BadCombine(
                    "base_unavailable",
                    f"The branch {branch or '(none)'} of {_named(child)} no longer holds the "
                    "commit its Run Completed with.",
                )
            found.append(_ChildTip(index, child, branch, tip))
        try:
            leaves = [
                mine.tip
                for mine in found
                if not any(
                    self._git.commit_contains(directory, other.tip, mine.tip)
                    and (other.tip != mine.tip or other.index < mine.index)
                    for other in found
                    if other.index != mine.index
                )
            ]
            assert task.worktree_path is not None and task.worktree_branch is not None
            unfinished = self._git.unfinished_work(task.worktree_path)
            if unfinished is not None:
                raise _BadCombine(
                    "worktree_dirty",
                    f"The Worktree of {task.worktree_branch}: {unfinished}",
                )
            self._git.merge_commits(task.worktree_path, leaves)
            tip = self._git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
        except MergeConflict as error:
            child_branch = next((c.branch for c in found if c.tip == error.commit), error.commit)
            raise _BadCombine(
                "combine_conflict",
                f"Merging {child_branch} onto {task.worktree_branch} conflicts in: "
                f"{', '.join(error.paths)}.",
            ) from error
        except BranchNotRestored as error:
            raise _BadCombine("branch_not_restored", str(error)) from error
        except GitError as error:
            raise _BadCombine("worktree_failed", str(error)) from error
        return {
            "combined": [_combined_entry(c.index, c.run, c.tip) for c in found],
            "left_out": [_combined_entry(index, child) for index, child in left_out],
            "branch": task.worktree_branch,
            "tip": tip,
        }

    def _children_have_ended(self, db: Session, run: Run, step: Step) -> bool:
        children = self._children_of(db, run, _definition(run, step.key)["delegate"])
        return all(c is None or c.state in _ENDED_RUN_STATES for c in children)

    def _children_of(self, db: Session, run: Run, delegate_key: str) -> list[Run | None]:
        """The Child Runs a Delegate step began, in the order of its list; None for one that is
        gone, as the Run's id is given out again and may now be another's.
        """
        return [child for _, child in self._listed_children(db, run, delegate_key)]

    def _listed_children(
        self, db: Session, run: Run, delegate_key: str
    ) -> list[tuple[int, Run | None]]:
        """`_children_of`, each with its place in the list the Child Tasks were made from."""
        step = db.exec(select(Step).where(Step.run_id == run.id, Step.key == delegate_key)).one()
        found: list[tuple[int, Run | None]] = []
        for began in (step.output or {}).get("runs", []):
            child = db.get(Run, began["run_id"])
            ours = (
                child is not None
                and child.parent_run_id == run.id
                and child.parent_step_key == delegate_key
            )
            found.append((began["index"], child if ours else None))
        return found

    def _plan_delegation(self, db: Session, run: Run, definition: dict[str, Any]) -> "_Delegation":
        """What the Delegate step is to begin, as the database has it now, with everything that
        can be checked without GitHub checked. Raises `_BadDelegation` where a Child Run can't be
        begun, naming why.
        """
        steps = list(
            db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position)))
        )
        own = run_children.approved_children(definition)  # Run children holds its own list
        gate: Step | None = None
        if own is not None:
            listed = [{"index": c.index, "task_id": c.task_id} for c in own]
            items = [(c.title, c.body, c.blockers) for c in own]
        else:
            by_key = {s.key: s for s in steps if s.state == "succeeded"}
            creating, gate = by_key.get(definition["tasks"]), by_key.get(definition["approved_by"])
            listed = (creating.output or {}).get("items") if creating else None
            if creating is None or gate is None or not isinstance(listed, list):
                raise _BadDelegation("children_not_listed", "No Task was created by that step.")
            creating_definition = _definition(run, creating.key)
            if (moved := moved_issue_keys.explanation(creating_definition)) is not None:
                raise _BadDelegation("issue_step_moved", moved)
            try:
                items = [
                    (item.title, item.body, item.blocked_by)
                    for item in task_creating.plan(
                        creating_definition["create"], values_of(run, steps)
                    )
                ]
            except task_creating.BadItems as error:
                raise _BadDelegation(error.reason, str(error)) from error
        task = get_task(db, run.task_id)
        project = get_project(db, task.project_id)
        name = definition["workflow"]
        context = self._validation_context(db)
        if (held_document := definition.get("workflow_document")) is not None:
            # Run children holds the Workflow as it was when you confirmed.
            workflow = files.check(name, json.dumps(held_document), context)
        else:
            workflow = files.read(name, context)
        if workflow is None:
            raise _BadDelegation("child_workflow_unusable", f"There is no Workflow {name!r}.")
        if workflow.error is not None:
            raise _BadDelegation(
                "child_workflow_unusable", f"Workflow {name!r} is not valid: {workflow.error}"
            )
        if not workflow.names_project(project.name):
            raise _BadDelegation(
                "child_workflow_unusable",
                f"Workflow {name!r} does not name Project {project.name!r}.",
            )
        assert workflow.document is not None
        if files.has_delegate_step(workflow.document):
            raise _BadDelegation(
                "child_workflow_unusable",
                f"Workflow {name!r} has a Delegate step, and a Child Run may not delegate.",
            )
        if files.declares_track(workflow.document):
            raise _BadDelegation(
                "child_workflow_unusable",
                f"Workflow {name!r} declares `track`, and a Child Run may not change Track.",
            )
        busy = occupancy.unfinished_task_ids(db)
        children = []
        for made in listed:
            index = made["index"]
            child_task = db.get(Task, made["task_id"])
            name = f"T-{made['task_id']}"
            if (
                child_task is None
                or child_task.project_id != project.id
                or (own is None and child_task.issue_number is not None)
                or child_task.parent_id != run.task_id
            ):
                raise _BadDelegation(
                    "child_task_unavailable", f"{name} is not a Child Task of this Run's Task."
                )
            if child_task.column == "done" or child_task.id in busy:
                raise _BadDelegation(
                    "child_task_unavailable",
                    f"{name} is in Done or already has an unfinished Run.",
                )
            if (reason := unusable_reason(workflow, child_task, project)) is not None:
                raise _BadDelegation("child_workflow_unusable", f"For {name}: {reason}")
            title, body, blocked_by = items[index]
            held = own[index].held if own is not None else None
            children.append(_ChildPlan(index, child_task.id, title, body, blocked_by, held))
        placed = {child.index for child in children}
        for child in children:
            if any(blocker not in placed for blocker in child.blockers):
                raise _BadDelegation(
                    "child_task_unavailable",
                    f"T-{child.task_id} builds on an item that was not made.",
                )
        return _Delegation(workflow, gate, children)

    def _begin_child_runs(
        self, db: Session, run: Run, step: Step, plan: "_Delegation"
    ) -> list[int]:
        """Begin one Child Run for each child of the plan, in list order, each holding the text
        cdeck wrote and the Answer at the Gate. Returns their ids.
        """
        assert plan.workflow.document is not None
        if plan.gate is not None:
            approval_fields = {
                "approved_by_gate": plan.gate.key,
                "approved_answer": (plan.gate.output or {}).get("answer"),
                "approved_at": plan.gate.finished_at,
            }
        else:  # Run children: the confirmation that began the Parent Run
            approval_fields = {
                "approved_by_gate": run_children.APPROVED_BY,
                "approved_answer": run_children.APPROVED_ANSWER,
                "approved_at": run.created_at,
            }
        ids = []
        begun: dict[int, int] = {}  # each Child Run's id, by its place in the list
        for child in plan.children:
            task = get_task(db, child.task_id)
            # What was approved at the Gate is the title and body, and no Notes: any Note the Task
            # has since was not read at that Answer. Run children holds the Notes it showed.
            text = child.held or {
                **task_text.approved_fields(child.title, child.body),
                "task_notes": [],
            }
            started = Run(
                task_id=task.id,
                workflow_id=plan.workflow.id,
                workflow_name=plan.workflow.name,
                workflow=plan.workflow.document,
                **text,
                parent_run_id=run.id,
                parent_step_key=step.key,
                model=run.model,  # a Child Run runs with the model its parent was given
                model_agent=run.model_agent,
                **track_workflow.run_fields(task),
                **approval_fields,
            )
            db.add(started)
            db.flush()
            assert started.id is not None
            run_blockers.set_blockers(db, started, [begun[place] for place in child.blockers])
            ids.append(started.id)
            begun[child.index] = started.id
            self._begin_next(db, started, task)
        return ids

    def _still_unfinished(self, run_id: int | None) -> None:
        """Raise `_RunEnded` if the Run, read afresh, has been ended meanwhile by a Cancel."""
        with Session(self._engine) as fresh:
            state = fresh.exec(select(Run.state).where(Run.id == run_id)).first()
        if state not in ("queued", "running"):
            raise _RunEnded

    def _comment_on_issue(
        self, repo: str, number: int, run_id: int | None, key: str, comment: str, marker: str
    ) -> None:
        """Post the Comment, unless the Issue has one with this marker already. Nothing else is
        ever written to GitHub by an Issue step.

        Just before the write the Run is read afresh, and the writing stops, raising `_RunEnded`,
        if a Cancel has ended it meanwhile.
        """
        github = self._github
        assert github is not None
        posted = any(marker in c.body for c in github.comments(repo, number).visible)
        self._still_unfinished(run_id)
        if not posted:
            github.post_comment(repo, number, _comment_body(comment, run_id, key, marker))

    def _fail_step(self, run: Run, step: Step, reason: str, message: str | None) -> None:
        step.state = "failed"
        step.failure_reason = reason
        step.failure_message = " ".join(
            part for part in (FAILURE_TEXT.get(reason), message) if part
        )
        step.finished_at = utcnow()
        run.state = "failed"
        run.finished_at = utcnow()
        self._notify("failed", run, step.failure_message or "The Run failed.")


# What a Child Run has come to when a Join stops waiting for it.
_ENDED_RUN_STATES = ("completed", "cancelled")


def _summary_of(db: Session, run: Run) -> str | None:
    """The `summary` the last Agent step or Model step of the Run gave, or None if none."""
    query = (
        select(Step)
        .where(
            Step.run_id == run.id,
            col(Step.type).in_(ATTEMPT_STEP_TYPES),
            Step.state == "succeeded",
        )
        .order_by(col(Step.position).desc())
    )
    step = db.exec(query).first()
    summary = (step.output or {}).get("summary") if step else None
    return summary if isinstance(summary, str) and summary else None


class _BackendNotSet(Exception):
    pass


class _RunEnded(Exception):
    """The Run was ended (by a Cancel) while its Issue step was about to write."""


class _BadDelegation(Exception):
    """A Delegate step can't begin its Child Runs: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class _ChildTip(NamedTuple):
    """A Completed Child Run a Combine step merges: its place in the list, the Run, its Task's
    branch and the commit the Run Completed with.
    """

    index: int
    run: Run
    branch: str
    tip: str


def _combined_entry(index: int, child: Run | None, commit: str | None = None) -> dict[str, Any]:
    """How a Combine step lists a Child Run it combined or left out; one whose Run is gone has
    only its place. A combined one holds the `commit` its Run ended with.
    """
    if child is None:
        return {
            "index": index,
            "task_id": None,
            "run_id": None,
            "issue_number": None,
            "title": None,
        }
    return {
        "index": index,
        "task_id": child.task_id,
        "run_id": child.id,
        "issue_number": child.issue_number,
        "title": child.issue_title or child.task_title,
        **({} if commit is None else {"commit": commit}),
    }


class _BadCombine(Exception):
    """A Combine step can't merge: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass
class _Due:
    """What a transaction has made due once it has committed, kept per thread: the Notifications
    to send, and the Tasks whose blockers in Done git is asked about, as that is slow and is never
    done under the write lock.
    """

    notifications: list[RunNotification] = dataclass_field(default_factory=list)
    git_checks: list[int] = dataclass_field(default_factory=list)


@dataclass(frozen=True)
class _ChildPlan:
    index: int  # in the list
    task_id: int
    title: str  # as cdeck wrote it
    body: str
    blockers: tuple[int, ...]  # the places in the list of those it builds on
    held: dict[str, Any] | None = None  # the text its Run holds, where the Run itself says


@dataclass(frozen=True)
class _Delegation:
    workflow: files.WorkflowFile
    gate: Step | None  # the Gate whose Answer approves each Child Run; None for Run children
    children: list[_ChildPlan]


@dataclass(frozen=True)
class Delegation:
    """What a Gate that a Delegate step names shows besides its message (ADR-0024): the Workflow
    the Child Runs will carry out, and the list as it will be written, or why it can't be.
    """

    workflow_id: str
    workflow_name: str
    items: list[tuple[str, str]]  # title and body of each Child Task, as they will be made
    problem: str | None
    stacked: int = 0  # how many items build on an earlier one


def delegations_at(run: Run, steps: list[Step], gate_key: str) -> list[Delegation]:
    """What cdeck shows at the Gate of the Run with this id for each Delegate step that names it
    in `approved_by`: none for any other Gate.
    """
    found = []
    for definition in files.walk(run.workflow["steps"]):
        if definition["type"] != "delegate" or definition.get("approved_by") != gate_key:
            continue
        creating = _definition(run, definition["tasks"])
        items: list[tuple[str, str]] = []
        stacked = 0
        problem = None
        if (moved := moved_issue_keys.explanation(creating)) is not None:
            problem = moved
        else:
            try:
                made = task_creating.plan(creating["create"], values_of(run, steps))
                items = [(item.title, item.body) for item in made]
                stacked = sum(1 for item in made if item.blocked_by)
            except task_creating.BadItems as error:
                problem = str(error)
        found.append(
            Delegation(
                workflow_id=definition["workflow"],
                workflow_name=files.peek_name(definition["workflow"]),
                items=items,
                problem=problem,
                stacked=stacked,
            )
        )
    return found


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _delegation_effect(delegation: Delegation, at_a_time: int) -> str:
    if delegation.problem is not None:
        return f"Creates nothing and begins no Child Run: {delegation.problem}"
    count = len(delegation.items)
    pace = "one at a time" if at_a_time == 1 else f"up to {at_a_time} at a time"
    effect = (
        f"Creates {_plural(count, 'Child Task', 'Child Tasks')} and begins a Child Run of "
        f"{delegation.workflow_name} on each, {pace}."
    )
    if delegation.stacked == 0:
        return f"{effect} None build on an earlier one."
    return f"{effect} {delegation.stacked} build on an earlier one, as a stack."


def _delegating_answers(run: Run, gate_key: str, delegate_id: str) -> set[str] | None:
    """The answers of the Gate after which the Delegate step runs, where a Condition on the
    Gate's answer holds it in some cases only; None where nothing so limits it.
    """
    for step in files.walk(run.workflow["steps"]):
        if step["type"] != "condition" or step["value"] != f"{gate_key}.answer":
            continue
        inside = {
            str(case)
            for case, branch in step["cases"].items()
            if any(s["id"] == delegate_id for s in files.walk(branch))
        }
        if inside:
            return inside
    return None


def answer_effects(
    run: Run, steps: list[Step], gate_key: str, definition: dict[str, Any], at_a_time: int
) -> list[tuple[str, str | None]]:
    """What each Answer of the Gate will do, in the order of its `answers`: what cdeck derives at
    a Delegate step's `approved_by` Gate and at the Gate it adds for a Track change, else what the
    file says it does, else None. `at_a_time` is how many Child Runs of Agent steps that change
    files may go side by side (`Runs.at_a_time`).
    """
    names = files.answer_names(definition)
    says = files.answer_does(definition)
    effects: dict[str, str | None] = {name: says.get(name) for name in names}
    if gate_key == TRACK_GATE_KEY:
        change = definition["track_change"]
        old, new = change["from_track"] or "untriaged", change["to_track"]
        picked = change["workflow_name"]
        then = (
            f" and begins a Run of the Workflow {picked}"
            if picked
            else ", though no Workflow is picked for it, so no Run begins"
        )
        effects[TRACK_GO] = f"Changes the Track from {old} to {new}{then}."
        effects[TRACK_NO] = f"Leaves the Track at {old} and ends the Run."
        return list(effects.items())
    for definition_of in files.walk(run.workflow["steps"]):
        if definition_of["type"] != "delegate" or definition_of.get("approved_by") != gate_key:
            continue
        limited = _delegating_answers(run, gate_key, definition_of["id"])
        delegation = next(
            (
                d
                for d in delegations_at(run, steps, gate_key)
                if d.workflow_id == definition_of["workflow"]
            ),
            None,
        )
        if delegation is None:
            continue
        for name in names:
            if limited is None or name in limited:
                effects[name] = _delegation_effect(delegation, at_a_time)
    return list(effects.items())


def _joined(message: str | None, note: str) -> str | None:
    """The reason a Step failed for, followed by what the checks found, if anything."""
    return " ".join(part for part in (message, note) if part) or None


def _comment_marker(run: Run, key: str) -> str:
    """What tells the Comment of this Run's Step from any other's. A Run's id is given out again
    once it is deleted, so its creation time is part of it.
    """
    # Without a zone: SQLite hands the time back without one.
    created = run.created_at.replace(tzinfo=None).isoformat(timespec="microseconds")
    return f"<!-- cdeck run={run.id} step={key} created={created} -->"


def _comment_body(text: str, run_id: int | None, key: str, marker: str) -> str:
    """The Comment as posted: the step's text with no HTML comment of its own (which could forge
    a marker) and no `@` that would notify anybody, then a visible line and the hidden marker.
    """
    text = rendering.HTML_COMMENT.sub("", text).replace("@", "@\u200b").strip()
    return f"{text}\n\n_Posted by cdeck (Run {run_id}, step {key})._\n{marker}"


@event.listens_for(SASession, "after_commit")
def _announce_cancels(db: SASession) -> None:
    """Announce the Runs that other parts of cdeck Cancelled (a Task reaching Done), now that the
    transaction that cancelled them has committed.
    """
    pending = db.info.pop(cancelling.NOTIFY_KEY, None)
    if pending and (runs := _runs_on.get(db.get_bind())) is not None:
        runs._announce_cancels(pending)


@event.listens_for(SASession, "after_rollback")
def _forget_cancels(db: SASession) -> None:
    db.info.pop(cancelling.NOTIFY_KEY, None)


def _changes_files(definition: dict[str, Any]) -> bool:
    """Whether the Step may change files: an Agent step does unless it says not, and a Model step,
    which has no tools, never does.
    """
    return occupancy.changes_files(definition)


def _limit_of(definition: dict[str, Any]) -> str:
    """The limit a step counts under, `local` (the cap on local Attempts), `changing` (the Agent
    step limit) or `read_only` (the Read-only step limit). `definition` is as the step is carried
    out, so that a Model step falling back to Claude counts there.
    """
    if local_steps.names_backend(definition):
        return "local"
    return "changing" if _changes_files(definition) else "read_only"


def _named(run: Run) -> str:
    """How a message names the Task of a Child Run: `T-<id>`, or `Issue #<number>`."""
    return f"T-{run.task_id}" if run.issue_number is None else f"Issue #{run.issue_number}"


def _definition(run: Run, key: str) -> dict[str, Any]:
    """The Step of the Run's copy of the Workflow with this id."""
    return next(step for step in files.walk(run.workflow["steps"]) if step["id"] == key)


def step_definition(run: Run, step: Step) -> dict[str, Any]:
    """The Step's definition as recorded on its row, or, for a Step with none recorded, the one in
    the Run's copy of the Workflow.
    """
    return step.definition if step.definition is not None else _definition(run, step.key)


def _next_definition(
    definitions: list[dict[str, Any]], recorded: list[Step]
) -> dict[str, Any] | None:
    """The first Step not yet recorded, going into the branch each Condition took, so that a Run
    carries on with what follows the Condition once the branch is done.
    """
    by_key = {step.key: step for step in recorded}
    for definition in definitions:
        step = by_key.get(definition["id"])
        if step is None:
            return definition
        if definition["type"] == "condition" and step.state == "succeeded":
            if step.took_otherwise:
                branch = definition["otherwise"]
            else:
                branch = next(
                    b for c, b in definition["cases"].items() if rendering.as_text(c) == step.branch
                )
            if (found := _next_definition(branch, recorded)) is not None:
                return found
    return None


_INTERRUPTED = {
    "format": 1,
    "result": "failed",
    "reason": "interrupted",
    "reset": None,
    "message": None,
    "facts": {},
}


def _already_has_a_run() -> RuleViolation:
    return RuleViolation("run_unfinished", "This Task already has an unfinished Run.")
