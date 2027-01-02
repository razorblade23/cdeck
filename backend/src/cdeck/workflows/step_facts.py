"""What a Step, a Task and a Run's Workflow say about whether a Retry may carry on: the lowest
module under `runs`, and `retry_plan`, so that none imports another for them.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task
from cdeck.workflows.models import MERGE_STEP_TYPE, RESOLVE_STEP_TYPE, Run, Step
from cdeck.workflows.run_lookup import SUGGESTION_GATE_KEY, TRACK_GATE_KEY, definition_of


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


def resolves(run: Run, step: Step) -> bool:
    """Whether the Step is one whose Conflicts an Agent may resolve, and whose limits a Retry
    takes: a Combine or Merge step with `resolve`, a blockers step or the step you asked to
    resolve one.
    """
    if step.type in ("blockers", RESOLVE_STEP_TYPE):
        return True
    return step.type in ("combine", MERGE_STEP_TYPE) and "resolve" in definition_of(run, step.key)


def is_track_gate(step: Step) -> bool:
    """Whether the Step is the Gate cdeck added for a Track change, which a Retry refuses."""
    return step.key == TRACK_GATE_KEY


def is_suggestion_gate(step: Step) -> bool:
    """Whether the Step is the Gate cdeck added for a Close suggestion, which a Retry refuses."""
    return step.key == SUGGESTION_GATE_KEY


def merge_made(step: Step) -> bool:
    """Whether a Merge step has GitHub's merge recorded, so a Retry would merge a merged Pull
    request again.
    """
    return step.type == MERGE_STEP_TYPE and bool(
        step.finish_owed or "merge_commit" in (step.output or {})
    )


def is_superseded(db: Session, run: Run) -> bool:
    """Whether the Task has a later Run than this one (Run ids rise as Runs are begun)."""
    later = select(Run.id).where(Run.task_id == run.task_id, col(Run.id) > run.id)
    return db.exec(later).first() is not None
