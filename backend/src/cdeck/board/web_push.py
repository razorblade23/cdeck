"""The browsers enabled for Notifications, and sending to them by web push.

Each enabled browser is a subscription, known by its push address. All are signed for with one
VAPID key pair, made when first needed and kept from then on. A push address is a secret: no
more of it than its host is ever logged.
"""

import json
import logging
from typing import Any
from urllib.parse import urlsplit

from sqlmodel import Session, col, delete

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
    target = PushTarget(subscription.endpoint, subscription.p256dh, subscription.auth)
    try:
        _deliver(session, sender, target, TEST_MESSAGE)
    except SubscriptionGone as error:
        raise UpstreamFailure("push_subscription_gone", str(error)) from error
    except PushError as error:
        raise UpstreamFailure("push_failed", str(error)) from error


def _deliver(
    session: Session, sender: PushSender, target: PushTarget, message: dict[str, Any]
) -> None:
    """Send one message to one browser. A subscription that is gone is removed. A failure is
    logged and raised, and not tried again.

    Commits the session. No transaction is open while sending, which takes a moment.
    """
    private_key = _vapid_key_pair(session).private_key
    session.commit()
    try:
        sender.send(target, private_key, json.dumps(message).encode())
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
