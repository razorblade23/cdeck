"""The real push sender against a local stand-in push service that decrypts what it receives.

The stand-in speaks plain HTTP: that push addresses must be HTTPS is a rule of registration.
"""

import contextlib
import logging
import socket
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from push_service import Browser, PushService, b64encode, push_service

from cdeck.push_sender import (
    VAPID_CONTACT,
    PushError,
    PushTarget,
    SubscriptionGone,
    VapidKeys,
    WebPushSender,
    generate_vapid_keys,
)

pytestmark = pytest.mark.heavy

SECRET = "secret-part-of-the-address"
PAYLOAD = '{"kind": "test", "title": "Fix the café’s redirect"}'.encode()


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in is reached directly, whatever proxy the environment names."""
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


@pytest.fixture
def service() -> Iterator[PushService]:
    with push_service() as service:
        yield service


@pytest.fixture
def browser() -> Browser:
    return Browser()


@pytest.fixture
def keys() -> VapidKeys:
    return generate_vapid_keys()


@pytest.fixture
def target(service: PushService, browser: Browser) -> PushTarget:
    return browser.target(service.endpoint(f"/send/{SECRET}"))


def send(target: PushTarget, keys: VapidKeys, **sender: float) -> None:
    WebPushSender(**sender).send(target, keys.private_key, PAYLOAD)


def failure(target: PushTarget, keys: VapidKeys, **sender: float) -> PushError:
    """What sending raises, having checked that it tells nothing of the push address."""
    with pytest.raises(PushError) as raised:
        send(target, keys, **sender)
    error = raised.value
    assert SECRET not in str(error)
    # Nor would a traceback of it.
    assert error.__cause__ is None
    assert error.__suppress_context__
    return error


def test_only_the_browser_can_read_the_message(
    service: PushService, browser: Browser, keys: VapidKeys, target: PushTarget
) -> None:
    send(target, keys)

    [received] = service.received
    assert received.path == f"/send/{SECRET}"
    assert PAYLOAD not in received.body
    assert b"redirect" not in received.body
    assert browser.decrypt(received.body) == PAYLOAD


def test_a_message_as_large_as_a_push_service_takes_is_one_record(
    service: PushService, browser: Browser, keys: VapidKeys, target: PushTarget
) -> None:
    payload = b"x" * 3993

    WebPushSender().send(target, keys.private_key, payload)

    [received] = service.received
    assert len(received.body) <= 4096
    assert browser.decrypt(received.body) == payload


def test_each_message_is_encrypted_afresh(
    service: PushService, keys: VapidKeys, target: PushTarget
) -> None:
    send(target, keys)
    send(target, keys)

    first, second = service.received
    assert first.body != second.body


def test_the_headers_ask_for_prompt_delivery_within_an_hour(
    service: PushService, keys: VapidKeys, target: PushTarget
) -> None:
    send(target, keys)

    [received] = service.received
    assert received.headers["content-encoding"] == "aes128gcm"
    assert received.headers["ttl"] == "3600"
    assert received.headers["urgency"] == "high"
    assert "topic" not in received.headers


def test_a_topic_is_passed_on_for_the_service_to_replace_what_it_still_holds(
    service: PushService, keys: VapidKeys, target: PushTarget
) -> None:
    WebPushSender().send(target, keys.private_key, PAYLOAD, "task000000000042")

    [received] = service.received
    assert received.headers["topic"] == "task000000000042"
    # Besides what every message asks for.
    assert received.headers["ttl"] == "3600"
    assert received.headers["urgency"] == "high"


def test_the_message_is_signed_with_the_vapid_key_for_this_service_and_a_placeholder_contact(
    service: PushService, keys: VapidKeys, target: PushTarget
) -> None:
    before = time.time()

    send(target, keys)

    claims = service.received[0].claims(keys.public_key)
    assert claims["aud"] == service.origin
    assert before < claims["exp"] <= time.time() + 24 * 60 * 60
    assert claims["sub"] == VAPID_CONTACT == "mailto:notifications@example.com"


def test_a_login_in_a_netrc_file_does_not_replace_the_signature(
    service: PushService,
    keys: VapidKeys,
    target: PushTarget,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("default login someone password something\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))

    send(target, keys)

    service.received[0].claims(keys.public_key)


@pytest.mark.parametrize("status", [200, 201, 202])
def test_an_accepted_message_is_no_failure(
    service: PushService, keys: VapidKeys, target: PushTarget, status: int
) -> None:
    service.status = status

    send(target, keys)


@pytest.mark.parametrize("status", [404, 410])
def test_a_subscription_the_service_no_longer_has_is_reported_gone(
    service: PushService, keys: VapidKeys, target: PushTarget, status: int
) -> None:
    service.status = status

    error = failure(target, keys)

    assert isinstance(error, SubscriptionGone)
    assert str(status) in str(error)
    assert len(service.received) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 413, 429, 500, 503, 599])
def test_a_refusal_says_the_status_and_is_not_tried_again(
    service: PushService, keys: VapidKeys, target: PushTarget, status: int
) -> None:
    service.status = status
    service.answer_headers = {"Retry-After": "0"}

    error = failure(target, keys)

    assert not isinstance(error, SubscriptionGone)
    assert str(status) in str(error)
    assert "127.0.0.1" in str(error)
    assert len(service.received) == 1


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_not_followed(
    service: PushService, keys: VapidKeys, target: PushTarget, status: int
) -> None:
    service.status = status
    service.answer_headers = {"Location": service.endpoint("/elsewhere")}

    error = failure(target, keys)

    assert str(status) in str(error)
    assert len(service.received) == 1


def test_a_service_that_cannot_be_reached_is_reported(keys: VapidKeys, browser: Browser) -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))  # bound but not listening, so connections are refused
        port = unused.getsockname()[1]

        error = failure(browser.target(f"http://127.0.0.1:{port}/send/{SECRET}"), keys)

    assert "Could not reach the push service at 127.0.0.1" in str(error)


def test_a_service_that_does_not_answer_in_time_is_reported(
    service: PushService, keys: VapidKeys, target: PushTarget
) -> None:
    service.delay_seconds = 0.5

    error = failure(target, keys, timeout_seconds=0.05)

    assert "within 0.05 s" in str(error)


@pytest.mark.parametrize(
    "changes",
    [
        {"p256dh": "not-a-key"},
        {"p256dh": b64encode(b"\x04" + bytes(64))},  # no point of the curve
        {"auth": "!"},
    ],
)
def test_keys_nothing_can_be_encrypted_with_are_reported_and_nothing_is_sent(
    service: PushService, keys: VapidKeys, target: PushTarget, changes: dict[str, str]
) -> None:
    failure(replace(target, **changes), keys)

    assert service.received == []


@pytest.mark.parametrize("malformed", [False, True])
@pytest.mark.parametrize("status", [201, 410, 500])
def test_nothing_logged_while_sending_holds_the_push_address(
    service: PushService,
    keys: VapidKeys,
    target: PushTarget,
    caplog: pytest.LogCaptureFixture,
    status: int,
    malformed: bool,
) -> None:
    caplog.set_level(logging.DEBUG)
    service.status = status
    service.malformed_header = malformed  # which the HTTP library warns of, naming the address

    with contextlib.suppress(PushError):
        send(target, keys)

    assert service.received
    assert SECRET not in caplog.text
