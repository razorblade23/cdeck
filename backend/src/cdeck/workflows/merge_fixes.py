"""A Merge step that fixes the checks that failed (ADR-0048): an Agent Attempt on the Task's branch
in the Task's own Worktree, whose commit the step pushes and whose checks it then waits for, as
for the commit it first pushed.

`merge_steps` decides what a look at the checks comes to; where that is `Fix`, this module carries
the round on. The step's state between looks is in its output: `fixes` (a round that pushed a
commit has an entry) and, while a round is under way, `fixing` (the failing checks, the commit they
failed on, whether its Attempt is yet to start, and the commit the Attempt left). The commit the
checks are awaited on is the output's `head`, and when the wait began is the step's
`checks_wait_started_at`, as for any wait. Free functions that take the `Runs` instance, as in
`combine_steps`, whose way of starting an Attempt of a step that is no Agent step is followed.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import GitError
from cdeck.github import FailedCheck
from cdeck.workflows import admission, combine_steps
from cdeck.workflows.merge_steps import failed_checks_message
from cdeck.workflows.models import Attempt, Run, Step

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs

# How many times at most an Agent is asked, where `fix_checks` says no `rounds`.
DEFAULT_ROUNDS = 2

FIXED, CANNOT_FIX, ASKING = "fixed", "cannot_fix", "asking"

# What the Agent gives back. Every field is required and no other allowed, which Codex insists on.
OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "summary", "reason", "questions"],
    "properties": {
        "outcome": {"type": "string", "enum": [FIXED, CANNOT_FIX, ASKING]},
        "summary": {
            "type": "string",
            "description": "What was wrong and what you changed to fix it. Empty if you could not.",
        },
        "reason": {
            "type": "string",
            "description": "Why the failed checks can't be fixed. Empty otherwise.",
        },
        "questions": {
            "type": "string",
            "description": "Leave empty: nobody can answer questions here.",
        },
    },
}


def rounds_of(definition: dict[str, Any]) -> int | None:
    """The most rounds the Merge step's `fix_checks` allows, None for a step without the block."""
    settings = definition.get("fix_checks")
    if settings is None:
        return None
    return settings.get("rounds", DEFAULT_ROUNDS)


def agent_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """The Merge step as its Attempts are carried out: an Agent step that changes files, with the
    settings of its `fix_checks` (but for `rounds`) and cdeck's own output schema. cdeck writes
    the prompt of each.
    """
    settings = {k: v for k, v in definition["fix_checks"].items() if k != "rounds"}
    return {
        **settings,
        "id": definition["id"],
        "type": "agent",
        "changes_files": True,
        "output": OUTPUT,
    }


def fixing_of(step: Step) -> dict[str, Any] | None:
    """The round under way, if the step has one."""
    found = (step.output or {}).get("fixing")
    return found if isinstance(found, dict) else None


def awaits_attempt(step: Step) -> bool:
    """Whether the step has a round whose Attempt is yet to start, or runs, or has not left its
    commit to be pushed: a look at the step is `carry_on`'s.
    """
    fixing = fixing_of(step)
    return fixing is not None and fixing.get("commit") is None


def starts_attempt(step: Step) -> bool:
    """Whether the step waits to start its round's Attempt."""
    fixing = fixing_of(step)
    return fixing is not None and bool(fixing.get("waits"))


def _checks_of(fixing: dict[str, Any]) -> tuple[FailedCheck, ...]:
    return tuple(FailedCheck(c["name"], c.get("url"), c.get("step")) for c in fixing["checks"])


def prompt(worktree: str, branch: str, checks: Sequence[FailedCheck]) -> str:
    """What the Agent is told: the failing checks, each with its name, its failing step and its
    page, and what to do about them. There is no `prompt` key for the user to write.
    """
    listed = "\n".join(_line(check) for check in checks)
    return f"""\
The checks of a Pull request failed. Fix them.

The branch `{branch}` is checked out at {worktree}, which is your working directory. These checks \
failed on its latest commit, each with the step that failed and its page on GitHub where they have \
them:

{listed}
{_log_excerpts(checks)}
Rules:

- Run the repository's own checks locally, the ones the failed checks stand for, to see the \
failures yourself and to see that they are gone before you finish.
- Change only what the failures need. Commit your fix on `{branch}`, with the message of a normal \
commit. Leave no uncommitted or stray file: every file that git does not ignore is committed.
- Do not push, and do not make, move or switch branches.
- Do not ask questions: nobody can answer them. If you can't fix the failures, say so and why, and \
leave nothing committed.

Give back:

- `outcome`: `{FIXED}` where you committed a fix, else `{CANNOT_FIX}`.
- `summary`: what was wrong and what you changed to fix it. The user reads this. Empty if you \
could not fix it.
- `reason`: why the failures can't be fixed. Empty otherwise.
- `questions`: leave it empty.
"""


def _line(check: FailedCheck) -> str:
    line = f"- {check.name}"
    if check.step:
        line += f" (failing step: {check.step})"
    if check.url:
        line += f": {check.url}"
    return line


def _log_excerpts(checks: Sequence[FailedCheck]) -> str:
    """The place for the log of each failing check, which a later Task fills: nothing yet."""
    return ""


