"""The words of a suggestion (ADR-0089): the question the Card and the Desk show, as the server
gives it, and the Notification, which says the same.
"""

from pathlib import Path

import pytest
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from test_close_suggestion import said, says, suggesting, triage
from test_intake import read
from test_run_notifications import sent
from test_tasks import make_task
from test_web_push import register


@pytest.mark.parametrize(
    ("value", "how_many", "question"),
    [
        ("duplicate", 1, "Duplicate of T-{first}?"),
        ("duplicate", 3, "Duplicate of T-{first} and 2 more?"),
        ("already_done", 1, "Already done?"),
        ("not_worth_doing", 0, "Not worth doing?"),
        ("blocked", 1, "Blocked by T-{first}?"),
        ("blocked", 2, "Blocked by T-{first} and 1 more?"),
    ],
)
def test_the_notification_says_the_same_words_as_the_card(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
    value: str,
    how_many: int,
    question: str,
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    others = [make_task(client, project["id"], f"Other {n}") for n in range(how_many)]
    says(claude, said(value, *[other["number"] for other in others]))
    register(client)

    run = triage(client, task)

    expected = question.format(first=others[0]["number"] if others else None)
    assert run["suggestion"]["question"] == expected
    assert read(client, task["id"])["suggestion"]["question"] == expected
    [item] = client.get("/api/desk").json()["needs_you"]
    assert item["suggestion"]["question"] == expected
    [message] = [m for m in sent(push_sender) if m["event"] == "gate"]
    assert message["text"] == expected
    assert message["body"] == f"{expected}\n{project['name']}"
    # Answered in cdeck, like any Gate cdeck adds (ADR-0051).
    assert "answers" not in message and "step_id" not in message


def test_related_tasks_that_are_gone_are_not_named(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    first, second = [make_task(client, project["id"], name) for name in ("First", "Second")]
    says(claude, said("duplicate", first["number"], second["number"]))
    run = triage(client, task)

    assert client.delete(f"/api/tasks/{first['id']}").is_success
    asked = read(client, task["id"])["suggestion"]["question"]
    assert asked == f"Duplicate of T-{second['number']}?"

    assert client.delete(f"/api/tasks/{second['id']}").is_success
    assert client.get(f"/api/runs/{run['id']}").json()["suggestion"]["question"] == "Duplicate?"
