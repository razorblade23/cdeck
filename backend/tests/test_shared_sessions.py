"""What the app shows, and refuses, of a Session whose tmux session also holds another Task's
Agent.
"""

from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from test_events import EventStream, events, port  # noqa: F401 - fixtures
from test_projects import make_project
from test_sessions import listed, stopped
from test_tasks import make_task
from test_terminal import refusal

from cdeck.session_host import SHARED_SESSION_MESSAGE


@pytest.fixture
def task_id(client: TestClient, tmp_path: Path) -> int:
    return make_task(client, make_project(client, tmp_path)["id"], "a")["id"]


def shown(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def test_a_shared_session_says_why_it_has_no_attach_command(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.open(task_id)
    session_host.share(task_id)

    task = shown(client, task_id)
    [session] = listed(client)

    for found in (task, session):
        assert found["attach_command"] is None
        assert found["attach_blocked"] == SHARED_SESSION_MESSAGE
    assert task["has_session"] is True


@pytest.mark.parametrize("live", [True, False], ids=["alone", "no-session"])
def test_a_session_that_is_not_shared_blocks_nothing(
    client: TestClient, session_host: FakeSessionHost, task_id: int, live: bool
) -> None:
    if live:
        session_host.open(task_id)

    assert shown(client, task_id)["attach_blocked"] is None
    assert [s["attach_blocked"] for s in listed(client)] == [None] * live


def test_a_shared_session_is_refused_a_terminal_and_can_still_be_stopped(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.open(task_id)
    session_host.share(task_id)

    message = refusal(client, task_id)

    assert message == {
        "type": "error",
        "reason": "shared_session",
        "message": SHARED_SESSION_MESSAGE,
    }
    assert session_host.attachments == []

    stopped(client, task_id)

    assert live_ids(session_host) == []


@pytest.mark.heavy
def test_a_session_becoming_shared_is_announced(
    session_host: FakeSessionHost,
    events: EventStream,  # noqa: F811
) -> None:
    session_host.open(1)
    events.expect_message()

    session_host.share(1)

    events.expect_message()
