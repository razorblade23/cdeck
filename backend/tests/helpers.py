"""Requests that tests in several modules make."""

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from httpx2 import Response
from intake_helpers import sync_and_take_on
from test_sync import REPO
from test_tasks import board

from cdeck.session_host import SessionHost


def move(client: TestClient, task_id: int, column: str, position: int = 99) -> Response:
    """Ask to move a Task; the default position is the bottom of any Column the tests fill."""
    return client.post(f"/api/tasks/{task_id}/move", json={"column": column, "position": position})


def moved(client: TestClient, task_id: int, column: str, position: int = 99) -> dict:
    """Move a Task, which must succeed."""
    response = move(client, task_id, column, position)
    assert response.status_code == 200, response.text
    return response.json()


def live_ids(host: SessionHost) -> list[int]:
    """The ids of the Tasks with a live Session, as the Session host lists them."""
    return sorted(s.task_id for s in host.live_sessions())


def link(client: TestClient, task_id: int, number: int) -> Response:
    return client.post(f"/api/tasks/{task_id}/link", json={"issue_number": number})


def sync_later_by_number(client: TestClient, project_id: int) -> dict[int, dict]:
    """Sync and take on what arrived, then the Tasks in Later by issue number."""
    sync_and_take_on(client, project_id)
    return {t["issue_number"]: t for t in board(client, project_id)["later"]}


def open_and_sync(
    client: TestClient, github: FakeGitHub, project: dict, *numbers: int
) -> list[dict]:
    """Open the Issues, sync, and return their Linked Tasks in the order given."""
    for number in numbers:
        github.open_issue(REPO, number, f"issue {number}")
    tasks = sync_later_by_number(client, project["id"])
    return [tasks[number] for number in numbers]
