"""The push sender adapter: the only code that talks to push services, by web push.

A message is encrypted for the one browser it is for (RFC 8291) and signed with cdeck's VAPID
key pair (RFC 8292). A browser's push address is a secret, so neither an error raised here nor
anything logged meanwhile holds it, only its host.
"""

import base64
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from typing import Protocol
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

# Whom a push service may contact about these messages, which VAPID asks every sender to say.
# A placeholder on purpose: it must never name the user or anything of theirs.
VAPID_CONTACT = "mailto:notifications@example.com"
# How long a push service keeps a message for a browser it can't reach.
TIME_TO_LIVE_SECONDS = 60 * 60
URGENCY = "high"  # so that a sleeping phone gets a message promptly
TIMEOUT_SECONDS = 10
# What a push service answers about a subscription it will never deliver to again.
GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})


class PushError(Exception):
    """A message was not accepted by the push service. The message is meant for the user."""


class SubscriptionGone(PushError):
    """The push service says the subscription no longer exists."""


@dataclass(frozen=True)
class PushTarget:
    """Where to send a browser's messages and the keys to encrypt them with, as the browser gave
    them when it subscribed.
    """

    endpoint: str  # the push address
    p256dh: str  # the browser's public key, in URL-safe base64
    auth: str  # the browser's authentication secret, in URL-safe base64


@dataclass(frozen=True)
class VapidKeys:
    """A VAPID key pair, both in unpadded URL-safe base64."""

    private_key: str  # the 32 bytes of the number
    public_key: str  # the uncompressed point, as a browser takes it to subscribe


def generate_vapid_keys() -> VapidKeys:
    key = ec.generate_private_key(ec.SECP256R1())
    number = key.private_numbers().private_value.to_bytes(32, "big")
    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return VapidKeys(_base64url(number), _base64url(point))


class PushSender(Protocol):
    def send(
        self, target: PushTarget, private_key: str, payload: bytes, topic: str | None = None
    ) -> None:
        """Have the push service deliver the payload to the target, signed with the VAPID
        private key. A message with a topic replaces one of the same topic that the service is
        still holding for the target. A topic is at most 32 characters of URL-safe base64.

        Raises SubscriptionGone if the service says there is no such subscription any more, and
        PushError if the message was otherwise not accepted. It is not tried again.
        """
        ...


class WebPushSender:
    """Sends by web push to the service the push address belongs to."""

    def __init__(self, timeout_seconds: float = TIMEOUT_SECONDS) -> None:
        self.timeout_seconds = timeout_seconds

    def send(
        self, target: PushTarget, private_key: str, payload: bytes, topic: str | None = None
    ) -> None:
        headers = {"Urgency": URGENCY}
        if topic is not None:
            headers["Topic"] = topic
        service = "the push service"
        # No error is chained to what is raised: those of the libraries hold the push address.
        try:
            service = f"the push service at {urlsplit(target.endpoint).hostname}"
            with _PushConnection() as connection, _library_logs_withheld():
                webpush(
                    subscription_info={
                        "endpoint": target.endpoint,
                        "keys": {"p256dh": target.p256dh, "auth": target.auth},
                    },
                    data=payload,
                    vapid_private_key=Vapid.from_string(private_key),
                    vapid_claims={"sub": VAPID_CONTACT},  # the library adds to what it is given
                    ttl=TIME_TO_LIVE_SECONDS,
                    headers=headers,
                    timeout=self.timeout_seconds,
                    requests_session=connection,
                )
        except WebPushException as error:
            if error.status_code is None:
                raise PushError("The browser's subscription is not one cdeck can use.") from None
            answer = f"{service} answered {_describe(error.status_code)}."
            if error.status_code in GONE_STATUSES:
                raise SubscriptionGone(f"The subscription is gone: {answer}") from None
            raise PushError(f"The message was refused: {answer}") from None
        except requests.Timeout:
            raise PushError(
                f"No answer from {service} within {self.timeout_seconds:g} s."
            ) from None
        except requests.RequestException:
            raise PushError(f"Could not reach {service}.") from None
        except Exception as error:  # such as keys that nothing can be encrypted with
            raise PushError(
                f"The message for {service} could not be encrypted or sent "
                f"({type(error).__name__})."
            ) from None


class _PushConnection(requests.Session):
    """A connection that sends only where it is told to: it follows no redirect, which could lead
    anywhere, and adds no login from a `.netrc` file over the VAPID signature.
    """

    def __init__(self) -> None:
        super().__init__()
        self.auth = lambda request: request

    def post(self, url, data=None, json=None, **kwargs):
        return super().post(url, data=data, json=json, allow_redirects=False, **kwargs)


_sending = threading.local()


class _WithholdWhileSending(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not getattr(_sending, "active", False)


# The HTTP library's loggers name the whole address, in a warning about a malformed answer and
# when debugging. What they say while a message is being sent is dropped.
for _name in ("urllib3.connection", "urllib3.connectionpool"):
    logging.getLogger(_name).addFilter(_WithholdWhileSending())


@contextmanager
def _library_logs_withheld() -> Iterator[None]:
    _sending.active = True
    try:
        yield
    finally:
        _sending.active = False


def _describe(status: int) -> str:
    try:
        return f"{status} {HTTPStatus(status).phrase}"
    except ValueError:
        return str(status)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")
