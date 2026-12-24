"""A Run waiting for its Task's blockers is Cancelled when a blocker is dropped (ADR-0039): in Done
as `wontfix`, whichever came first and whoever did it.
"""

from pathlib import Path

from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from run_helpers import dispatched, get_run
from sqlmodel import Session
from test_blockers import block, pair
from test_parent_finishing import SPEC, move_with
from test_run_notifications import sent
from test_sync import REPO, sync
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

from cdeck.board import labels
from cdeck.board.authors import Author
from cdeck.workflows.models import Run

GATE = (
    "version: 1\nprojects: [p]\nsteps:\n  - id: ask\n    type: gate\n    message: Go?\n"
    "    answers: [go, no]\n"
)
AGENT = {"X-Cdeck-Author": "agent"}


def label(client: TestClient, task_id: int, name: str = "wontfix") -> None:
    assert client.post(f"/api/tasks/{task_id}/labels", json={"name": name}).status_code == 200


def dropped(run: dict, blocker_id: int, title: str) -> bool:
    return (
        run["state"] == "cancelled"
        and run["cancelled_by"] == "blocker_dropped"
        and run["dropped_blocker_id"] == blocker_id
        and run["dropped_blocker_title"] == title
    )


def finish_wontfix(client: TestClient, task_id: int, run: dict):
    """Finish the Task as `wontfix`, answering that the Run waiting for it is Cancelled."""
    body = {"wontfix": True, "runs_answered": [run["id"]]}
    return client.post(f"/api/tasks/{task_id}/finish", json=body)


def waiting(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[int, int, int, dict]:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    return pid, task_id, blocker_id, dispatched(client, task_id, "go")


def test_moving_a_wontfix_blocker_to_done_cancels_the_waiting_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)
    label(client, blocker_id)

    response = move_with(client, blocker_id, "done", runs_answered=[run["id"]])

    assert response.status_code == 200, response.text
    assert dropped(get_run(client, run["id"]), blocker_id, "first")


def test_giving_wontfix_to_a_blocker_in_done_cancels_the_waiting_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    block(client, task_id, make_task(client, pid, "still open")["id"])
    moved(client, blocker_id, "done")
    assert get_run(client, run["id"])["state"] == "queued"  # the other blocker holds it

    answered = {"name": "wontfix", "runs_answered": [run["id"]]}
    assert client.post(f"/api/tasks/{blocker_id}/labels", json=answered).status_code == 200

    assert dropped(get_run(client, run["id"]), blocker_id, "first")


def test_a_finish_as_wontfix_by_you_cancels_the_waiting_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)

    done = finish_wontfix(client, blocker_id, run)

    assert done.status_code == 200, done.text
    assert dropped(get_run(client, run["id"]), blocker_id, "first")


def test_a_blocker_finished_as_wontfix_with_its_parent_cancels_the_waiting_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, _, _ = waiting(client, tmp_path, workflows)
    parent = make_task(client, pid, "spec")
    child = make_task(client, pid, "ticket", parent_id=parent["id"])
    other = make_task(client, pid, "waits for the ticket")
    block(client, other["id"], child["id"])
    run = dispatched(client, other["id"], "go")

    moved_up = move_with(client, parent["id"], "done", **SPEC, runs_answered=[run["id"]])
    assert moved_up.status_code == 200, moved_up.text

    assert dropped(get_run(client, run["id"]), child["id"], "ticket")


def test_an_issue_closed_as_not_planned_cancels_the_waiting_run(
    client: TestClient, github: FakeGitHub, project: dict, workflows: Path
) -> None:
    [blocker] = open_and_sync(client, github, project, 1)
    task = make_task(client, project["id"], "waits")
    block(client, task["id"], blocker["id"])
    write_workflow(workflows, "go", GATE.replace("[p]", f"[{project['name']}]"))
    run = dispatched(client, task["id"], "go")
    github.close_issue(REPO, 1, "not_planned")

    sync(client, project["id"])

    assert dropped(get_run(client, run["id"]), blocker["id"], blocker["title"])


def test_an_issue_closed_as_completed_cancels_nothing(
    client: TestClient, github: FakeGitHub, project: dict, workflows: Path
) -> None:
    [blocker] = open_and_sync(client, github, project, 1)
    task = make_task(client, project["id"], "waits")
    block(client, task["id"], blocker["id"])
    write_workflow(workflows, "go", GATE.replace("[p]", f"[{project['name']}]"))
    run = dispatched(client, task["id"], "go")
    github.close_issue(REPO, 1, "completed")

    sync(client, project["id"])

    assert get_run(client, run["id"])["state"] != "cancelled"


