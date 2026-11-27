"""Enabling browsers for Notifications and sending them a test one, over HTTP.

The fake push sender stands for the push services.
"""

import base64
import json
import logging
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response

from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.push_sender import PushTarget

SECRET = "secret-part-of-the-address"
ADDRESS = f"https://push.example.net/send/{SECRET}"
OTHER_ADDRESS = "https://other.example.net/send/another"
UNKNOWN = "push_subscription_unknown"


def public_key(client: TestClient) -> str:
    response = client.get("/api/web-push/public-key")
    assert response.status_code == 200, response.text
    return response.json()["public_key"]


def register(
    client: TestClient, endpoint: str = ADDRESS, p256dh: str = "p256dh", auth: str = "auth"
) -> Response:
    # As a browser's `PushSubscription.toJSON()` has it.
    body = {
        "endpoint": endpoint,
        "expirationTime": None,
        "keys": {"p256dh": p256dh, "auth": auth},
    }
    return client.put("/api/web-push/subscriptions", json=body)


def remove(client: TestClient, endpoint: str = ADDRESS) -> Response:
    return client.request("DELETE", "/api/web-push/subscriptions", json={"endpoint": endpoint})


def send_test(client: TestClient, endpoint: str = ADDRESS) -> Response:
    return client.post("/api/web-push/test", json={"endpoint": endpoint})


def test_the_public_key_is_a_vapid_key_made_with_nothing_set_up(client: TestClient) -> None:
    key = public_key(client)

    point = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    assert len(point) == 65
    assert point[0] == 4  # an uncompressed point of P-256
    assert "=" not in key
    assert public_key(client) == key


def test_each_installation_makes_its_own_key_pair(tmp_path: Path) -> None:
    keys = []
    for name in ("one.db", "two.db"):
        settings = Settings(database_url=f"sqlite:///{tmp_path / name}")
        app = create_app(settings, session_host=FakeSessionHost(), push_sender=FakePushSender())
        with TestClient(app) as client:
            keys.append(public_key(client))

    assert keys[0] != keys[1]


def test_the_key_pair_and_the_subscriptions_survive_a_restart(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    sender = FakePushSender()

    def app() -> TestClient:
        return TestClient(
            create_app(
                settings,
                github=FakeGitHub(),
                session_host=FakeSessionHost(),
                push_sender=sender,
            )
        )

    with app() as client:
        key = public_key(client)
        assert register(client).status_code == 204

    with app() as client:
        assert public_key(client) == key
        assert send_test(client).status_code == 204

    assert [target.endpoint for target, _ in sender.sent] == [ADDRESS]


def test_nothing_is_sent_until_a_test_is_asked_for(
    client: TestClient, push_sender: FakePushSender
) -> None:
    public_key(client)
    register(client)

    assert push_sender.sent == []


def test_a_browser_is_unknown_until_registered(
    client: TestClient, push_sender: FakePushSender
) -> None:
    response = send_test(client)

    assert response.status_code == 404
    assert response.json()["reason"] == UNKNOWN
    assert push_sender.sent == []


def test_a_test_goes_to_the_one_browser_asked_for_and_says_only_that_it_is_a_test(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client, ADDRESS, "its-key", "its-secret")
    register(client, OTHER_ADDRESS)

    response = send_test(client)

    assert response.status_code == 204, response.text
    [(target, payload)] = push_sender.sent
    assert target == PushTarget(ADDRESS, "its-key", "its-secret")
    assert json.loads(payload) == {"kind": "test"}


def test_registering_again_is_safe_and_takes_the_new_keys(
    client: TestClient, push_sender: FakePushSender
) -> None:
    assert register(client, p256dh="old", auth="old").status_code == 204
    assert register(client, p256dh="old", auth="old").status_code == 204
    assert register(client, p256dh="new", auth="newer").status_code == 204

    send_test(client)

    assert [target for target, _ in push_sender.sent] == [PushTarget(ADDRESS, "new", "newer")]


def test_a_removed_browser_is_sent_nothing_more(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)
    register(client, OTHER_ADDRESS)

    assert remove(client).status_code == 204

    assert send_test(client).json()["reason"] == UNKNOWN
    assert push_sender.sent == []
    assert send_test(client, OTHER_ADDRESS).status_code == 204


def test_removing_a_browser_that_is_not_registered_is_no_failure(client: TestClient) -> None:
    assert remove(client).status_code == 204


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://push.example.net/send/abc",
        "http://localhost:8420/api/health",
        "ftp://push.example.net/abc",
        "file:///etc/passwd",
        "push.example.net/abc",
        "//push.example.net/abc",
        "https://",
        "https:///abc",
        "https:push.example.net",
        "https://[push.example.net/abc",
        "https://push.example.net:port/abc",
        " https://push.example.net/abc",
        "ht\ntps://push.example.net/abc",
        "https://evil.example\\@push.example.net/abc",
        "",
    ],
)
def test_a_push_address_that_is_not_https_is_refused(
    client: TestClient, push_sender: FakePushSender, endpoint: str
) -> None:
    response = register(client, endpoint)

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "push_address_not_https"
    assert send_test(client, endpoint).json()["reason"] == UNKNOWN


