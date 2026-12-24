"""The Notifications a submitted Draft sends, by web push (docs/notifications.md): that of a
Workflow Draft (ADR-0060) names the file, the Task whose Session wrote it, if an Agent did, and the
reason; that of a Project Draft (ADR-0065), the Project, the Task and the reason.
"""

import hashlib
import logging
from itertools import count

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import notification_text, web_push
from cdeck.board.models import Project, Task
from cdeck.board.project_drafts import ProjectDraft
from cdeck.push_sender import PushSender
from cdeck.workflows.drafts import WorkflowDraft

logger = logging.getLogger(__name__)

MAX_REASON_CHARACTERS = 200  # of the reason in a message


class DraftNotifier:
    """Sends the Notifications about Drafts. Sending is left to threads of its own, so a caller
    never waits for a push service.
    """

    def __init__(self, engine: Engine, sender: PushSender) -> None:
        self._engine = engine
        self._outbox = web_push.Outbox(engine, sender)
        self._numbers = count()

    def send_project_draft(self, draft: ProjectDraft) -> None:
        """As `send`, for a Draft of a Project's Kinds, Areas and Tracks."""
        try:
            with Session(self._engine) as db:
                project = db.get(Project, draft.project_id)
                task = db.get(Task, draft.task_id) if draft.task_id is not None else None
                if project is None:
                    return
                name = project.name
                task_line = "" if task is None else notification_text.title(task.number, task.title)
            reason = _shortened(" ".join(draft.reason.split()), MAX_REASON_CHARACTERS)
            message = {
                "kind": "project-draft",
                "project_id": draft.project_id,
                "task_id": None if task is None else draft.task_id,
                "reason": reason,
                "title": f"Draft: {name}",
                "body": notification_text.body(f"Kinds, Areas and Tracks: {reason}", task_line),
            }
            topic = _topic(f"project-draft:{draft.project_id}")
            self._outbox.send_to_all(message, topic, next(self._numbers))
        except Exception:
            logger.exception(
                "Could not send a Notification about the Draft of Project %s", draft.project_id
            )

    def send(self, draft: WorkflowDraft) -> None:
        """Send it to every enabled browser. Never raises. Call it with no transaction open."""
        try:
            task_line = ""
            task_id = draft.task_id
            with Session(self._engine) as db:
                task = db.get(Task, task_id) if task_id is not None else None
                if task is not None:
                    project = db.get(Project, task.project_id)
                    task_line = notification_text.title(task.number, task.title)
                    if project is not None:
                        task_line = f"{task_line} · {project.name}"
            reason = _shortened(draft.reason, MAX_REASON_CHARACTERS)
            kind_of_draft = "New Workflow file" if draft.is_new else "Change to Workflow file"
            message = {
                "kind": "draft",
                "file_id": draft.file_id,
                "is_new": draft.is_new,
                "task_id": task_id if task is not None else None,
                "reason": reason,
                "title": f"Draft: {draft.file_id}",
                "body": notification_text.body(
                    f"{kind_of_draft}: {reason}" if reason else kind_of_draft, task_line
                ),
            }
            self._outbox.send_to_all(message, _topic(f"draft:{draft.file_id}"), next(self._numbers))
        except Exception:
            logger.exception("Could not send a Notification about the Draft of %s", draft.file_id)


def _topic(name: str) -> str:
    """The Draft's own web push topic, so that a replacing Draft replaces the Notification: 32
    URL-safe characters, as web push asks.
    """
    return hashlib.sha256(name.encode()).hexdigest()[:32]


def _shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
