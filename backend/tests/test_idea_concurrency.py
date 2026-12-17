"""Changes made to an Idea while it is being promoted.

Requests here overlap, so the app runs on a database file: an in-memory database has one
connection, which concurrent requests would share.
"""

from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from test_ideas import capture, inbox
from test_projects import make_project
from test_promote import promote
from test_start_concurrency import Meanwhile
from test_tasks import board, titles

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        yield client


def during_promotion(client: TestClient, request: Callable[[], Response]) -> Meanwhile:
    """Have `request` start once the next promotion has written a Task but is not yet saved.

    Promoting calls no adapter a test could step in through, so this watches the database.
    """
    meanwhile = Meanwhile(request, held_back=True)
    pending = [meanwhile]

    def after_statement(conn, cursor, statement: str, *args) -> None:
        if pending and statement.startswith("INSERT INTO task "):
            pending.pop()()

    event.listen(client.app.state.engine, "after_cursor_execute", after_statement)
    return meanwhile


def test_a_drop_made_while_an_idea_is_being_promoted_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "x", project_id=project["id"])
    drop = during_promotion(client, lambda: client.post(f"/api/ideas/{idea['id']}/drop"))

    promoted = promote(client, idea["id"], [{"title": "x"}])

    assert promoted.status_code == 200, promoted.text
    refused = drop.response()
    assert drop.got_through is False
    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "idea_not_open"
    assert inbox(client) == []
    assert titles(board(client, project["id"])["later"]) == ["x"]
    # The refusal holds nothing, so the next change goes through, and finds the Idea promoted.
    later_edit = client.patch(f"/api/ideas/{idea['id']}", json={"text": "y"})
    assert later_edit.status_code == 200, later_edit.text
    assert later_edit.json()["state"] == "promoted"


def test_an_edit_made_while_an_idea_is_being_promoted_waits_and_keeps_both_changes(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "before", project_id=project["id"])
    edit = during_promotion(
        client, lambda: client.patch(f"/api/ideas/{idea['id']}", json={"text": "after"})
    )

    promoted = promote(client, idea["id"], [{"title": "x"}])

    assert promoted.status_code == 200, promoted.text
    edited = edit.response()
    assert edit.got_through is False
    assert edited.status_code == 200, edited.text
    assert (edited.json()["text"], edited.json()["state"]) == ("after", "promoted")
    # The edit was made to the saved Idea, so it is the later of the two changes.
    assert datetime.fromisoformat(edited.json()["updated_at"]) > datetime.fromisoformat(
        promoted.json()["idea"]["updated_at"]
    )
    assert titles(board(client, project["id"])["later"]) == ["x"]
