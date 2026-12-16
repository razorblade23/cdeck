"""Publish a Local Task as an Issue: a preview of what is sent, then the Publish that carries it
(ADR-0036). Only you may Publish.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import publishing, sessions
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import GitHubDep, SessionDep, SessionHostDep
from cdeck.routers.tasks import TaskRead, read_tasks

router = APIRouter(tags=["publishing"])


class PublishPreview(BaseModel):
    repo: str
    title: str  # sent as it is; where `replaces_text`, the Issue's, which the Task will have
    body: str  # sent as it is, hidden marker included; where `replaces_text`, the Issue's
    digest: str  # to give back to Publish, which is refused if the Task changed since
    mentions: list[str]  # `@` mentions that would notify people or groups on GitHub
    task_references: list[str]  # `T-42` references, which mean nothing on GitHub
    existing_issue_number: int | None  # made by an earlier try; Publishing Links it, sends nothing
    replaces_text: bool  # that Issue's text differs from the Task's, which is kept as a Note


class PublishRequest(BaseModel):
    digest: str


@router.get("/tasks/{task_id}/publish", response_model=PublishPreview)
def preview_publish(task_id: int, session: SessionDep, github: GitHubDep):
    """Exactly what Publishing the Local Task would send, and what in it to look at twice."""
    return publishing.preview_publish(session, github, task_id)


@router.post(
    "/tasks/{task_id}/publish",
    response_model=TaskRead,
    dependencies=[user_only("Publish a Task as an Issue")],
)
def publish_task(
    task_id: int, body: PublishRequest, session: SessionDep, github: GitHubDep, host: SessionHostDep
):
    task = publishing.publish_task(session, github, task_id, body.digest)
    return read_tasks([task], sessions.read_states(host))[0]
