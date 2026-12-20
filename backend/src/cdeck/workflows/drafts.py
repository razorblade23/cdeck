"""Workflow Drafts (ADR-0060): the text of a new Workflow file, or of a changed one, that an Agent
or you submit to look over. A Draft is a row in the database and never a file in the Workflows
directory, so nothing lists it as a Workflow, runs it, Triggers it or offers it for Dispatch.
"""

from datetime import datetime

import yaml
from sqlalchemy import Index
from sqlmodel import Field, Session, SQLModel, col, delete, select

from cdeck.board.models import utcnow
from cdeck.workflows import files
from cdeck.workflows.trigger_switch import value_node


class WorkflowDraft(SQLModel, table=True):
    """The Draft of one file, the latest: a new one for the same file id replaces it."""

    __table_args__ = (Index("ix_workflowdraft_file_id", "file_id", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    file_id: str
    is_new: bool  # a file that was not there when it was written
    text: str  # the whole text, with `\n` newlines
    version: str | None  # of the file it was written against; None for a new file
    # The Task whose Session wrote it (a Session is named by its Task's number, ADR-0036); None for
    # a Draft that you submit.
    task_id: int | None = Field(default=None, index=True)
    reason: str
    created_at: datetime = Field(default_factory=utcnow)


def store(
    db: Session,
    *,
    file_id: str,
    is_new: bool,
    text: str,
    version: str | None,
    task_id: int | None,
    reason: str,
) -> WorkflowDraft:
    """Keep this as the Draft of the file, replacing the one it had, and commit."""
    db.exec(delete(WorkflowDraft).where(col(WorkflowDraft.file_id) == file_id))  # type: ignore[call-overload]
    draft = WorkflowDraft(
        file_id=file_id,
        is_new=is_new,
        text=text,
        version=version,
        task_id=task_id,
        reason=reason,
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def get(db: Session, file_id: str) -> WorkflowDraft | None:
    return db.exec(select(WorkflowDraft).where(col(WorkflowDraft.file_id) == file_id)).first()


def all_newest_first(db: Session) -> list[WorkflowDraft]:
    return list(
        db.exec(
            select(WorkflowDraft).order_by(
                col(WorkflowDraft.created_at).desc(), col(WorkflowDraft.id).desc()
            )
        )
    )


def forget_task(db: Session, task_id: int) -> None:
    """Drop the Drafts this Task wrote, which is being deleted, without committing."""
    db.exec(delete(WorkflowDraft).where(col(WorkflowDraft.task_id) == task_id))  # type: ignore[call-overload]


def with_default_project(text: str, project_name: str) -> str:
    """The text of a new file, with `projects:` naming the Project where it names none, empty or
    missing, and changed in no other way. Text that can't be read, or whose `projects:` can't be
    changed by a splice, is given back as it is, for the check to judge.
    """
    document, problem = files.load(text)
    if problem is not None or not isinstance(document, dict):
        return text
    if document.get("projects") not in (None, []):
        return text
    written = yaml.safe_dump(
        [project_name], default_flow_style=True, allow_unicode=True, width=float("inf")
    ).strip()
    if "projects" not in document:
        return text if text.startswith(("---", "%")) else f"projects: {written}\n{text}"
    try:
        root = files.compose(text)
    except yaml.YAMLError:
        return text
    if not isinstance(root, yaml.MappingNode):
        return text
    keys = [key for key, _ in root.value if key.value == "projects"]
    node = value_node(root, "projects")
    if len(keys) != 1 or node is None:
        return text
    if isinstance(node, yaml.ScalarNode) and node.value == "" and not node.style:
        # An empty value has no text of its own, so it goes just after the key's colon.
        at = keys[0].end_mark.index
        if text[at : at + 1] != ":":
            return text
        return f"{text[: at + 1]} {written}{text[at + 1 :]}"
    start, end = node.start_mark.index, node.end_mark.index
    if not isinstance(node, yaml.SequenceNode) or text[start] != "[":
        return text  # a block sequence has no items here, so this is something else
    return text[:start] + written + text[end:]
