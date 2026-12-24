"""Tasks whose `id` and `number` differ, so that code which takes one for the other shows.

In the only Project of a fresh database a Task's number is its id until one is deleted, so a mix-up
would pass every test that leaves them so. These helpers give each Task the id of another as its
number.
"""

from fastapi.testclient import TestClient
from sqlalchemy import text


def rotate_numbers(client: TestClient, project_id: int) -> dict[int, int]:
    """Give each of the Project's Tasks the next one's id as its number, the last the first's, so
    that no Task's number is its id and every number is the id of another Task. Returns the number
    of each, by id. The Project needs two Tasks or more. Its counter is moved past them, so that
    Tasks made afterwards take free numbers.
    """
    with client.app.state.engine.begin() as connection:
        ids = list(
            connection.execute(
                text("SELECT id FROM task WHERE project_id = :p ORDER BY id"), {"p": project_id}
            ).scalars()
        )
        assert len(ids) > 1, "a single Task can only be numbered by its own id"
        numbers = dict(zip(ids, ids[1:] + ids[:1], strict=True))
        # Out of the way first: a number is unique within its Project at every step.
        connection.execute(
            text("UPDATE task SET number = -id WHERE project_id = :p"), {"p": project_id}
        )
        for task_id, number in numbers.items():
            connection.execute(
                text("UPDATE task SET number = :n WHERE id = :id"),
                {"n": number, "id": task_id},
            )
        connection.execute(
            text("UPDATE project SET next_task_number = :n WHERE id = :p"),
            {"n": max(ids) + 1, "p": project_id},
        )
    return numbers
