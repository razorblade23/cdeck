"""What a Task's Pull request is described with where the user writes nothing else: what the Merge
dialog is filled with and what a Merge step opens one with.
"""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.board import task_numbers
from cdeck.board.models import Task
from cdeck.workflows import describing
from cdeck.workflows.combining import completed_combine, entries, entry_text
from cdeck.workflows.models import Attempt, Run, Step


def default_body(db: Session, task: Task) -> str:
    """`Closes #N` for a Linked Task, and for a Parent Task whose latest Run has a Completed
    Combine step (ADR-0029) for the combined Child Tasks' Issues too. Then the description a step
    of the Task's Runs wrote, if it still counts, and nothing else. Without one: the combined Child
    Tasks, those left out under "Not included", the Conflicts an Agent resolved with their files
    (ADR-0038), and the `summary` of each Agent step that changed the branch.
    """
    combine = task_numbers.numbered(db, completed_combine(db, task.id))  # an older one has none
    closes = [task.issue_number] if task.issue_number is not None else []
    combined = left_out = resolved = []
    if combine is not None:
        combined = entries(combine.get("combined"))
        left_out = entries(combine.get("left_out"))
        resolved = entries(combine.get("resolved"))
        closes += [e["issue_number"] for e in combined if isinstance(e.get("issue_number"), int)]
    parts = []
    if closes:
        parts.append("\n".join(f"Closes #{number}" for number in closes))
    steps = _steps_of(db, task)
    if (written := _written(steps)) is not None:
        parts.append(written)
        return "\n\n".join(parts)
    if combined:
        parts.append(_titles("Combined Child Tasks", combined))
    if left_out:
        parts.append(_titles("Not included", left_out))
    if resolved:
        parts.append("\n".join(["Conflicts resolved by an Agent:", *map(_resolution, resolved)]))
    parts += _summaries(steps)
    return "\n\n".join(parts)


@dataclass(frozen=True)
class _Done:
    step: Step
    changed: bool | None  # the branch, as `describing.changed_branch` says


def _steps_of(db: Session, task: Task) -> list[_Done]:
    """The Steps of the Task's own Runs, not of Child Runs, in Step id order."""
    rows = db.exec(
        select(Step, Run)
        .join(Run, col(Run.id) == Step.run_id)
        .where(Run.task_id == task.id)
        .order_by(col(Step.id))
    ).all()
    attempts: dict[int, list[Attempt]] = {}
    query = (
        select(Attempt)
        .where(col(Attempt.step_id).in_([step.id for step, _ in rows]))
        .order_by(col(Attempt.number))
    )
    for attempt in db.exec(query):
        attempts.setdefault(attempt.step_id, []).append(attempt)
    return [
        _Done(
            step,
            describing.changed_branch(step, run, attempts.get(step.id, []), task.worktree_branch),
        )
        for step, run in rows
    ]


def _written(steps: list[_Done]) -> str | None:
    """The description of the latest description step that succeeded, unless a later Step changed
    the branch, or may have.
    """
    for done in reversed(steps):
        field = describing.body_field(done.step)
        if field is not None and done.step.state == "succeeded":
            return _text(done.step, field)
        if done.changed is not False:
            return None
    return None


def _summaries(steps: list[_Done]) -> list[str]:
    """The `summary` of each ended Agent step that changed the branch. Where that can't be told,
    only of one that succeeded: a suite that failed must not have its report taken for one.
    """
    return [
        summary
        for done in steps
        if done.step.type == "agent"
        and done.step.finished_at is not None
        and (done.changed or (done.changed is None and done.step.state == "succeeded"))
        and (summary := _text(done.step, "summary")) is not None
    ]


def _text(step: Step, field: str) -> str | None:
    """The field of the Step's output, stripped, if it is text that says something."""
    value = step.output.get(field) if isinstance(step.output, dict) else None
    return value.strip() or None if isinstance(value, str) else None


def _titles(heading: str, listed: list[dict]) -> str:
    return "\n".join([f"{heading}:", *(f"- {text}" for e in listed if (text := entry_text(e)))])


def _resolution(entry: dict) -> str:
    """One Conflict. The names are written as code, so that GitHub links or mentions none."""
    others = entry.get("other_files")
    return f"- `{entry['child_branch']}` onto `{entry['branch']}`: {_as_code(entry['files'])}" + (
        f"; also changed {_as_code(others)}" if others else ""
    )


def _as_code(names: list[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)
