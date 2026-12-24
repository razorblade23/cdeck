"""Deciding which Sessions waiting on you to send a Notification about, and sending it.

A waiting state is a Task's Session being Needs input or Ready since a certain time. One
Notification is sent for each, once it has held for the settling delay. What has been dealt with
is held in memory only (ADR-0005): the states already waiting when the app first learns of the
Sessions are taken as dealt with, so that a restart sends nothing.
"""

import logging
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from itertools import count
from threading import Thread

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import notification_text, task_numbers, web_push
from cdeck.board.models import Project, Task
from cdeck.push_sender import PushSender
from cdeck.session_host import LiveSession, ReportedState

logger = logging.getLogger(__name__)

WAITING_STATES = ("needs_input", "ready")  # those of a Session waiting on you
# The most of a title and of a name that a message carries, in characters. A push service takes
# some 4,000 bytes, and a character takes up to 12 of them in JSON.
MAX_TITLE_CHARACTERS = 80
MAX_PROJECT_NAME_CHARACTERS = 50


class SessionNotifier:
    """The Notifications about Sessions of one run of the app. It is told what each look at the
    Session host found, from one thread.
    """

    def __init__(self, engine: Engine, sender: PushSender, delay_seconds: float) -> None:
        self._engine = engine
        self._outbox = web_push.Outbox(engine, sender)
        self._numbers = count()  # of the Notifications, in the order they fell due
        self._delay = timedelta(seconds=delay_seconds)
        # The latest waiting state dealt with of each Task, by its id. None until the Session
        # host has first been queried.
        self._announced: dict[int, ReportedState] | None = None
        # The Tasks whose Notification this process sent and which have not settled since.
        self._sent: set[int] = set()

    def look(self, found: Collection[LiveSession] | None) -> None:
        """Send a Notification for each waiting state among these Sessions that has now held for
        the delay and has had none. `found` is None if the host couldn't be queried, which says
        nothing of any Session.

        Sending is left to threads of its own, so this never waits for it. Never raises.
        """
        if found is None:
            return
        waiting = {
            session.task_id: session.reported
            for session in found
            if session.reported is not None and session.reported.state in WAITING_STATES
        }
        if self._announced is None:
            self._announced = waiting
            return
        for task_id in self._sent - waiting.keys():  # went back to work, or ended
            self._sent.discard(task_id)
            self._start(self._send_settled, task_id)
        now = datetime.now(UTC)
        for task_id, reported in waiting.items():
            if self._announced.get(task_id) == reported or now - reported.since < self._delay:
                continue
            self._announced[task_id] = reported  # whether or not it gets through
            self._sent.add(task_id)
            self._start(self._send, task_id, reported.state)

    def _start(self, target: Callable[..., None], task_id: int, *args: str) -> None:
        try:
            Thread(
                target=target,
                args=(task_id, *args, next(self._numbers)),
                name="web-push-session",
                daemon=True,
            ).start()
        except Exception:  # the watch must go on
            logger.exception(
                "Could not send a Notification about %s",
                task_numbers.log_name(self._engine, task_id),
            )

    def _send_settled(self, task_id: int, number: int) -> None:
        """Close the Notification about the Task's Session in every browser, showing nothing.
        Never raises.
        """
        try:
            message = {"kind": "session", "state": "settled", "task_id": task_id}
            self._outbox.send_to_all(message, _topic(task_id), number)
        except Exception:
            logger.exception(
                "Could not settle the Notification about %s",
                task_numbers.log_name(self._engine, task_id),
            )

    def _send(self, task_id: int, state: str, number: int) -> None:
        """Send the Notification that the Task's Session is in this state, unless a later one
        about the Task has overtaken it. Never raises.
        """
        try:
            with Session(self._engine) as db:
                task = db.get(Task, task_id)
                if task is None:  # a Session of no Task on this board
                    return
                project = db.get(Project, task.project_id)
                # The service worker writes the Notification from this.
                project_name = _shortened(project.name, MAX_PROJECT_NAME_CHARACTERS)
                message = {
                    "kind": "session",
                    "state": state,
                    "task_id": task_id,
                    "task_title": _shortened(task.title, MAX_TITLE_CHARACTERS),
                    "project_name": project_name,
                    "title": notification_text.title(task.number, task.title),
                    "body": notification_text.body(
                        notification_text.session_line(state), project_name
                    ),
                }
            self._outbox.send_to_all(message, _topic(task_id), number)
        except Exception:
            logger.exception(
                "Could not send a Notification about %s",
                task_numbers.log_name(self._engine, task_id),
            )


def _topic(task_id: int) -> str:
    """The Task's own web push topic, so that a newer message about it replaces an undelivered
    one. Its length is a multiple of four, as base64 may be asked to be.
    """
    return f"task{task_id:012}"


def _shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
