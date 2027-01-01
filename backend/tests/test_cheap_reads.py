"""What the Desk and a Project's Run summaries say of a Run in every state, and what reading them
costs. The Runs are written to the database as they would stand, which reaches each state without
carrying one out.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import moved
from sqlalchemy import event
from sqlmodel import Session
from test_projects import make_project
from test_tasks import make_task

from cdeck.workflows.models import Attempt, Run, Step

AT = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
GATE = {"id": "ok", "type": "gate", "message": "Merge {{ task.title }}?"}
AGENT = {"id": "build", "type": "agent", "prompt": "Build."}


@pytest.fixture(autouse=True)
def runs_stand_still(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing carries the Runs on while they are read."""
    monkeypatch.setenv("CDECK_RUN_OBSERVER_ENABLED", "false")


def add(client: TestClient, row):
    with Session(client.app.state.engine, expire_on_commit=False) as db:
        db.add(row)
        db.commit()
    return row


def a_run(client: TestClient, task: dict, state: str, **fields) -> Run:
    return add(
        client,
        Run(
            task_id=task["id"],
            workflow_id="w",
            workflow_name="The work",
            workflow={"steps": [AGENT, GATE]},
            task_title=f"{task['title']}, as approved",
            state=state,
            **fields,
        ),
    )


def a_step(client: TestClient, run: Run, position: int, definition: dict, state: str, **fields):
    return add(
        client,
        Step(
            run_id=run.id,
            key=definition["id"],
            position=position,
            type=definition["type"],
            definition=definition,
            state=state,
            started_at=AT,
            **fields,
        ),
    )


def an_attempt(client: TestClient, step: Step, state: str, **fields) -> Attempt:
    return add(
        client,
        Attempt(
            step_id=step.id,
            number=1,
            state=state,
            directory="/nowhere",
            limits={"minutes": 30},
            started_at=AT,
            **fields,
        ),
    )


class Board:
    """A Project with a Task for each state its latest Run can be in."""

    def __init__(self, client: TestClient, tmp_path: Path) -> None:
        self.project = make_project(client, tmp_path, "mine")
        self.tasks: dict[str, dict] = {}
        self.runs: dict[str, Run] = {}
        pid = self.project["id"]
        for name in [
            "queued",
            "running",
            "at_gate",
            "at_join",
            "asking",
            "completed",
            "failed",
            "dropped",
            "cancelled",
            "blocked",
            "done",
            "failed_done",
        ]:
            self.tasks[name] = make_task(client, pid, name)
        parent = self.tasks["at_join"]
        for name in ["child_queued", "child_done"]:
            self.tasks[name] = make_task(client, pid, name, parent_id=parent["id"])
        tasks = self.tasks

        # A Task's earlier Run, which the later one replaces: its place in the Desk is kept.
        a_run(client, tasks["completed"], "failed", finished_at=AT)
        self.runs["queued"] = a_run(client, tasks["queued"], "queued")

        running = self.runs["running"] = a_run(client, tasks["running"], "running")
        a_step(client, running, 0, {**AGENT, "id": "first"}, "succeeded")
        an_attempt(client, a_step(client, running, 1, AGENT, "running"), "running")

        gate = self.runs["at_gate"] = a_run(client, tasks["at_gate"], "at_gate")
        a_step(client, gate, 0, GATE, "waiting")

        join = self.runs["at_join"] = a_run(client, tasks["at_join"], "at_join")
        a_step(client, join, 0, {"id": "wait", "type": "join"}, "running")
        child = self.runs["child_queued"] = a_run(
            client, tasks["child_queued"], "queued", parent_run_id=join.id
        )
        a_step(client, child, 0, AGENT, "waiting", waiting_for="plan_limit", waiting_reset="15:00")
        self.runs["child_done"] = a_run(
            client, tasks["child_done"], "completed", parent_run_id=join.id, finished_at=AT
        )

        asking = self.runs["asking"] = a_run(client, tasks["asking"], "asking")
        an_attempt(
            client,
            a_step(client, asking, 0, AGENT, "waiting"),
            "succeeded",
            questions="Which?",
            finished_at=AT,
        )

        done = self.runs["completed"] = a_run(
            client, tasks["completed"], "completed", finished_at=AT, issue_edit_note="Edited."
        )
        a_step(client, done, 0, AGENT, "succeeded")

        failed = self.runs["failed"] = a_run(client, tasks["failed"], "failed", finished_at=AT)
        a_step(client, failed, 0, AGENT, "failed")
        self.runs["dropped"] = a_run(
            client,
            tasks["dropped"],
            "cancelled",
            finished_at=AT,
            cancelled_by="blocker_dropped",
            dropped_blocker_id=999,
            dropped_blocker_number=99,
            dropped_blocker_title="Gone",
        )
        self.runs["cancelled"] = a_run(
            client, tasks["cancelled"], "cancelled", finished_at=AT, cancelled_by="user"
        )
        response = client.post(
            f"/api/tasks/{tasks['blocked']['id']}/blockers",
            json={"blocker_id": tasks["queued"]["id"]},
        )
        assert response.is_success, response.text
        self.runs["blocked"] = a_run(client, tasks["blocked"], "queued")

        for name, state in [("done", "completed"), ("failed_done", "failed")]:
            moved(client, tasks[name]["id"], "done")
            self.runs[name] = a_run(client, tasks[name], state, finished_at=AT)


