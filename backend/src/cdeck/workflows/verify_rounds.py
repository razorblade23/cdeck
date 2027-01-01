"""Verify rounds (ADR-0053): where the Verify commands fail, a new Attempt of the Agent step, in a
conversation of its own and with a prompt cdeck writes, that fixes what failed. The commands then
run again.

Until its Attempt starts, a round is told by `next_round` on the verifying of the Attempt before
it, so that it waits its turn as any Attempt of the step does. Likewise `again` marks the step's
last Attempt, whose commands a Retry or an Accept is to run once more with no Agent. Free
functions that take the `AgentSteps`
instance, as in `merge_step.fixing`.
"""

from collections.abc import Collection
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import step_memory
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.worktrees import session_directory
from cdeck.git import GitError
from cdeck.workflows import files, records, rendering, task_text, verifying
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.step_kinds.progress import Failed, Progress, Running
from cdeck.workflows.your_words import your_words

FIXED, CANNOT_FIX = "fixed", "cannot_fix"
LISTED_FILES = 200  # how many uncommitted files a round is told of

# What the Agent gives back. Every field is required and no other allowed, which Codex insists on.
OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "summary", "questions"],
    "properties": {
        "outcome": {"type": "string", "enum": [FIXED, CANNOT_FIX]},
        "summary": {
            "type": "string",
            "description": "What was wrong and what you changed, or why you can't fix it.",
        },
        "questions": {
            "type": "string",
            "description": "Leave empty: nobody can answer questions here.",
        },
    },
}

# What of the step's definition a round keeps: its Agent, Grants, limits, model, Thinking level and
# `verify`.
_KEPT = (
    "id",
    "type",
    "agent",
    "grants",
    "grants_document",
    "limits",
    "model",
    "keep_model",
    "thinking",
    "verify",
)


def agent_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """The Agent step as a round's Attempt is carried out: no skill, cdeck's output schema and,
    where `verify` names one, its model.
    """
    kept = {key: definition[key] for key in _KEPT if key in definition}
    model = definition["verify"].get("model")
    if model is not None:
        kept["model"] = model
    return {**kept, "changes_files": True, "output": OUTPUT}


def _last(db: Session, step: Step) -> Attempt | None:
    query = select(Attempt).where(Attempt.step_id == step.id).order_by(col(Attempt.number).desc())
    return db.exec(query).first()


def due(db: Session, step: Step) -> Attempt | None:
    """The Attempt whose failed verifying the step's next Attempt is a round for, if any."""
    last = _last(db, step)
    if last is not None and step.fallback_note is not None and last.verify_round is not None:
        # A round's Attempt met a Plan limit: the fallback makes the same round.
        last = _before(db, step, last)
    if last is None or not (last.verification or {}).get("next_round"):
        return None
    return last


def _before(db: Session, step: Step, attempt: Attempt) -> Attempt | None:
    """The newest Attempt before this one that was verified."""
    query = (
        select(Attempt)
        .where(Attempt.step_id == step.id, Attempt.number < attempt.number)
        .order_by(col(Attempt.number).desc())
    )
    return next((a for a in db.exec(query) if a.verification is not None), None)


def again_due(db: Session, step: Step) -> Attempt | None:
    """The Attempt whose Verify commands are to run once more, if any."""
    last = _last(db, step)
    if last is None or not (last.verification or {}).get("again"):
        return None
    return last


def is_again_waiting(db: Session, run: Run) -> bool:
    """Whether what the Run's step waits to start is only its Verify commands."""
    query = select(Step).where(Step.run_id == run.id, Step.state == "running")
    return any(again_due(db, step) is not None for step in db.exec(query))


def forget(db: Session, step: Step) -> None:
    """Drop a round, or a go of the commands, that never started, as at a Retry."""
    last = _last(db, step)
    if last is not None and last.verification is not None:
        kept = {k: v for k, v in last.verification.items() if k not in ("next_round", "again")}
        last.verification = kept


def ask_again(attempt: Attempt, *, retried: bool) -> None:
    """Have the Attempt's Verify commands run once more, when the step's turn comes. At a Retry
    every round is to be had again; an Accept goes on with the rounds that are left.
    """
    before = verifying.lasting(attempt)
    attempt.verification = {
        **(attempt.verification or {}),
        "again": True,
        "retried": retried or before.get("retried", False),
    }


def run_again(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    step: Step,
    attempt: Attempt,
    definition: dict[str, Any],
    limits: dict[str, Any],
) -> None:
    """Run the Verify commands on the branch as it now stands, on the Attempt they were last for:
    no Agent runs. What the checks after them compare with is taken anew, so that what changed
    since the Attempt's Agent ran is not held against it.
    """
    directory = Path(attempt.directory)
    request = records.read_json(directory, "request.json") or {}
    try:
        project = get_project(db, task.project_id)
        worktree = str(session_directory(ctx.git, project, task, None))
    except RuleViolation as error:
        ctx.fail(run, step, "worktree_failed", error.message)
        return
    began = verifying.began_at(attempt, task)
    try:
        refs, configuration, rules = ctx.snapshot(worktree)
        # The commands start now, so the memory limit is the present one.
        limit = step_memory.limit_bytes(db)
        request = {**request, "directory": worktree, "memory_limit": limit}
        records.write_json(directory, "request.json", request)
    except (GitError, OSError) as error:
        ctx.fail(run, step, "checks_unavailable", str(error))
        return
    attempt.refs_before, attempt.configuration_before = refs, configuration
    attempt.ignore_rules_before = rules
    attempt.busy_tasks_before = ctx.busy_tasks(db, task)
    attempt.verification = {**verifying.lasting(attempt), "began": began}
    attempt.state, attempt.reason = "running", None
    attempt.limits = {**attempt.limits, **limits}
    db.add(attempt)
    verifying.start(ctx, run, step, attempt, definition)


