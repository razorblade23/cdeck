from functools import partial
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from cdeck.board import renumbering
from cdeck.db import database_file
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import SessionDep, SessionHostDep

router = APIRouter(prefix="/projects", tags=["projects"])


class RenumberMention(BaseModel):
    old: int
    new: int


class RenumberText(BaseModel):
    """A text whose mentions are rewritten, of the Task with this number before Renumber."""

    task_id: int
    task_number: int
    place: str  # "title", "text", "handoff_note" or "note"
    mentions: list[RenumberMention]


class RenumberChanges(BaseModel):
    task_count: int
    # The lowest and highest number before and after; all null without Tasks.
    old_first: int | None
    old_last: int | None
    new_first: int | None
    new_last: int | None
    mention_count: int
    texts: list[RenumberText]
    keeps_old_numbers: list[str]


class RenumberPreview(RenumberChanges):
    refusal_code: str | None  # why Renumber would be refused now; null if it would not be
    refusal_reason: str | None


class RenumberDone(RenumberChanges):
    backup_path: str  # of how the database was before; kept until you delete it


def _changes(plan: renumbering.Plan) -> dict[str, Any]:
    old = plan.old_numbers
    return {
        "task_count": len(plan.tasks),
        "old_first": min(old, default=None),
        "old_last": max(old, default=None),
        "new_first": 1 if old else None,
        "new_last": len(old) or None,
        "mention_count": sum(len(rewrite.mentions) for rewrite in plan.rewrites),
        "texts": [
            RenumberText(
                task_id=rewrite.task_id,
                task_number=rewrite.task_number,
                place=rewrite.place,
                mentions=[RenumberMention(old=m.old, new=m.new) for m in rewrite.mentions],
            )
            for rewrite in plan.rewrites
        ],
        "keeps_old_numbers": list(renumbering.KEEPS_OLD_NUMBERS),
    }


@router.get(
    "/{project_id}/renumber",
    response_model=RenumberPreview,
    dependencies=[user_only("renumber a Project")],
)
def preview_renumber(project_id: int, session: SessionDep, host: SessionHostDep):
    """What Renumber would change. Nothing is changed."""
    plan, refusal = renumbering.preview(session, host, project_id)
    return RenumberPreview(
        **_changes(plan),
        refusal_code=refusal.reason if refusal else None,
        refusal_reason=refusal.message if refusal else None,
    )


@router.post(
    "/{project_id}/renumber",
    response_model=RenumberDone,
    dependencies=[user_only("renumber a Project")],
)
def renumber_project(project_id: int, request: Request, session: SessionDep, host: SessionHostDep):
    """Give the Project's Tasks the numbers 1..n in the order they were made. The old numbers
    still find their Tasks.
    """
    back_up = partial(
        renumbering.back_up_first,
        database_file(request.app.state.engine),
        request.app.state.backup_dir,
        project_id,
    )
    plan, backup = renumbering.renumber(session, host, project_id, back_up)
    return RenumberDone(**_changes(plan), backup_path=str(backup))