@pytest.mark.parametrize("keys", [{}, {"p256dh": "x"}, {"p256dh": "", "auth": "x"}])
def test_a_subscription_without_its_keys_is_refused(client: TestClient, keys: dict) -> None:
    body = {"endpoint": ADDRESS, "keys": keys}

    assert client.put("/api/web-push/subscriptions", json=body).status_code == 422
    assert send_test(client).json()["reason"] == UNKNOWN


def test_a_failed_test_says_why_and_keeps_the_browser(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)
    push_sender.failure = "The message was refused: it answered 403 Forbidden."

    response = send_test(client)

    assert response.status_code == 502
    assert response.json() == {"reason": "push_failed", "message": push_sender.failure}

    push_sender.failure = None
    assert send_test(client).status_code == 204
    assert len(push_sender.sent) == 1  # the failed one was not tried again


def test_a_subscription_reported_gone_is_removed(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)
    register(client, OTHER_ADDRESS)
    push_sender.gone.add(ADDRESS)

    response = send_test(client)

    assert response.status_code == 502
    assert response.json()["reason"] == "push_subscription_gone"
    assert response.json()["message"]
    assert send_test(client).json()["reason"] == UNKNOWN
    assert send_test(client, OTHER_ADDRESS).status_code == 204


@pytest.mark.parametrize("gone", [True, False])
def test_the_log_tells_of_a_failed_send_without_the_push_address(
    client: TestClient,
    push_sender: FakePushSender,
    caplog: pytest.LogCaptureFixture,
    gone: bool,
) -> None:
    caplog.set_level(logging.DEBUG, logger="cdeck")
    register(client)
    if gone:
        push_sender.gone.add(ADDRESS)
    else:
        push_sender.failure = "It did not work."

    send_test(client)

    logged = [record for record in caplog.records if record.name.startswith("cdeck")]
    assert logged
    assert SECRET not in caplog.text


def test_pages_are_not_told_of_a_change(client: TestClient) -> None:
    published = []
    client.app.state.changes.publish = lambda: published.append(True)

    register(client)
    send_test(client)
    remove(client)

    assert published == []


@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({"host": "evil.example"}, "host_not_allowed"),
        ({"origin": "https://evil.example"}, "origin_not_allowed"),
    ],
)
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/web-push/public-key", None),
        (
            "PUT",
            "/api/web-push/subscriptions",
            {"endpoint": OTHER_ADDRESS, "keys": {"p256dh": "k", "auth": "a"}},
        ),
        ("DELETE", "/api/web-push/subscriptions", {"endpoint": ADDRESS}),
        ("POST", "/api/web-push/test", {"endpoint": ADDRESS}),
    ],
)
def test_web_push_is_under_the_host_and_origin_rules(
    client: TestClient,
    push_sender: FakePushSender,
    headers: dict[str, str],
    reason: str,
    method: str,
    path: str,
    body: dict | None,
) -> None:
    register(client)

    response = client.request(method, path, json=body, headers=headers)

    assert response.status_code == 403
    assert response.json()["reason"] == reason
    assert push_sender.sent == []
    assert send_test(client, OTHER_ADDRESS).json()["reason"] == UNKNOWN  # none was added
    assert send_test(client).status_code == 204  # nor removed