def record(before: Attempt, definition: dict[str, Any]) -> dict[str, Any]:
    """What the round's Attempt records of itself: its number and the rounds there are."""
    verify = files.verify_of(definition)
    assert verify is not None
    return {"number": spent(before) + 1, "rounds": verify.rounds}


def spent(attempt: Attempt) -> int:
    """How many rounds there were up to and including this Attempt, since the step's work or
    the last Retry.
    """
    if (attempt.verification or {}).get("retried"):
        return 0
    return (attempt.verify_round or {}).get("number", 0)


def prompt(
    db: Session, run: Run, step: Step, before: Attempt, categories: Collection[str] | None = None
) -> str:
    """What the round's Agent is told about the Attempt `before` it, whose verifying failed.
    `categories` is the step's `notes`, as for its own prompt.
    """
    directory = Path(before.directory)
    outcome = records.read_json(directory, verifying.OUTCOME_FILE) or {}
    # The cap is on what the failed commands printed: what the passing ones did takes none of it.
    failed = verifying.capped(
        [c for c in outcome.get("commands", []) if c["exit_code"] != 0],
    )
    commands = "\n".join(_command(c) for c in failed)
    uncommitted = (before.verification or {}).get("uncommitted") or []
    if uncommitted:
        listed = "".join(f"- {name}\n" for name in uncommitted[:LISTED_FILES])
        more = len(uncommitted) - LISTED_FILES
        listed += f"- and {more} more\n" if more > 0 else ""
        commands += (
            "\nThese files are uncommitted or untracked, which fails too. Commit them, or remove "
            f"the ones that don't belong:\n\n{listed}"
        )
    return f"""\
The work on a Task is done, but cdeck's check of it failed. Fix what failed.

## The Task

{task_text.held(db, run, categories)}

## The last summary

{_summary(step, before) or "None was given."}

## What failed

{commands}
{rendering.said_text(your_words(db, run, step))}
## Rules

- Fix only what failed. Do not redo or extend the work.
- Commit your fixes. Leave no uncommitted or stray file.
- Never change the Verify commands' configuration to make them pass: not lint or format config, \
not scripts, not the commands themselves.
- Do not push, and do not make, move or switch branches.
- Do not ask questions: nobody can answer them.

Give back `outcome`: `{FIXED}` where you committed a fix, else `{CANNOT_FIX}`; `summary`: what \
was wrong and what you changed, or why you can't fix it; and `questions`: leave it empty.
"""


def _command(command: dict[str, Any]) -> str:
    code = command["exit_code"]
    ended = "timed out" if command["timed_out"] else "none" if code is None else str(code)
    text = f"Command: `{command['run']}`\nDirectory: `{command['dir']}`\nExit code: {ended}\n"
    if not (output := command["output"].rstrip("\n")):
        return text
    fence = "```"
    while fence in output:
        fence += "`"
    return f"{text}The end of its output:\n{fence}\n{output}\n{fence}\n"


def _summary(step: Step, before: Attempt) -> str:
    """The previous round's summary, or the work Attempt's: its output's `summary`, else what its
    Agent said last.
    """
    if before.verify_round is not None:
        return before.verify_round.get("summary", "")
    said = (step.output or {}).get("summary")
    if isinstance(said, str) and said.strip():
        return said.strip()
    outcome = records.read_json(Path(before.directory), "outcome.json") or {}
    return str((outcome.get("facts") or {}).get("final_text") or "").strip()


def take(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
    definition: dict[str, Any],
) -> Progress:
    """The round's Attempt ended with this `output`, which is not the step's: verify again (the
    step goes on `Running`), or fail it where the Agent could not fix it. `found` is what the
    checks after the step found, if they were made.
    """
    assert attempt.verify_round is not None
    summary = output["summary"].strip()
    attempt.verify_round = {**attempt.verify_round, "summary": summary}
    note = found.note() if found else ""
    code = found.reason() if found is not None else None
    if code is not None and code != "refs_changed":
        attempt.state, attempt.reason = "failed", code
        return Failed(code, note or None)
    questions = output["questions"].strip()
    if output["outcome"] != FIXED or questions:
        attempt.state, attempt.reason = "failed", "verify_failed"
        before = _before(db, step, attempt)
        assert before is not None
        message = verifying.problem_of(before.verification or {})
        if questions:
            message += f"\n\nThe Agent asked, though it may not: {questions}"
        elif summary:
            message += f"\n\nThe Agent could not fix it: {summary}"
        return Failed("verify_failed", " ".join(p for p in (message, note) if p))
    if code is not None:
        # Failed only because other branches or tags changed: Accept takes the round's commit as
        # it is and verifies again (ADR-0048).
        attempt.state, attempt.reason = "failed", code
        return Failed(code, note or None)
    verifying.start(ctx, run, step, attempt, definition)
    return Running()
