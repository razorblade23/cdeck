"""Notifications about Runs, sent by web push: a Notify step's message, a Run that failed, a Run
reaching a Gate or starting Asking, a Run Cancelled by something other than you, and an Agent
step near its time limit (docs/workflows/spec.md). Each names the Task and the Run, so that
following one opens that Run's Run page.
"""

import logging
from dataclasses import dataclass
from itertools import count
from typing import Literal

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import notification_text, web_push
from cdeck.board.models import Project, Task
from cdeck.board.session_notifications import (
    MAX_PROJECT_NAME_CHARACTERS,
    MAX_TITLE_CHARACTERS,
)
from cdeck.push_sender import PushSender

logger = logging.getLogger(__name__)

RunEvent = Literal["notify", "failed", "cancelled", "gate", "asking", "time_limit", "settled"]
# The most of a message's text, in characters: see the limits in session_notifications.
MAX_TEXT_CHARACTERS = 200


@dataclass(frozen=True)
class RunNotification:
    """What a Notification of a Run is about, before it is sent."""

    event: RunEvent
    run_id: int
    task_id: int
    text: str
    # For a Gate whose Notification offers its two answers as buttons: its Step, and the answers.
    step_id: int | None = None
    answers: list[str] | None = None


class RunNotifier:
    """Sends the Notifications about Runs. Sending is left to threads of its own, so a caller
    never waits for a push service.
    """

    def __init__(self, engine: Engine, sender: PushSender) -> None:
        self._engine = engine
        self._outbox = web_push.Outbox(engine, sender)
        self._numbers = count()

    def send(self, notification: RunNotification) -> None:
        """Send it to every enabled browser. Never raises. Call it with no transaction open."""
        try:
            if notification.event == "settled":
                # Closes what the Run's last Notification showed, and shows nothing: so it holds
                # no title, name or text.
                message = {
                    "kind": "run",
                    "event": "settled",
                    "run_id": notification.run_id,
                    "task_id": notification.task_id,
                }
                self._outbox.send_to_all(message, _topic(notification.run_id), next(self._numbers))
                return
            with Session(self._engine) as db:
                task = db.get(Task, notification.task_id)
                if task is None:
                    return
                project = db.get(Project, task.project_id)
                assert project is not None
                # The service worker writes the Notification from this.
                project_name = _shortened(project.name, MAX_PROJECT_NAME_CHARACTERS)
                message = {
                    "kind": "run",
                    "event": notification.event,
                    "run_id": notification.run_id,
                    "task_id": task.id,
                    "task_title": _shortened(task.title, MAX_TITLE_CHARACTERS),
                    "project_name": project_name,
                    "text": _shortened(notification.text, MAX_TEXT_CHARACTERS),
                    "title": notification_text.title(task.number, task.title),
                    "body": notification_text.body(
                        notification_text.run_line(notification.event, notification.text),
                        project_name,
                    ),
                }
                if notification.step_id is not None and notification.answers is not None:
                    message["step_id"] = notification.step_id
                    message["answers"] = notification.answers
            self._outbox.send_to_all(message, _topic(notification.run_id), next(self._numbers))
        except Exception:
            logger.exception("Could not send a Notification about Run %s", notification.run_id)


def _topic(run_id: int) -> str:
    """The Run's own web push topic, apart from those of Sessions. Its length is a multiple of
    four, as base64 may be asked to be.
    """
    return f"runs{run_id:012}"


def _shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
