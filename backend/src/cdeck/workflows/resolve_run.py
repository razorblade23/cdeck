"""Let an Agent resolve it (ADR-0068): the Run you ask for where Merge is refused for a Conflict
with the default branch, and what the Merge assessment says of it.

The Run's definition is supplied here in code, as that of Run children is: one Step of a kind of its
own (`resolve_step`), with the settings of the `resolve:` block of a Merge step that the Task's
latest Run with one holds, its Grants and Agent with it. Your press is the consent, so it works on a
branch made in a Session, but only with no live Session and a clean Worktree.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import merging, track_workflow
from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, MergeRefused
from cdeck.github import GitHub
from cdeck.session_host import SessionHost
from cdeck.workflows import branch_merging, files, occupancy, task_text
from cdeck.workflows.models import (
    MERGE_STEP_TYPE,
    RESOLVE_CONFLICT_WORKFLOW_ID,
    RESOLVE_STEP_TYPE,
    Attempt,
    Run,
    Step,
)
from cdeck.workflows.run_context import AgentSteps

WORKFLOW_NAME = "Resolve the Conflict"
STEP_ID = "cdeck:resolve"
# What a Run holds of its file that says how an Agent is run: who, and what it may reach.
_KEPT = ("agent", "grants", "mcp_servers")


@dataclass(frozen=True)
class Offer:
    """Whether the action is offered for a branch that conflicts, and why not where it isn't."""

    reason: str | None  # a code, None where it is offered
    message: str | None

    @property
    def offered(self) -> bool:
        return self.reason is None


_RUN_UNFINISHED = ("run_unfinished", "This Task already has an unfinished Run.")
_SWITCH_OFF = (
    "parallel_sessions_off",
    "An Agent works in the Task's Worktree, which needs Parallel Sessions: they are off in this "
    "Project.",
)


def offer(
    db: Session, git: Git, host: SessionHost, task_id: int, found: merging.Assessment
) -> Offer | None:
    """What the Merge dialog offers beside the Conflict of the assessed branch; None where the
    branch has none.
    """
    if not found.has("conflict"):
        return None
    refusal = _refusal(db, git, host, task_id, found)
    return Offer(*(refusal or (None, None)))


def _refusal(
    db: Session, git: Git, host: SessionHost, task_id: int, found: merging.Assessment
) -> tuple[str, str] | None:
    """Why no Agent may resolve the assessed branch's Conflict now, as a code and words."""
    of_task, switched_off = _board_refusals(db, task_id)
    db.commit()
    if of_task is not None:
        return of_task
    if (first := next((f for f in found.findings if f.code == "unavailable"), None)) is not None:
        return ("resolve_unavailable", first.message)
    conflict = next((f for f in found.findings if f.code == "conflict"), None)
    if conflict is None:
        unread = next((f for f in found.findings if f.code == "conflict_unchecked"), None)
        if unread is not None:
            return ("conflict_unchecked", unread.message)
        return ("no_conflict", "The branch does not conflict with the default branch.")
    if (base := next((f for f in found.findings if f.code == "wrong_base"), None)) is not None:
        return ("wrong_base", base.message)
    if protected := branch_merging.only_yours(list(conflict.files)):
        return ("conflict_only_yours", branch_merging.only_yours_message(protected))
    if switched_off is not None:
        return switched_off
    try:
        live = task_id in live_task_ids(host)
    except UpstreamFailure as error:
        return (error.reason, error.message)
    if live:
        return ("live_session", "A Session is live on this Task: end it first.")
    assert found.worktree is not None
    return _dirty(git, found.worktree)


def _board_refusals(
    db: Session, task_id: int
) -> tuple[tuple[str, str] | None, tuple[str, str] | None]:
    """What the board says against a Run that resolves, whatever git says: of the Task first; and,
    apart, of the Project's switch, which is told of only where there is a Conflict to resolve.
    """
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    of_task = None
    if task.column == "done":
        of_task = ("task_done", "No Run begins on a Task in Done.")
    elif task_id in occupancy.unfinished_task_ids(db):
        of_task = _RUN_UNFINISHED
    return of_task, None if project.parallel_sessions else _SWITCH_OFF


def _dirty(git: Git, worktree: str) -> tuple[str, str] | None:
    if (unfinished := git.unfinished_work(worktree)) is None:
        return None
    return (
        "worktree_dirty",
        f"The Worktree has unfinished work: {unfinished.rstrip('.')}. Commit or discard it first.",
    )


