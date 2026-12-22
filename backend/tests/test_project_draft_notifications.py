"""The Notification a submitted Draft of a Project's lists sends (docs/notifications.md)."""

import json
from pathlib import Path

import pytest
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from project_draft_helpers import agent_on, make_almanac, submit, submitted
from test_sync_timer import wait_until
from test_web_push import register


@pytest.fixture
def almanac(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    return make_almanac(client, tmp_path, workflows)


def sent(push_sender: FakePushSender, count: int) -> list[dict]:
    wait_until(lambda: len(push_sender.sent) >= count)
    return [json.loads(payload) for _, payload in push_sender.sent]


def test_a_submit_notifies_with_the_project_the_reason_and_the_task(
    client: TestClient, almanac: dict, push_sender: FakePushSender
) -> None:
    register(client)
    headers, task_id = agent_on(client, almanac)

    submitted(client, almanac, headers, areas=almanac["areas"], reason="Splits\nthe index.")

    [message] = sent(push_sender, 1)
    assert message == {
        "kind": "project-draft",
        "project_id": almanac["id"],
        "task_id": task_id,
        "reason": "Splits the index.",
        "title": "Draft: almanac",
        "body": f"Kinds, Areas and Tracks: Splits the index.\nT-{task_id} · Sort out the rules",
    }


def test_a_long_reason_is_cut(
    client: TestClient, almanac: dict, push_sender: FakePushSender
) -> None:
    register(client)

    submitted(client, almanac, areas=almanac["areas"], reason="word " * 100)

    [message] = sent(push_sender, 1)
    assert len(message["reason"]) == 200


def test_a_replacing_draft_uses_the_same_topic(
    client: TestClient, almanac: dict, push_sender: FakePushSender
) -> None:
    register(client)
    submitted(client, almanac, areas=almanac["areas"], reason="First.")
    sent(push_sender, 1)

    submitted(client, almanac, areas=almanac["areas"], reason="Second.")

    assert [m["reason"] for m in sent(push_sender, 2)] == ["First.", "Second."]
    assert len(set(push_sender.topics)) == 1


def test_a_refused_submit_sends_nothing(
    client: TestClient, almanac: dict, push_sender: FakePushSender
) -> None:
    register(client)

    assert submit(client, almanac, areas=almanac["areas"], reason=" ").status_code == 422
    assert submit(client, almanac, {}, areas=almanac["areas"]).status_code == 403

    assert push_sender.attempts == []