def test_an_issue_closed_anew_as_completed_cancels_nothing_for_its_earlier_wontfix(
    client: TestClient, github: FakeGitHub, project: dict, workflows: Path
) -> None:
    [blocker] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    sync(client, project["id"])
    moved(client, blocker["id"], "later")  # cdeck's `wontfix` stays on it
    task = make_task(client, project["id"], "waits")
    block(client, task["id"], blocker["id"])
    write_workflow(workflows, "go", GATE.replace("[p]", f"[{project['name']}]"))
    run = dispatched(client, task["id"], "go")
    assert run["queued_for"] == "task_blocked"
    github.reopen_issue(REPO, 1)  # reopened and closed again between two Syncs
    github.close_issue(REPO, 1, "completed")

    sync(client, project["id"])

    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "done"
    assert get_run(client, run["id"])["state"] != "cancelled"


def test_it_happens_at_once_while_other_blockers_are_open(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    block(client, task_id, make_task(client, pid, "still open")["id"])

    finish_wontfix(client, blocker_id, run)

    assert dropped(get_run(client, run["id"]), blocker_id, "first")


def test_rolling_back_undoes_both_the_label_and_the_cancelling(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    # Another open blocker, so that the Run goes on waiting once the first is in Done.
    block(client, task_id, make_task(client, pid, "still open")["id"])
    moved(client, blocker_id, "done")

    with Session(client.app.state.engine) as db:
        labels.add_label(db, blocker_id, "wontfix", Author.USER)
        assert db.get(Run, run["id"]).state == "cancelled"
        db.rollback()

    assert client.get(f"/api/tasks/{blocker_id}").json()["labels"] == []
    assert get_run(client, run["id"])["state"] == "queued"


def test_wontfix_on_a_blocker_that_is_not_in_done_cancels_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)

    label(client, blocker_id)

    assert get_run(client, run["id"])["state"] == "queued"
    assert get_run(client, run["id"])["queued_for"] == "task_blocked"


def test_a_blocker_already_dropped_holds_nothing_and_cancels_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    client.post(f"/api/tasks/{blocker_id}/finish", json={"wontfix": True})
    write_workflow(workflows, "go", GATE)

    run = dispatched(client, task_id, "go")  # as you could see it
    client.app.state.runs.look()
    assert get_run(client, run["id"])["state"] == "at_gate"

    late = make_task(client, pid, "late")  # one added after it was dropped is ignored too
    again = make_task(client, pid, "again")
    block(client, again["id"], blocker_id)
    assert dispatched(client, again["id"], "go")["held_by"] == []
    assert late


def test_a_run_whose_first_step_has_begun_is_not_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    moved(client, blocker_id, "done")
    run = dispatched(client, task_id, "go")
    client.app.state.runs.look()
    assert get_run(client, run["id"])["state"] == "at_gate"

    label(client, blocker_id)

    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_desk_lists_it_naming_the_blocker_and_a_notification_is_sent(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)

    finish_wontfix(client, blocker_id, run)

    [item] = [i for i in client.get("/api/desk").json()["needs_you"] if i["kind"] == "run"]
    assert (item["run_id"], item["state"]) == (run["id"], "cancelled")
    assert (item["dropped_blocker_id"], item["dropped_blocker_title"]) == (blocker_id, "first")
    [message] = sent(push_sender)
    assert (message["event"], message["run_id"]) == ("cancelled", run["id"])


def test_a_new_dispatch_works_afterwards(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id, run = waiting(client, tmp_path, workflows)
    finish_wontfix(client, blocker_id, run)

    again = dispatched(client, task_id, "go")
    client.app.state.runs.look()

    assert again["id"] != run["id"]
    assert get_run(client, again["id"])["state"] == "at_gate"


def test_making_an_agents_wontfix_yours_cancels_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    block(client, task_id, make_task(client, pid, "still open")["id"])
    agent = {**AGENT, "X-Cdeck-Session": str(blocker_id)}
    assert (
        client.post(
            f"/api/tasks/{blocker_id}/labels", json={"name": "wontfix"}, headers=agent
        ).status_code
        == 200
    )
    moved(client, blocker_id, "done")
    run = dispatched(client, task_id, "go")

    label(client, blocker_id)

    assert get_run(client, run["id"])["state"] == "queued"