def carry_on(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Start the Attempt of the round under way, or have the step wait for a place for it, as it
    waits for the cap and the Plan limits like any Agent Attempt. Nothing is done while its
    Attempt runs: that is looked at, and `take_fix` is what it comes to. Whether anything changed.
    """
    from cdeck.workflows.runs import _agent_of_step, _definition, last_attempt

    fixing = fixing_of(step)
    assert fixing is not None and step.id is not None and run.id is not None
    lock_out_other_changes(db)
    runs._forget_what_is_due()
    db.refresh(run)
    db.refresh(step)
    if run.state not in ("queued", "running") or step.state != "running":
        db.rollback()
        return False
    fixing = fixing_of(step)
    if fixing is None or not fixing.get("waits"):
        db.rollback()
        return False
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    if not project.parallel_sessions or task.worktree_path is None or task.worktree_branch is None:
        runs._fail_step(
            run, step, "worktree_failed", "The Task has no Worktree to fix the checks in."
        )
        db.commit()
        return True
    agent = agent_definition(_definition(run, step.key))
    waiting = admission.waits_for(runs, db, run, task, agent)
    if waiting is not None:
        return combine_steps.queue(db, run, step, waiting)
    if _agent_of_step(run, agent) not in runs._adapters:
        runs._fail_step(
            run,
            step,
            "agent_not_available",
            f"There is no step adapter for {_agent_of_step(run, agent)}.",
        )
        db.commit()
        return True
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    last = last_attempt(db, step.id)
    number = (last.number if last else 0) + 1
    checks = _checks_of(fixing)
    step.output = {**(step.output or {}), "fixing": {**fixing, "waits": False, "attempt": number}}
    runs._start_attempt(
        db,
        run,
        task,
        step,
        agent,
        steps,
        number,
        step.waiting_limits or {},
        merging={"fix": {"round": len(_fixes(step)) + 1, "checks": fixing["checks"]}},
        prompt=prompt(task.worktree_path, task.worktree_branch, checks),
    )
    db.commit()
    runs._do_what_is_due()
    return True


def _fixes(step: Step) -> list[dict[str, Any]]:
    return list((step.output or {}).get("fixes") or [])


def take_fix(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
) -> None:
    """The round's Attempt ended with this `output`. If it left a new commit on the branch, the
    round counts: its `fixes` entry is made and the commit is left to be pushed at the next look.
    Otherwise the step Fails with the failed checks, with no further round. `found` is what the
    checks after the step found, if they were made.
    """
    fixing = fixing_of(step)
    assert fixing is not None
    checks = _checks_of(fixing)
    if found is not None and (code := found.reason()) is not None:
        attempt.state, attempt.reason = "failed", code
        runs._fail_step(run, step, code, found.note() or None)
        return
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    try:
        refs = runs._git.refs(project.working_dir)
    except GitError as error:
        attempt.state, attempt.reason = "failed", "worktree_failed"
        runs._fail_step(run, step, "worktree_failed", str(error))
        return
    commit = refs.get(f"refs/heads/{task.worktree_branch}")
    if (broken := _broken_rule(runs, task, fixing, commit)) is not None:
        attempt.state, attempt.reason = "failed", broken[0]
        runs._fail_step(run, step, *broken)
        return
    questions = output["questions"].strip()
    if output["outcome"] != FIXED or questions or commit is None or commit == fixing["from"]:
        attempt.state, attempt.reason = "failed", "merge_check_failed"
        message = failed_checks_message(checks)
        if output["outcome"] == ASKING or questions:
            message += f"\n\nThe Agent asked, though it may not: {questions or output['summary']}"
        elif output["outcome"] == CANNOT_FIX and (why := output["reason"].strip()):
            message += f"\n\nThe Agent could not fix them: {why}"
        said = output["summary"].strip()
        if said and (output["outcome"] != FIXED or questions) and said not in message:
            message += f"\n\nThe Agent said: {said}"
        runs._fail_step(run, step, "merge_check_failed", message)
        return
    attempt.state = "succeeded"
    entry = {
        "checks": fixing["checks"],
        "commit": commit,
        "summary": output["summary"].strip(),
    }
    step.output = {
        **(step.output or {}),
        "fixes": [*_fixes(step), entry],
        "fixing": {**fixing, "commit": commit},
    }


def _broken_rule(
    runs: "Runs", task: Any, fixing: dict[str, Any], commit: str | None
) -> tuple[str, str] | None:
    """The code and message of the safety rule the Attempt broke, if it did: it left the Worktree
    with work that is not committed, or its commit changes files under `.github/`, the codes of a
    Merge step that finds so when it looks at the branch. Nothing is pushed then.
    """
    assert task.worktree_path is not None
    if (unfinished := runs._git.unfinished_work(task.worktree_path)) is not None:
        return "merge_worktree_dirty", f"The Worktree of {task.worktree_branch}: {unfinished}"
    if commit is None or commit == fixing["from"]:
        return None
    try:
        changed = runs._git.changed_files(task.worktree_path, fixing["from"], commit)
    except GitError as error:
        return "worktree_failed", str(error)
    under = [p for p in changed if p == ".github" or p.startswith(".github/")]
    if under:
        return (
            "merge_github_changes",
            f"The fix changes files under .github/: {', '.join(under[:5])}",
        )
    return None