def tested(db: Session, git: Git, task_id: int, found: merging.Assessment) -> bool | None:
    """Whether the assessed head was tested, where the branch holds a Resolution the default branch
    lacks: the Verify commands passed on that very commit, or a GitHub check passed on it. None
    where it holds no such Resolution. Those of a Merge step count too, as one Skipped as untested
    leaves.
    """
    head, worktree, branch = found.head, found.worktree, found.branch
    if head is None or worktree is None or branch is None or found.merged is not None:
        return None
    rows = db.exec(
        select(Attempt, Step.type)
        .join(Step, col(Step.id) == col(Attempt.step_id))
        .join(Run, col(Run.id) == col(Step.run_id))
        .where(Run.task_id == task_id)
        .order_by(col(Attempt.id))
    ).all()
    made = branch_merging.resolution_commits(
        [a for a, step_type in rows if step_type in branch_merging.ROUNDS_STEP_TYPES]
    )
    passed = {
        a.verification.get("commit")
        for a, _ in rows
        if a.verification is not None and a.verification.get("passed")
    }
    db.commit()
    if not made:
        return None
    try:
        default = git.merge_target_commit(worktree, branch)
        if not git.commits_between(worktree, default, head).intersection(made):
            return None
    except (GitError, MergeRefused):
        pass  # it can't be told that the default branch holds them
    if head in passed:
        return True
    pull, checks = found.pull_request, found.checks
    return bool(
        pull is not None
        and pull.head_commit == head
        and checks is not None
        and checks.state == "passed"
    )


# --- the Run ---------------------------------------------------------------------------------


def _source(db: Session, task_id: int) -> tuple[Run, dict[str, Any]] | None:
    """The Task's latest Run whose Workflow has a Merge step with `resolve:`, and that block."""
    query = select(Run).where(Run.task_id == task_id).order_by(col(Run.id).desc())
    for run in db.exec(query):
        for step in files.walk(run.workflow["steps"]):
            if step["type"] == MERGE_STEP_TYPE and "resolve" in step:
                return run, step["resolve"]
    return None


def definition(source: tuple[Run, dict[str, Any]] | None) -> dict[str, Any]:
    """The Workflow the Run carries. Without a Run that has a `resolve:` block: every default, and
    no Verify commands.
    """
    held: dict[str, Any] = {}
    settings: dict[str, Any] = {}
    if source is not None:
        run, settings = source
        held = {key: run.workflow[key] for key in _KEPT if key in run.workflow}
    step = {"id": STEP_ID, "type": RESOLVE_STEP_TYPE, "resolve": settings}
    return {"name": WORKFLOW_NAME, **held, "steps": [step]}


def begin(
    ctx: AgentSteps,
    db: Session,
    git: Git,
    github: GitHub,
    host: SessionHost,
    task_id: int,
) -> int:
    """Begin the Run that has an Agent resolve the Task branch's Conflict with the default branch,
    and return its id. GitHub and git are asked first; what the board, the Sessions and the
    Worktree say is asked again with other changes locked out, as the Run is made.

    Raises RuleViolation for what stops it: `task_done`, `run_unfinished`, `resolve_unavailable`,
    `conflict_unchecked`, `no_conflict`, `wrong_base`, `conflict_only_yours`,
    `parallel_sessions_off`, `live_session`, `worktree_dirty` and `branch_moved`.
    """
    found = merging.assess(db, git, github, task_id, read_checks=False)
    if (refusal := _refusal(db, git, host, task_id, found)) is not None:
        raise RuleViolation(*refusal)
    task = get_task(db, task_id)
    text = task_text.read(db, github, task) if task.issue_number is not None else None

    lock_out_other_changes(db)
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    ensure_not_archived(project)
    of_task, switched_off = _board_refusals(db, task_id)
    if of_task is not None:
        raise RuleViolation(*of_task)
    if occupancy.has_stopping_step(db, task_id):
        raise RuleViolation(
            "resolve_unavailable",
            "A cancelled Agent step on this Task is still stopping: wait for it to stop.",
        )
    if switched_off is not None:
        raise RuleViolation(*switched_off)
    if task_id in live_task_ids(host):  # no Start comes between this and the Run
        raise RuleViolation("live_session", "A Session is live on this Task: end it first.")
    assert found.worktree is not None and found.branch is not None
    if (refusal := _dirty(git, found.worktree)) is not None:
        raise RuleViolation(*refusal)
    if (
        task.worktree_branch != found.branch
        or git.branch_head(found.worktree, found.branch) != found.head
    ):
        raise RuleViolation("branch_moved", "The branch moved meanwhile. Look at it again.")
    if (text is None) != (task.issue_number is None) or (
        text is not None and text.number != task.issue_number
    ):
        raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
    run = Run(
        task_id=task_id,
        workflow_id=RESOLVE_CONFLICT_WORKFLOW_ID,
        workflow_name=WORKFLOW_NAME,
        workflow=definition(_source(db, task_id)),
        **task_text.held_text(text or task_text.local_text(db, task)),
        **track_workflow.run_fields(task, project),
    )
    return ctx.begin_approved(db, run, task, dispatch=False)
