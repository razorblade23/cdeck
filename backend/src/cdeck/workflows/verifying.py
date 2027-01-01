"""Verify commands (ADR-0052): what runs after an Attempt of an Agent step with `verify:` whose
result would let the Run go on. The Attempt stays Running meanwhile, so it keeps its place under
the step limit and its Task's Worktree, and Cancel stops the commands as it stops an Agent.
"""

from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task, utcnow
from cdeck.board.task_lookup import get_task
from cdeck.git import GitError
from cdeck.workflows import describing, files, records
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, AttemptToStart, RunContext
from cdeck.workflows.run_lookup import attempt_definition
from cdeck.workflows.step_kinds import kind_for

REQUEST_FILE = "verify-request.json"
OUTCOME_FILE = "verify-outcome.json"
STOP_FILE = "verify-cancel"  # cdeck's own: end the commands, which are to start again
MINUTE_SECONDS = 60.0
OUTPUT_LIMIT = 20 * 1024  # of all the commands' output that an Attempt keeps, in bytes
LISTED_FILES = 20  # how many uncommitted files the failure message names

_START_AGAIN: dict[str, Any] = {"start_again": True}

# What of an Attempt's verifying lasts from one go to the next on the same Attempt (ADR-0053):
# `retried`, that a Retry began this go, so every round is to be had, and `began`, where the
# Task's branch was as a round's Attempt began, which an Accept's fresh snapshot no longer says.
_LASTING = ("retried", "began")


def lasting(attempt: Attempt) -> dict[str, Any]:
    return {k: v for k, v in (attempt.verification or {}).items() if k in _LASTING}


def began_at(attempt: Attempt, task: Task) -> str | None:
    """Where the Task's branch was as this Attempt's work began."""
    return describing.branch_before(attempt, task.worktree_branch)


def is_verifying(attempt: Attempt) -> bool:
    return attempt.state == "running" and attempt.verification is not None


def start(
    ctx: AgentSteps, run: Run, step: Step, attempt: Attempt, definition: dict[str, Any]
) -> None:
    """Have the supervisor run the Verify commands of the Attempt, from the first one."""
    verify = files.verify_of(definition)
    assert verify is not None
    directory = Path(attempt.directory)
    given = records.read_json(directory, "request.json") or {}
    request = {
        "directory": given.get("directory"),
        "grants": given.get("grants"),
        "task_files": given.get("task_files"),
        "commands": [{"run": c.run, "dir": c.dir} for c in verify.commands],
        "seconds": verify.minutes * MINUTE_SECONDS,
    }
    if "memory_limit" in given:  # the Attempt's own; an earlier cdeck's request names none
        request["memory_limit"] = given["memory_limit"]
    attempt.verification = {**lasting(attempt), "by": ctx.instance}
    attempt.activity_line = attempt.activity_at = None
    try:
        for name in (OUTCOME_FILE, STOP_FILE, records.VERIFY_CLOSED_FILE):
            (directory / name).unlink(missing_ok=True)
        records.write_json(directory, REQUEST_FILE, request)
        adapter = ctx.adapter_module_path(attempt.agent)
        attempt.supervisor_pid = records.start_supervisor(directory, adapter, verify=True)
    except OSError as error:
        _unavailable(ctx, run, step, attempt, str(error))


def look(ctx: AgentSteps, attempt: Attempt) -> dict[str, Any] | None:
    """What to apply of the Attempt's verifying, or None while there is nothing to do. Commands
    that another cdeck started and that had not finished are stopped, then started again.
    """
    directory = Path(attempt.directory)
    ours = (attempt.verification or {}).get("by") == ctx.instance
    outcome = records.read_json(directory, OUTCOME_FILE)
    if outcome is None and records.supervisor_alive(attempt.supervisor_pid, directory):
        if not ours:
            (directory / STOP_FILE).touch()
        return None
    outcome = outcome or records.read_json(directory, OUTCOME_FILE)
    if outcome is None:
        records.clean_up_after_supervisor(directory)
        if message := records.out_of_memory(directory, verify=True):
            return {"out_of_memory": message}  # not to be started again, to run out again
        if not ours:
            return _START_AGAIN
        return {"unavailable": "The commands were interrupted."}
    if "out_of_memory" in outcome:
        records.clean_up_after_supervisor(directory)
    return _START_AGAIN if outcome.get("stopped") else outcome


