"""For tests that only need the Tasks Sync or an Agent made to be on the Board. It imports no test
module, so any may import it.
"""

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from cdeck.board import tasks
from cdeck.board.models import Task


def take_on_all(client: TestClient) -> None:
    """Take on every Task in Intake, without Triage: each goes to the bottom of Later, or becomes
    Open under its Parent Task, in Intake's order. Nothing else happens, so no request to GitHub
    is made.
    """
    with Session(client.app.state.engine) as db:
        query = select(Task).where(Task.column == "intake")
        for task in db.exec(query.order_by(col(Task.position), col(Task.id))).all():
            tasks.place_task(db, task, "later")
        db.commit()


def sync_and_take_on(client: TestClient, project_id: int) -> dict:
    """Sync, then take on what arrived; returns what the Sync answered."""
    response = client.post(f"/api/projects/{project_id}/sync")
    assert response.status_code == 200, response.text
    take_on_all(client)
    return response.json()
