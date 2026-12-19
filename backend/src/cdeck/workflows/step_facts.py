"""What a Step, a Task and a Run's Workflow say about whether a Retry may carry on: the lowest
module under `runs`, `retry_plan` and `parent_retry`, so that none imports another for them.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.workflows import (
    blockers_steps,
    combine_steps,
    files,
    merge_fixes,
    resolving,
)
from cdeck.workflows.models import Attempt, Run, Step


def _agent_of_step(run: Run, definition: dict[str, Any]) -> str:
    """The key of the Agent a step of the Run is run by: only an Agent step may name one."""
    if definition["type"] != "agent":
        return files.CLAUDE_CODE
    return files.agent_of(run.workflow, definition)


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


def last_attempt(db: Session, step_id: int) -> Attempt | None:
    """The newest Attempt of a Step, or None where it has had none."""
    query = select(Attempt).where(Attempt.step_id == step_id).order_by(col(Attempt.number).desc())
    return db.exec(query).first()


# The key of the Gate cdeck adds to a Run whose Track change needs the user's go. A file's Step
# can't have a colon in its id, so no file's Step has this key.
TRACK_GATE_KEY = "cdeck:track"


def _definition(run: Run, key: str) -> dict[str, Any]:
    """The Step of the Run's copy of the Workflow with this id."""
    return next(step for step in files.walk(run.workflow["steps"]) if step["id"] == key)


def _resolves(run: Run, step: Step) -> bool:
    """Whether the Step is a Combine step whose Conflicts an Agent may resolve."""
    if step.type == "blockers":
        return True
    return step.type == "combine" and "resolve" in _definition(run, step.key)


def _attempt_definition(run: Run, step: Step) -> dict[str, Any]:
    """The Step as its Attempts are carried out: its definition in the Run's copy of the Workflow,
    or for a Combine step the Agent step its `resolve` stands for (ADR-0038), and for a Merge step
    the one its `fix_checks` stands for (ADR-0048).
    """
    if step.type == "blockers":  # the Agent that resolves the Conflicts of a Child Run's blockers
        return blockers_steps.agent_definition(run)
    definition = _definition(run, step.key)
    if step.type == "merge":  # the Attempts of a round of fixing failed checks (ADR-0048)
        return merge_fixes.agent_definition(definition)
    return (
        resolving.agent_definition(definition)
        if combine_steps.is_resolving_combine(step)
        else definition
    )


def is_track_gate(step: Step) -> bool:
    """Whether the Step is the Gate cdeck added for a Track change, which a Retry refuses."""
    return step.key == TRACK_GATE_KEY


def merge_made(step: Step) -> bool:
    """Whether a Merge step has GitHub's merge recorded, so a Retry would merge a merged Pull
    request again.
    """
    return step.type == "merge" and bool(step.finish_owed or "merge_commit" in (step.output or {}))


def is_superseded(db: Session, run: Run) -> bool:
    """Whether the Task has a later Run than this one (Run ids rise as Runs are begun)."""
    later = select(Run.id).where(Run.task_id == run.task_id, col(Run.id) > run.id)
    return db.exec(later).first() is not None
