"""The Task cdeck makes of each deferred finding when its Run ends (T-1161). A Project with no git
repository, no GitHub and no tests.
"""

from pathlib import Path

import pytest
import test_repeat_steps
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatched, finished, get_run, retry_run
from test_findings import agent, finding, gives, review
from test_projects import make_project
from test_repeat_steps import flow, returns
from test_tasks import board, make_task
from workflow_helpers import write_workflow

from cdeck.board import tasks as board_tasks

check = test_repeat_steps.check  # the fixture

GATE = {"id": "ship", "type": "gate", "message": "Ship?", "answers": ["go", "no"]}
# Its output lacks what it must have until the stand-in Agent returns it.
STUCK = {
    "id": "after",
    "type": "agent",
    "changes_files": False,
    "prompt": "Go on.",
    "output": {"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
}


def deferred(number: int = 1, **more) -> dict:
    """An older fault that is not dangerous, deferred."""
    return (
        finding(
            number,
            grade="other",
            basis="wrong_behaviour",
            state="deferred",
            older=True,
            title=f"Dates are off ({number})",
            problem="They print in the server's zone.",
            trigger="A reader in another zone",
            path="render() takes the server's clock",
            outcome="The day is wrong",
            reason="Older than this change.",
        )
        | more
    )


def setup(client: TestClient, tmp_path: Path, workflows: Path, steps: list[dict]):
    project = make_project(client, tmp_path, "ledger")
    write_workflow(workflows, "flow", flow(steps, project="ledger"))
    return project, make_task(client, project["id"], "Sum the ledger")


def ran(client: TestClient, task: dict) -> dict:
    return finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)


def made(client: TestClient, project: dict, origin: dict, *others: dict) -> list[dict]:
    """The Tasks of the Project beyond those the test made itself."""
    mine = {origin["id"], *(t["id"] for t in others)}
    columns = board(client, project["id"])
    every = ("now", "next", "later", "done", "intake")
    return [t for c in every for t in columns[c] if t["id"] not in mine]


def read(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def linked(run: dict) -> list[dict | None]:
    return [f["task"] for one in run["findings"] for f in one["findings"]]


def test_a_completed_run_makes_a_task_of_each_deferred_finding(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review()])
    returns(
        claude,
        gives(deferred(1), finding(2, state="fixed"), deferred(3, older=False), verdict="clean"),
    )

    run = ran(client, origin)

    assert run["state"] == "completed", run
    older, newer = sorted(made(client, project, origin), key=lambda t: t["title"])
    assert (older["title"], newer["title"]) == ("Dates are off (1)", "Dates are off (3)")
    task = read(client, older)
    assert (task["column"], task["parent_id"], task["kind"]) == ("intake", None, None)
    assert task["taken_on_at"] is None
    assert [(label["name"], label["origin"]) for label in task["labels"]] == [
        ("needs-triage", "cdeck")
    ]
    assert older["blocked_by"] == []
    assert [b["id"] for b in newer["blocked_by"]] == [origin["id"]]
    for said in (
        f"T-{origin['number']}",
        f"R-{run['id']}",
        "They print in the server's zone.",
        "lib/total.kt:7",
        "A reader in another zone",
        "render() takes the server's clock",
        "The day is wrong",
        "Older than this change.",
    ):
        assert said in task["body"]
    assert client.get(f"/api/tasks/{older['id']}/runs").json() == []
    assert linked(get_run(client, run["id"])) == [
        {"id": older["id"], "number": older["number"], "covers": False},
        None,
        {"id": newer["id"], "number": newer["number"], "covers": False},
    ]


def test_a_failed_and_retried_run_makes_each_task_once_also_after_it_is_deleted(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), STUCK])
    returns(claude, gives(deferred(1), deferred(2), verdict="clean"), {})

    run = ran(client, origin)

    assert run["state"] == "failed", run
    first, second = sorted(made(client, project, origin), key=lambda t: t["title"])
    assert client.delete(f"/api/tasks/{second['id']}").status_code == 204

    returns(claude, {"ok": True})
    assert retry_run(client, run["id"]).status_code == 200
    run = finished(client, run["id"])

    assert run["state"] == "completed", run
    assert [t["id"] for t in made(client, project, origin)] == [first["id"]]
    assert linked(run) == [{"id": first["id"], "number": first["number"], "covers": False}, None]


