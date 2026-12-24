"""What a Combine step gave (ADR-0029), read from a Run, and how an entry of it is written."""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.workflows.models import Run, Step


def completed_combine(db: Session, task_id: int) -> dict[str, Any] | None:
    """The output of the Combine step of the Task's latest Run, if that step succeeded: its
    `combined`, `left_out` and `resolved` lists, `branch` and `tip`.
    """
    run_id = db.exec(
        select(Run.id).where(Run.task_id == task_id).order_by(col(Run.id).desc())
    ).first()
    if run_id is None:
        return None
    output = db.exec(
        select(Step.output).where(
            Step.run_id == run_id, Step.type == "combine", Step.state == "succeeded"
        )
    ).first()
    return output if isinstance(output, dict) else None


def entries(value: object) -> list[dict[str, Any]]:
    """The entries of a `combined`, `left_out` or `resolved` list."""
    return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def entry_text(entry: dict[str, Any]) -> str:
    """A Sub-issue's entry as `#<number> <title>`, a Child Task's as `T-<number> <title>`, the title
    alone where there is neither and nothing where there is no title either (a Child Run that is
    gone).
    """
    title = entry.get("title") or ""
    number = entry.get("issue_number")
    if number is not None:
        return f"#{number} {title}".rstrip()
    task_number = entry.get("task_number")
    if task_number is None or not title:
        return str(title)
    return f"T-{task_number} {title}".rstrip()


def resolved_text(entry: dict[str, Any]) -> str:
    """An entry of a `resolved` list: the Child Task that was merged, the files in Conflict and
    the others the Agent changed.
    """
    text = f"{entry_text(entry)}: {', '.join(entry['files'])}"
    others = entry.get("other_files")
    return f"{text}; also changed {', '.join(others)}" if others else text
