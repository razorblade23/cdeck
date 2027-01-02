"""A Child Run has its Parent Run's Priority, whatever the Child Task's own Track says (ADR-0087).

The Project sorts its work by Kinds and Tracks of its own, and the Child Runs are begun with Run
children.
"""

from pathlib import Path

import pytest
import stand_in_claude
from run_helpers import dispatched, finished, get_run
from sqlalchemy import event
from sqlmodel import Session
from test_delegate_steps import (
    CHILD,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
)
from test_projects import make_project
from test_queue_order import limit, queue_of, ranked, started_order, task_of_kind
from test_run_children import BUILT, begin, family, plan_of
from track_helpers import assess, project_of
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.board import priority
from cdeck.workflows.models import Run


@pytest.fixture
def project(client, tmp_path: Path, workflows: Path) -> dict:
    found = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "child", CHILD)
    ranked(client, found["id"])
    # Run children leaves out a Child Task whose Track is a person's work.
    rules = project_of(client, found["id"])["tracks"]
    for each in rules[1:-1]:
        each["workflow"] = "child"
    response = client.patch(f"/api/projects/{found['id']}", json={"tracks": rules})
    assert response.status_code == 200, response.text
    return updated(client, found["id"], parallel_sessions=True)


def queued(client, task_id: int) -> dict:
    """A Queued Run of the file-changing Workflow, which the Child Runs compete with."""
    limit(client, 0)
    run = dispatched(client, task_id, "child")
    assert run["state"] == "queued"
    return run


def run_children(client, parent: dict) -> list[dict]:
    """Run the Parent Task's children, with no place for any of them yet."""
    limit(client, 0)
    response = begin(client, parent["id"], plan_of(client, parent["id"]))
    assert response.status_code in (200, 201), response.text
    parent_run = finished(client, response.json()["id"])
    return children_of(client, parent_run)


def test_child_runs_of_an_urgent_parent_go_ahead_of_older_high_and_normal_runs(
    client, project: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, **BUILT)
    parent, (untriaged, low) = family(client, project, None, None)
    assert assess(client, parent["id"], "recall").status_code == 200
    assert assess(client, low["id"], "leaflet").status_code == 200
    high = queued(client, task_of_kind(client, project["id"], "repair"))
    normal = queued(client, task_of_kind(client, project["id"], "order"))

    first, second = run_children(client, parent)

    expected = [first["id"], second["id"], high["id"], normal["id"]]
    assert queue_of(client, project["id"]) == expected
    listed = client.get(f"/api/projects/{project['id']}/runs").json()
    levels = {r["run_id"]: r["priority"] for r in listed}
    assert (levels[first["id"]], levels[second["id"]]) == ("urgent", "urgent")
    limit(client, 1)
    assert started_order(client, [high, normal, first, second]) == expected


def test_a_run_begun_by_hand_on_a_child_task_has_the_child_tasks_own_priority(
    client, project: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, **BUILT)
    parent, (low,) = family(client, project, None)
    assert assess(client, parent["id"], "recall").status_code == 200
    assert assess(client, low["id"], "leaflet").status_code == 200
    normal = queued(client, task_of_kind(client, project["id"], "order"))
    by_hand = queued(client, low["id"])
    high = queued(client, task_of_kind(client, project["id"], "repair"))

    expected = [high["id"], normal["id"], by_hand["id"]]
    assert queue_of(client, project["id"]) == expected
    limit(client, 1)
    assert started_order(client, [normal, by_hand, high]) == expected


def test_an_urgent_child_run_waiting_for_the_one_it_builds_on_holds_back_no_other_run(
    client, project: dict, claude: Path
) -> None:
    broken = {"lines": [stand_in_claude.init()], "exit_code": 1}
    stand_in_claude.script(claude, sequence=[broken, BUILT])
    parent, _ = family(client, project, None, 0)
    assert assess(client, parent["id"], "recall").status_code == 200
    first, second = run_children(client, parent)
    limit(client, 1)
    client.app.state.runs.look()
    assert finished(client, first["id"])["state"] == "failed"
    assert get_run(client, second["id"])["queued_for"] == "blocker"

    newer = dispatched(client, task_of_kind(client, project["id"], None), "child")

    assert newer["state"] != "queued"
    assert get_run(client, second["id"])["queued_for"] == "blocker"
    finished(client, newer["id"])


@pytest.mark.parametrize("lost", ["parent_run", "parent_task"])
def test_the_child_tasks_own_track_decides_where_the_parent_cant_be_read(
    client, project: dict, lost: str
) -> None:
    parent, (low,) = family(client, project, None)
    assert assess(client, parent["id"], "recall").status_code == 200
    assert assess(client, low["id"], "leaflet").status_code == 200
    older = queued(client, task_of_kind(client, project["id"], "order"))
    [child] = run_children(client, parent)
    assert queue_of(client, project["id"]) == [child["id"], older["id"]]

    # No request leaves a Child Run like this: only a damaged database does.
    with Session(client.app.state.engine) as db:
        stored = db.get(Run, child["id"])
        if lost == "parent_run":
            stored.parent_run_id = 999_999
        else:
            db.get(Run, stored.parent_run_id).task_id = 999_999
        db.commit()

    assert queue_of(client, project["id"]) == [older["id"], child["id"]]


def test_the_parent_runs_are_loaded_in_a_fixed_number_of_queries(client, project: dict) -> None:
    children = []
    for _ in range(3):
        parent, _kids = family(client, project, None, None)
        assert assess(client, parent["id"], "recall").status_code == 200
        children += run_children(client, parent)
    engine = client.app.state.engine
    statements: list[str] = []

    def note(conn, cursor, statement, *args) -> None:
        statements.append(statement)

    def queries(run_ids: list[int]) -> tuple[int, set]:
        with Session(engine) as db:
            runs = [db.get(Run, run_id) for run_id in run_ids]
            statements.clear()
            event.listen(engine, "before_cursor_execute", note)
            try:
                given = priority.of_runs(db, runs)
            finally:
                event.remove(engine, "before_cursor_execute", note)
        return len(statements), {g.priority for g in given.values()}

    assert queries([children[0]["id"]]) == (3, {"urgent"})
    assert queries([c["id"] for c in children]) == (3, {"urgent"})