@pytest.mark.parametrize("by", ["cancel", "finishing its Task"])
def test_a_cancelled_run_makes_its_tasks(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, by: str
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(deferred(1), verdict="clean"))
    run = ran(client, origin)
    assert run["state"] == "at_gate", run
    assert made(client, project, origin) == []

    if by == "cancel":
        assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    else:
        moved(client, origin["id"], "done")

    assert get_run(client, run["id"])["state"] == "cancelled"
    assert [t["title"] for t in made(client, project, origin)] == ["Dates are off (1)"]


def test_a_run_ends_with_all_its_tasks_or_not_at_all(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(deferred(1), deferred(2), verdict="clean"))
    run = ran(client, origin)
    add = board_tasks.add_task
    calls: list[str] = []

    def stops_after_the_first(*args, **kwargs):
        calls.append(args[2])
        if len(calls) == 2:
            raise RuntimeError("cdeck stops here")  # as a crash: nothing catches it
        return add(*args, **kwargs)

    monkeypatch.setattr(board_tasks, "add_task", stops_after_the_first)
    with pytest.raises(RuntimeError):
        client.post(f"/api/runs/{run['id']}/cancel")

    assert get_run(client, run["id"])["state"] == "at_gate"
    assert made(client, project, origin) == []

    monkeypatch.setattr(board_tasks, "add_task", add)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    assert len(made(client, project, origin)) == 2


def test_a_finding_an_unfinished_task_covers_makes_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    covering = make_task(client, project["id"], "Time zones")
    bare = make_task(client, project["id"], "Time zones again")
    done = make_task(client, project["id"], "Once fixed")
    moved(client, done["id"], "done")
    returns(
        claude,
        gives(
            deferred(1, covered_by=f"T-{covering['number']}"),
            deferred(2, covered_by=str(bare["number"])),
            deferred(3, covered_by=f"T-{done['number']}"),
            deferred(4, covered_by="T-999"),
            deferred(5, covered_by=f"#{covering['number']}"),
            deferred(6, covered_by="T-99999999999999999999"),
            verdict="clean",
        ),
    )
    run = ran(client, origin)
    link = {"id": covering["id"], "number": covering["number"], "covers": True}
    # Already while the Run goes on, the covering Task is linked, and a finished one is not.
    assert linked(run)[0] == link
    assert linked(run)[2] is None

    client.post(f"/api/runs/{run['id']}/cancel")

    others = made(client, project, origin, covering, bare, done)
    assert sorted(t["title"] for t in others) == [f"Dates are off ({n})" for n in (3, 4, 5, 6)]
    moved(client, covering["id"], "done")  # it goes on being the one that covered it
    assert linked(get_run(client, run["id"]))[0] == link


def test_the_runs_own_task_never_covers_a_finding(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(deferred(1, covered_by=f"T-{origin['number']}"), verdict="clean"))
    run = ran(client, origin)
    assert linked(run) == [None]

    client.post(f"/api/runs/{run['id']}/cancel")

    assert [t["title"] for t in made(client, project, origin)] == ["Dates are off (1)"]


def test_deleting_the_runs_task_makes_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(deferred(1), verdict="clean"))
    assert ran(client, origin)["state"] == "at_gate"

    assert client.delete(f"/api/tasks/{origin['id']}").status_code == 204

    assert made(client, project, origin) == []


def test_a_workflow_without_the_key_makes_no_task(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [agent("a", "Work.")])
    returns(claude, {})

    assert ran(client, origin)["state"] == "completed"
    assert made(client, project, origin) == []


def test_the_task_of_a_deferred_finding_says_which_task_it_came_from(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review()])
    returns(claude, gives(deferred(1), verdict="clean"))

    ran(client, origin)

    [task] = made(client, project, origin)
    assert task["source"] == f"Finding from T-{origin['number']}"
    assert read(client, origin)["source"] is None
