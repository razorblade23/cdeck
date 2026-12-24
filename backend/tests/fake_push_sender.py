import json
import threading
import time
from threading import Event, Lock

from cdeck.push_sender import PushError, PushTarget, SubscriptionGone


class FakePushSender:
    """Push services that only note what they are sent. A test says what they answer.

    The app may send from several threads at once.
    """

    def __init__(self) -> None:
        # Every message accepted, with the browser it was for, in order.
        self.sent: list[tuple[PushTarget, bytes]] = []
        # The topic of each of those messages, in the same order; None for one without.
        self.topics: list[str | None] = []
        # The push address of every send asked for, whatever came of it.
        self.attempts: list[str] = []
        # The push addresses whose subscriptions the services say are gone.
        self.gone: set[str] = set()
        # Set to make every other send fail with this message.
        self.failure: str | None = None
        # The push addresses to which sending fails, whatever `failure` says.
        self.failing: set[str] = set()
        # A send to one of these push addresses waits, as for a slow service, until its event
        # is set.
        self.held: dict[str, Event] = {}
        self._lock = Lock()

    def send(
        self, target: PushTarget, private_key: str, payload: bytes, topic: str | None = None
    ) -> None:
        self.attempts.append(target.endpoint)
        if (release := self.held.get(target.endpoint)) is not None:
            release.wait(timeout=30)
        if target.endpoint in self.gone:
            raise SubscriptionGone("The subscription is gone.")
        if self.failure is not None or target.endpoint in self.failing:
            raise PushError(self.failure or "The message was refused.")
        with self._lock:
            self.topics.append(topic)
            self.sent.append((target, payload))


def texts(push_sender: FakePushSender) -> list[str]:
    """The text of each push sent, leaving out settled ones: those close a Notification silently."""
    pushes = [json.loads(payload) for _, payload in push_sender.sent]
    return [p["text"] for p in pushes if p.get("event") != "settled"]


def the_message(push_sender: FakePushSender) -> str:
    """The text of the last push that carries one, once every send begun is over: a Run is Completed
    before its Notification has been sent.
    """
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        sending = any(thread.name.startswith("web-push") for thread in threading.enumerate())
        if texts(push_sender) and not sending:
            break
        time.sleep(0.01)
    return texts(push_sender)[-1]
