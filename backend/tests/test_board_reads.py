"""What reading a Board, or one Task, costs and answers when there is much on it (T-1272)."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session
from test_blockers import block
from test_projects import make_project
from test_tasks import make_task

from cdeck.board.models import Task
from cdeck.workflows.models import Run

COLUMNS = ("intake", "now", "next", "later", "done")


def put(client: TestClient, task_id: int, **values) -> None:
    """Store what the routes would not let a test arrange in one go."""
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id)
        for name, value in values.items():
            setattr(task, name, value)
        db.add(task)
        db.commit()


def add_run(client: TestClient, task_id: int, state: str) -> None:
    with Session(client.app.state.engine) as db:
        db.add(
            Run(
                task_id=task_id,
                workflow_id="small",
                workflow_name="Small",
                workflow={},
                task_title="t",
                state=state,
            )
        )
        db.commit()


def family(client: TestClient, project_id: int, column: str) -> dict[str, int]:
    """A Parent Task in `column` with two Child Tasks, one of them with Runs and Blocked by a
    Task of its own.
    """
    parent = make_task(client, project_id, f"parent in {column}")["id"]
    blocker = make_task(client, project_id, f"blocker for {column}")["id"]
    child = make_task(client, project_id, f"child in {column}", parent_id=parent)["id"]
    other = make_task(client, project_id, f"other child in {column}", parent_id=parent)["id"]
    assert block(client, child, blocker).status_code == 200
    add_run(client, child, "failed")
    add_run(client, child, "at_gate")
    finished = {"finished_at": datetime(2027, 1, 1, tzinfo=UTC)} if column == "done" else {}
    put(client, parent, column=column, **finished)
    if column in ("intake", "done"):
        put(client, child, column=column, **finished)
        put(client, other, column=column, **finished)
    return {"parent": parent, "blocker": blocker, "child": child, "other": other}


@contextmanager
def counted_queries(client: TestClient) -> Iterator[list[str]]:
    statements: list[str] = []

    def count(connection, cursor, statement, *rest) -> None:
        statements.append(statement)

    engine = client.app.state.engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", count)


def queries_of(client: TestClient, path: str) -> int:
    with counted_queries(client) as statements:
        response = client.get(path)
    assert response.status_code == 200, response.text
    return len(statements)


@pytest.mark.parametrize("query", ["", "?with_children=true"])
def test_a_board_takes_no_more_queries_for_more_columns_or_cards(
    client: TestClient, tmp_path: Path, query: str
) -> None:
    project = make_project(client, tmp_path)
    elsewhere = make_project(client, tmp_path, "beta")
    path = f"/api/projects/{project['id']}/board{query}"
    family(client, project["id"], "intake")
    one_column = queries_of(client, path)

    for column in COLUMNS[1:]:
        family(client, project["id"], column)
    every_column = queries_of(client, path)
    for column in COLUMNS:
        for _ in range(3):
            family(client, project["id"], column)
        family(client, elsewhere["id"], "now")
    many_cards = queries_of(client, path)

    assert every_column == one_column
    assert many_cards == one_column


def test_reading_a_task_takes_no_more_queries_for_more_child_tasks(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    parent = family(client, project["id"], "intake")["parent"]
    two_children = queries_of(client, f"/api/tasks/{parent}")

    for n in range(5):
        child = make_task(client, project["id"], f"more {n}")["id"]
        add_run(client, child, "failed")
        put(client, child, column="intake", parent_id=parent)

    assert queries_of(client, f"/api/tasks/{parent}") == two_children


def test_a_card_says_the_same_as_its_task(client: TestClient, tmp_path: Path, session_host) -> None:
    project = make_project(client, tmp_path)
    elsewhere = make_project(client, tmp_path, "beta")
    made = {column: family(client, project["id"], column) for column in COLUMNS}
    abroad = family(client, elsewhere["id"], "now")
    holder = made["next"]["blocker"]
    session_host.open(holder)
    claimed = client.post(
        f"/api/tasks/{made['later']['parent']}/claim",
        headers={"X-Cdeck-Session": str(holder), "X-Cdeck-Author": "agent"},
    )
    assert claimed.status_code == 200, claimed.text

    board = client.get(f"/api/projects/{project['id']}/board").json()

    for column in COLUMNS:
        ids = [card["id"] for card in board[column]]
        assert made[column]["parent"] in ids
        for card in board[column]:
            name = card.pop("project_name", None)
            if column == "now":
                assert name == ("beta" if card["id"] == abroad["parent"] else "alpha")
            assert card == client.get(f"/api/tasks/{card['id']}").json()
    assert abroad["parent"] in [card["id"] for card in board["now"]]
    card = next(c for c in board["later"] if c["id"] == made["later"]["parent"])
    assert card["claim"]["holder_task_id"] == holder
    assert [c["latest_run_state"] for c in card["children"]] == ["at_gate", None]
    assert card["blocked_child_ids"] == [made["later"]["child"]]
    assert card["inside"]["needs_you"] == 1
    assert board["blocked_total"] == 3  # Done and Intake have none