def apply(
    ctx: AgentSteps, db: Session, run: Run, attempt: Attempt, outcome: dict[str, Any]
) -> None:
    """Record what came of the Verify commands, and carry the Run on or fail the step."""

    step = db.get(Step, attempt.step_id)
    assert step is not None
    if outcome is _START_AGAIN:
        start(ctx, run, step, attempt, attempt_definition(run, step))
        return
    if outcome.get("cancelled"):  # Cancel ends the Attempt itself, before this could be looked at
        return
    attempt.finished_at = utcnow()
    if attempt.head_before is not None:  # the commands may commit
        attempt.head_after = ctx.branch_head(db, run)
    if "out_of_memory" in outcome:  # no Verify round, which would only run out again
        attempt.verification = None
        attempt.state, attempt.reason = "failed", "out_of_memory"
        ctx.fail(run, step, "out_of_memory", outcome["out_of_memory"])
        return
    if "commands" not in outcome:
        _unavailable(ctx, run, step, attempt, outcome.get("unavailable"))
        return
    request = records.read_json(Path(attempt.directory), REQUEST_FILE) or {}
    try:
        uncommitted = ctx.git.uncommitted_files(request["directory"])
    except GitError as error:
        attempt.verification = None
        attempt.state, attempt.reason = "failed", "checks_unavailable"
        ctx.fail(run, step, "checks_unavailable", str(error))
        return
    commands = capped(outcome["commands"])
    failed = [c for c in commands if c["exit_code"] != 0]
    passed = not failed and not uncommitted
    attempt.verification = {
        **lasting(attempt),
        "passed": passed,
        "commands": commands,
        "uncommitted": uncommitted,
    }
    # The commands ran code the Agent may have changed: what was checked is checked again.
    found = ctx.findings(db, run, step, attempt)
    code = found.reason() if found else None
    if not passed:
        if found is not None and code is not None:
            step.ref_changes = list(found.refs) or None
        attempt.state, attempt.reason = "failed", "verify_failed"
        if code is None and _round_follows(ctx, db, run, step, attempt):
            kind_for(step.type).verify_round_launched(ctx, step)
            return
        note = found.note() if found else None
        message = " ".join(part for part in (_problem(failed, uncommitted), note) if part)
        ctx.fail(run, step, *kind_for(step.type).verify_failure(ctx, step, message))
        return
    if found is not None and code is not None:
        step.ref_changes = list(found.refs) or None
        attempt.state, attempt.reason = "failed", code
        if code == "refs_changed":
            kind_for(step.type).keep_for_accept(ctx, db, run, step, attempt, found.note())
        ctx.fail(run, step, code, found.note())
        return
    attempt.state, attempt.reason = "succeeded", None
    progress = kind_for(step.type).verified(ctx, db, run, step, attempt)
    ctx.settle(db, run, step, progress, continuing=True)


def _round_follows(ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt) -> bool:
    """Start the next Verify round, or have it wait its turn, unless the rounds are spent or the
    round that was just verified left the branch where it was (ADR-0053).
    """
    from cdeck.workflows import verify_rounds  # here: it imports this module

    definition = attempt_definition(run, step)
    verify = files.verify_of(definition)
    assert verify is not None
    if verify_rounds.spent(attempt) >= verify.rounds:
        return False
    task = get_task(db, run.task_id)
    verification = attempt.verification or {}
    if (
        attempt.verify_round is not None
        and not verification.get("retried")
        and ctx.branch_head(db, run) == began_at(attempt, task)
    ):
        return False
    assert attempt.verification is not None
    attempt.verification = {**attempt.verification, "next_round": True}
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    number = attempt.number + 1
    ctx.launch(
        AttemptToStart(db, run, task, step, definition, steps, number, dict(attempt.limits or {}))
    )
    return True


def problem_of(verification: dict[str, Any]) -> str:
    """What failed, in words for the user, of an Attempt's recorded verifying."""
    failed = [c for c in verification.get("commands", []) if c["exit_code"] != 0]
    return _problem(failed, verification.get("uncommitted") or [])


def _unavailable(ctx: RunContext, run: Run, step: Step, attempt: Attempt, why: str | None) -> None:
    attempt.verification = None
    attempt.state, attempt.reason = "failed", "verify_unavailable"
    attempt.finished_at = utcnow()
    ctx.fail(run, step, "verify_unavailable", why)


def capped(commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The commands with the end of each one's output, as far as `OUTPUT_LIMIT` goes, filled in
    the commands' order.
    """
    left, capped = OUTPUT_LIMIT, []
    for command in commands:
        output = command["output"].encode()
        kept = output[-left:] if left else b""
        left -= len(kept)
        capped.append({**command, "output": kept.decode("utf-8", errors="ignore")})
    return capped


def _problem(failed: list[dict[str, Any]], uncommitted: list[str]) -> str:
    said = []
    if failed:
        named = ", ".join(
            f"`{c['run']}`" + (" (timed out)" if c["timed_out"] else "") for c in failed
        )
        said.append(f"Failed: {named}.")
    if uncommitted:
        listed = ", ".join(uncommitted[:LISTED_FILES])
        more = len(uncommitted) - LISTED_FILES
        listed += f" and {more} more" if more > 0 else ""
        said.append(f"Failed: uncommitted files. Commit or remove these files: {listed}.")
    return " ".join(said)