@contextmanager
def queries(client: TestClient) -> Iterator[list[str]]:
    seen: list[str] = []

    def note(connection, cursor, statement: str, *rest) -> None:
        seen.append(statement)

    event.listen(client.app.state.engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(client.app.state.engine, "before_cursor_execute", note)


def summaries(client: TestClient, project: dict) -> list[dict]:
    response = client.get(f"/api/projects/{project['id']}/run-summaries")
    assert response.status_code == 200, response.text
    return response.json()


def test_run_summaries_of_a_run_in_every_state(client: TestClient, tmp_path: Path) -> None:
    board = Board(client, tmp_path)

    found = summaries(client, board.project)

    # In the order the Tasks first had a Run, though `completed`'s latest Run is a later one.
    assert [s["run_id"] for s in found] == [
        board.runs[name].id
        for name in [
            "completed",
            "queued",
            "running",
            "at_gate",
            "at_join",
            "child_queued",
            "child_done",
            "asking",
            "failed",
            "dropped",
            "cancelled",
            "blocked",
            "done",
            "failed_done",
        ]
    ]
    by_name = {name: s for s in found for name, r in board.runs.items() if r.id == s["run_id"]}
    assert {n: (s["state"], s["step_key"], s["queued_for"]) for n, s in by_name.items()} == {
        "completed": ("completed", "build", None),
        "queued": ("queued", None, None),
        "running": ("running", "build", None),
        "at_gate": ("at_gate", "ok", None),
        "at_join": ("at_join", "wait", None),
        "child_queued": ("queued", "build", "plan_limit"),
        "child_done": ("completed", None, None),
        "asking": ("asking", "build", None),
        "failed": ("failed", "build", None),
        "dropped": ("cancelled", None, None),
        "cancelled": ("cancelled", None, None),
        "blocked": ("queued", None, "task_blocked"),
        "done": ("completed", None, None),
        "failed_done": ("failed", None, None),
    }
    queued = board.tasks["queued"]
    assert by_name["blocked"]["held_by"] == [
        {"id": queued["id"], "number": queued["number"], "title": "queued", "state": "open"}
    ]
    assert by_name["completed"] == {
        "task_id": board.tasks["completed"]["id"],
        "task_number": board.tasks["completed"]["number"],
        "run_id": board.runs["completed"].id,
        "workflow_name": "The work",
        "state": "completed",
        "step_key": "build",
        "queued_for": None,
        "queued_reset": None,
        "held_by": [],
        "finished_at": "2027-01-01T12:00:00Z",
        "parent_run_id": None,
        "child_run_count": 0,
        "issue_edit_note": "Edited.",
    }
    assert by_name["child_queued"]["queued_reset"] == "15:00"
    assert by_name["child_queued"]["parent_run_id"] == board.runs["at_join"].id
    assert by_name["at_join"]["child_run_count"] == 2


def test_the_queries_for_run_summaries_do_not_grow_with_the_runs(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")

    def another(title: str) -> None:
        a_step(
            client,
            a_run(client, make_task(client, project["id"], title), "running"),
            0,
            AGENT,
            "running",
        )

    another("one")
    with queries(client) as for_one:
        assert len(summaries(client, project)) == 1
    for n in range(5):
        another(f"more {n}")
    with queries(client) as for_six:
        assert len(summaries(client, project)) == 6

    assert len(for_six) == len(for_one)


def test_the_desk_of_a_run_in_every_state(client: TestClient, tmp_path: Path) -> None:
    board = Board(client, tmp_path)

    desk = client.get("/api/desk").json()

    def names(items: list[dict]) -> list[str]:
        return [name for i in items for name, r in board.runs.items() if r.id == i["run_id"]]

    assert names(desk["needs_you"]) == ["at_gate", "asking", "failed", "dropped"]
    assert names(desk["in_progress"]) == ["queued", "running", "at_join", "blocked"]
    assert names(desk["to_review"]) == ["completed"]
    at_gate, asking, failed, dropped = desk["needs_you"]
    assert (at_gate["step_key"], at_gate["needs_you_since"]) == ("ok", "2027-01-01T12:00:00Z")
    assert (asking["has_questions"], asking["needs_you_since"]) == (True, "2027-01-01T12:00:00Z")
    assert (failed["state"], failed["step_key"]) == ("failed", "build")
    assert (
        dropped["dropped_blocker_id"],
        dropped["dropped_blocker_number"],
        dropped["dropped_blocker_title"],
    ) == (999, 99, "Gone")
    queued, running, at_join, blocked = desk["in_progress"]
    assert (queued["queued_for"], queued["step_key"]) == (None, None)
    assert running["attempt_started_at"] == "2027-01-01T12:00:00Z"
    assert running["time_limit_minutes"] == 30
    child = board.tasks["child_queued"]
    assert at_join["children"][0] == {
        "run_id": board.runs["child_queued"].id,
        "task_id": child["id"],
        "task_number": child["number"],
        "task_title": "child_queued, as approved",
        "state": "queued",
        "step_key": "build",
        "queued_for": "plan_limit",
    }
    assert [(c["state"], c["step_key"]) for c in at_join["children"][1:]] == [("completed", None)]
    assert (blocked["queued_for"], [h["title"] for h in blocked["held_by"]]) == (
        "task_blocked",
        ["queued"],
    )
    assert desk["to_review"][0]["step_key"] == "build"
    assert desk["to_review"][0]["task_title"] == "completed, as approved"


def test_the_desk_loads_no_run_that_is_completed_with_its_task_done(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "Finished")
    a_run(client, task, "completed")
    moved(client, task["id"], "done")

    with queries(client) as seen:
        client.get("/api/desk")

    # One read finds the latest Runs the Desk may show; there is none, so no Step is asked for.
    assert not [q for q in seen if "FROM step" in q]
