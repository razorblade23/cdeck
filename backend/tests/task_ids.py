"""Making a deleted Task's id come back, as it can after a restored older database."""

from fastapi.testclient import TestClient
from sqlalchemy import text


def forget_the_task_sequence(client: TestClient) -> None:
    """Make SQLite forget the highest id it gave a Task, so the next Task takes the freed id.

    Task ids are AUTOINCREMENT, so a deleted Task's id is never given out again. The guards that
    keep a new Task with a reused id from inheriting the old one's session stay in the code, as a
    restored older database can still lead to a reused id; call this after the delete.
    """
    with client.app.state.engine.begin() as connection:
        connection.execute(text("DELETE FROM sqlite_sequence WHERE name = 'task'"))
