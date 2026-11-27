"""The browsers enabled for Notifications, and sending to them by web push.

Each enabled browser is a subscription, known by its push address. All are signed for with one
VAPID key pair, made when first needed and kept from then on. A push address is a secret: no
more of it than its host is ever logged.
"""

import json
import logging
from threading import Lock, Thread
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Engine
from sqlmodel import Session, col, delete, select

from cdeck.board.errors import InvalidInput, NotFound, UpstreamFailure
from cdeck.board.models import PushSubscription, VapidKeyPair
from cdeck.db import lock_out_other_changes
from cdeck.push_sender import (
    PushError,
    PushSender,
    PushTarget,
    SubscriptionGone,
    generate_vapid_keys,
)

logger = logging.getLogger(__name__)

# What the service worker is sent to show a test Notification.
TEST_MESSAGE = {"kind": "test"}


def public_key(session: Session) -> str:
    """The VAPID public key a browser subscribes with."""
    return _vapid_key_pair(session).public_key


def register(session: Session, endpoint: str, p256dh: str, auth: str) -> None:
    """Enable the browser with this push address, or take its new keys if it already is."""
    if not _is_https(endpoint):
        raise InvalidInput("push_address_not_https", "The push address must be an HTTPS address.")
    lock_out_other_changes(session)  # what is found must still be so when saved
    found = session.get(PushSubscription, endpoint)
    if found is None:
        session.add(PushSubscription(endpoint=endpoint, p256dh=p256dh, auth=auth))
    else:
        found.p256dh, found.auth = p256dh, auth
        session.add(found)
    session.commit()


def remove(session: Session, endpoint: str) -> None:
    """Forget the browser with this push address, if there is one."""
    session.exec(delete(PushSubscription).where(col(PushSubscription.endpoint) == endpoint))
    session.commit()


def send_test(session: Session, sender: PushSender, endpoint: str) -> None:
    """Send a test Notification to the browser with this push address."""
    subscription = session.get(PushSubscription, endpoint)
    if subscription is None:
        raise NotFound("push_subscription_unknown", "cdeck does not know this browser.")
    try:
        _deliver(session, sender, _target(subscription), TEST_MESSAGE)
    except SubscriptionGone as error:
        raise UpstreamFailure("push_subscription_gone", str(error)) from error
    except PushError as error:
        raise UpstreamFailure("push_failed", str(error)) from error


class Outbox:
    """Sends messages to every enabled browser without anyone waiting for a push service.

    Each browser and topic has at most one send under way, in a thread of its own, so that none
    waits for another browser or topic. Behind it only the newest message waits, taking the place
    of any other: a push service must not get an older one after a newer one, which it would
    replace.
    """

    def __init__(self, engine: Engine, sender: PushSender) -> None:
        self._engine = engine
        self._sender = sender
        self._lock = Lock()  # held to use what follows, never while sending
        # By push address and topic: the number of the newest message ever given, the one waiting
        # to be sent, and those with a thread sending.
        self._newest: dict[tuple[str, str], int] = {}
        self._waiting: dict[tuple[str, str], tuple[PushTarget, dict[str, Any]]] = {}
        self._sending: set[tuple[str, str]] = set()

    def send_to_all(self, message: dict[str, Any], topic: str, number: int) -> None:
        """Send one message to every enabled browser. `number` is higher the newer the message
        is among those of its topic: one older than another already given is dropped. This
        returns without waiting for any send. A failure is logged, and the message is not sent
        again.
        """
        with Session(self._engine) as session:
            targets = [_target(found) for found in session.exec(select(PushSubscription))]
        for target in targets:
            key = (target.endpoint, topic)
            with self._lock:
                if number < self._newest.get(key, number):
                    continue
                self._newest[key] = number
                self._waiting[key] = (target, message)
                if key not in self._sending:
                    Thread(
                        target=self._send_waiting,
                        args=(key,),
                        name="web-push-send",
                        daemon=True,  # a send still waiting must not keep the process alive
                    ).start()
                    self._sending.add(key)

    def _send_waiting(self, key: tuple[str, str]) -> None:
        """Send what waits for this browser and topic, one at a time, until nothing does."""
        topic = key[1]
        while True:
            with self._lock:
                waiting = self._waiting.pop(key, None)
                if waiting is None:
                    self._sending.remove(key)
                    return
            target, message = waiting
            _deliver_on_its_own(self._engine, self._sender, target, message, topic)


def _deliver_on_its_own(
    engine: Engine, sender: PushSender, target: PushTarget, message: dict[str, Any], topic: str
) -> None:
    """`_deliver` with a database session of its own, for a thread. Never raises."""
    try:
        with Session(engine) as session:
            _deliver(session, sender, target, message, topic)
    except PushError:
        pass  # logged as it happened
    except Exception:
        logger.exception("Could not send a web push")


def _target(subscription: PushSubscription) -> PushTarget:
    return PushTarget(subscription.endpoint, subscription.p256dh, subscription.auth)


def _deliver(
    session: Session,
    sender: PushSender,
    target: PushTarget,
    message: dict[str, Any],
    topic: str | None = None,
) -> None:
    """Send one message to one browser. A subscription that is gone is removed. A failure is
    logged and raised, and not tried again.

    Commits the session. No transaction is open while sending, which takes a moment.
    """
    private_key = _vapid_key_pair(session).private_key
    session.commit()
    try:
        sender.send(target, private_key, json.dumps(message).encode(), topic)
    except SubscriptionGone as error:
        # Not one registered again meanwhile with other keys.
        session.exec(
            delete(PushSubscription).where(
                col(PushSubscription.endpoint) == target.endpoint,
                col(PushSubscription.p256dh) == target.p256dh,
                col(PushSubscription.auth) == target.auth,
            )
        )
        session.commit()
        logger.info("Removed a push subscription: %s", error)
        raise
    except PushError as error:
        logger.warning("Could not send a web push: %s", error)
        raise


def _vapid_key_pair(session: Session) -> VapidKeyPair:
    """cdeck's VAPID key pair, made and saved if there is none yet. Commits the session if it
    makes one.
    """
    found = session.get(VapidKeyPair, 1)
    if found is not None:
        return found
    session.commit()  # the lock must come before the read it protects
    lock_out_other_changes(session)
    found = session.get(VapidKeyPair, 1)
    if found is None:
        keys = generate_vapid_keys()
        found = VapidKeyPair(id=1, private_key=keys.private_key, public_key=keys.public_key)
        session.add(found)
    session.commit()
    return found


def _is_https(address: str) -> bool:
    # Nothing a browser's URL parser would drop or mend, so that what is checked is what is used.
    if not address.isprintable() or " " in address or "\\" in address:
        return False
    try:
        parts = urlsplit(address)
        parts.port  # noqa: B018  (raises ValueError for one that is no port)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)
