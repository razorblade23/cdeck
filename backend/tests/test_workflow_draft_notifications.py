"""The Notification a submitted Workflow Draft sends (ADR-0060, docs/notifications.md)."""

import json
from pathlib import Path

import pytest
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from test_sync_timer import wait_until
from test_web_push import register
from test_workflow_drafts import agent_for, submit, text_of, version_of
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("web_project")


def sent(push_sender: FakePushSender, count: int) -> list[dict]:
    wait_until(lambda: len(push_sender.sent) >= count)
    return [json.loads(payload) for _, payload in push_sender.sent]


def test_a_first_submit_notifies_with_the_file_the_task_and_the_reason(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)
    headers, task_id = agent_for(client)

    assert (
        submit(client, "fresh", text_of(), headers, reason="Adds a review step.").status_code == 201
    )

    [message] = sent(push_sender, 1)
    assert message["kind"] == "draft"
    assert (message["file_id"], message["task_id"]) == ("fresh", task_id)
    assert message["reason"] == "Adds a review step."
    assert "fresh" in message["title"]
    assert f"T-{task_id}" in message["body"]
    assert "Adds a review step." in message["body"]


def test_a_replacing_submit_notifies_again_on_the_same_topic(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)
    headers, _ = agent_for(client)
    submit(client, "fresh", text_of(), headers, reason="First.")
    sent(push_sender, 1)

    assert submit(client, "fresh", text_of(), headers, reason="Second.").status_code == 201

    messages = sent(push_sender, 2)
    assert [m["reason"] for m in messages] == ["First.", "Second."]
    assert len(set(push_sender.topics)) == 1


def test_a_submit_by_the_user_notifies_without_a_task(
    client: TestClient, push_sender: FakePushSender
) -> None:
    register(client)

    assert submit(client, "fresh", text_of()).status_code == 201

    [message] = sent(push_sender, 1)
    assert message["task_id"] is None
    assert "Because." in message["body"]


def test_a_changed_file_submit_notifies(
    client: TestClient, workflows: Path, push_sender: FakePushSender
) -> None:
    register(client)
    write_workflow(workflows, "old", text_of())

    assert submit(client, "old", text_of(), version=version_of(client, "old")).status_code == 201

    assert [m["file_id"] for m in sent(push_sender, 1)] == ["old"]


def test_a_refused_submit_sends_nothing(
    client: TestClient, workflows: Path, push_sender: FakePushSender
) -> None:
    register(client)
    write_workflow(workflows, "taken", text_of())

    assert submit(client, "taken", text_of()).status_code == 409
    assert submit(client, "fresh", "not: [valid").status_code == 422
    assert submit(client, "absent", text_of(), version="x").status_code == 404

    assert push_sender.attempts == []
