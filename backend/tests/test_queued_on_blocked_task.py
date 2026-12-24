"""A Run Dispatched on a Blocked Task waits in the Queue with no Step reached, until every blocker
is in Done (ADR-0039).
"""

from pathlib import Path

import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatch, dispatched, finished, get_run
from test_agent_step_runs import succeeds
from test_blockers import block, pair, project, unblock
from test_failure_retry import failed_run, retry
from test_file_changing_steps import LOOK, script, wait_until_called
from test_gate_steps import answer
from test_plan_hold import hold, reporting_session
from test_run_restarts import restarted
from test_start import started
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

GATE = (
    "version: 1\nprojects: [p]\nsteps:\n  - id: ask\n    type: gate\n    message: Go?\n"
    "    answers: [go, no]\n"
)
NOTIFY = "version: 1\nprojects: [p]\nsteps:\n  - id: say\n    type: notify\n    message: Hello\n"
LOOKING = LOOK.replace("{projects}", "p")


def looked(client: TestClient) -> None:
    client.app.state.runs.look()


def waits(run: dict, *blocker_ids: int) -> bool:
    return (
        run["state"] == "queued"
        and run["queued_for"] == "task_blocked"
        and run["steps"] == []
        and [h["id"] for h in run["held_by"]] == list(blocker_ids)
    )


def test_a_dispatch_on_a_blocked_task_makes_a_queued_run_that_reaches_no_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)

    run = dispatched(client, task_id, "go")

    assert waits(run, blocker_id)
    assert run["held_by"] == [
        {"id": blocker_id, "number": blocker_id, "title": "first", "state": "open"}
    ]
    looked(client)
    assert waits(get_run(client, run["id"]), blocker_id)


def test_a_notify_step_does_not_send_while_the_run_waits(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "say", NOTIFY)

    run = dispatched(client, task_id, "say")
    looked(client)

    assert waits(get_run(client, run["id"]), blocker_id)
    moved(client, blocker_id, "done")
    looked(client)
    assert get_run(client, run["id"])["state"] == "completed"


def test_an_agent_step_does_not_begin_while_the_run_waits_and_does_once_freed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "look", LOOKING)
    script(claude, tmp_path)

    run = dispatched(client, task_id, "look")
    looked(client)
    assert waits(get_run(client, run["id"]), blocker_id)
    assert stand_in_claude.calls(claude) == []

    moved(client, blocker_id, "done")
    looked(client)
    wait_until_called(claude)
    assert get_run(client, run["id"])["queued_for"] != "task_blocked"


def test_the_blockers_are_read_afresh_until_the_first_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")
    other = make_task(client, pid, "third")["id"]

    block(client, task_id, other)  # one added holds it
    assert waits(get_run(client, run["id"]), blocker_id, other)
    moved(client, blocker_id, "done")
    looked(client)
    assert waits(get_run(client, run["id"]), other)

    # one removed no longer does
    unblock(client, task_id, other, json={"runs_answered": [run["id"]]})
    moved(client, blocker_id, "later")  # one that leaves Done holds it again
    looked(client)
    assert waits(get_run(client, run["id"]), blocker_id)

    deleted = client.delete(f"/api/tasks/{blocker_id}", params={"runs_answered": [run["id"]]})
    assert deleted.status_code == 204  # a deleted one frees it
    looked(client)
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_once_the_first_step_has_begun_no_blocker_stops_the_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")
    moved(client, blocker_id, "done")
    looked(client)
    assert get_run(client, run["id"])["state"] == "at_gate"

    later = make_task(client, pid, "later blocker")["id"]
    block(client, task_id, later)
    moved(client, blocker_id, "later")
    assert answer(client, run["id"], "go").status_code == 200

    shown = get_run(client, run["id"])
    assert shown["state"] == "completed" and shown["held_by"] == []


def test_a_chain_of_three_dispatched_tasks_runs_in_order(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid = project(client, tmp_path)
    a, b, c = (make_task(client, pid, name)["id"] for name in "abc")
    block(client, b, a)
    block(client, c, b)
    write_workflow(workflows, "go", GATE)
    runs = {t: dispatched(client, t, "go") for t in (a, b, c)}
    assert runs[a]["state"] == "at_gate"
    assert waits(runs[b], a) and waits(runs[c], b)

    answer(client, runs[a]["id"], "go")
    moved(client, a, "done")
    looked(client)
    assert get_run(client, runs[b]["id"])["state"] == "at_gate"
    assert waits(get_run(client, runs[c]["id"]), b)

    answer(client, runs[b]["id"], "go")
    moved(client, b, "done")
    looked(client)
    assert get_run(client, runs[c]["id"])["state"] == "at_gate"


def test_a_waiting_run_takes_no_place_and_a_younger_free_run_passes_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    free = make_task(client, pid, "free")["id"]
    write_workflow(workflows, "look", LOOKING)
    script(claude, tmp_path, held=True)
    client.app.state.runs._read_only_step_limit = 1

    waiting = dispatched(client, task_id, "look")
    younger = dispatched(client, free, "look")

    assert younger["state"] == "running"
    assert waits(get_run(client, waiting["id"]), blocker_id)


def test_a_freed_run_takes_its_turn_by_when_it_was_begun(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    free = make_task(client, pid, "free")["id"]
    write_workflow(workflows, "look", LOOKING)
    script(claude, tmp_path, held=True)
    client.app.state.runs._read_only_step_limit = 1
    older = dispatched(client, task_id, "look")
    moved(client, blocker_id, "done")  # freed, but the observer has not looked

    younger = dispatched(client, free, "look")  # begun in the gap

    assert (younger["state"], younger["queued_for"]) == ("queued", "read_only_cap")
    looked(client)
    wait_until_called(claude)
    assert get_run(client, older["id"])["state"] == "running"
    assert get_run(client, younger["id"])["queued_for"] == "read_only_cap"


def test_it_can_be_cancelled(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    _, task_id, _ = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    assert get_run(client, run["id"])["state"] == "cancelled"
    assert dispatch(client, task_id, "go").status_code == 201  # a fresh Dispatch is allowed


def test_it_keeps_the_text_it_was_dispatched_with(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")
    client.patch(f"/api/tasks/{task_id}", json={"title": "changed"})

    moved(client, blocker_id, "done")
    looked(client)

    held = get_run(client, run["id"])
    assert held["task_title"] == "second" and held["state"] == "at_gate"


def test_the_pages_say_what_it_waits_for(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")
    held = [{"id": blocker_id, "number": blocker_id, "title": "first", "state": "open"}]

    sheet = client.get(f"/api/tasks/{task_id}/workflows/go/sheet").json()
    assert sheet["held_by"] == held
    [in_progress] = client.get("/api/desk").json()["in_progress"]
    assert (in_progress["queued_for"], in_progress["held_by"]) == ("task_blocked", held)
    [listed] = client.get(f"/api/projects/{pid}/runs").json()
    assert (listed["queued_for"], listed["held_by"], listed["queue_position"]) == (
        "task_blocked",
        held,
        1,
    )
    [summary] = [
        s
        for s in client.get(f"/api/projects/{pid}/run-summaries").json()
        if s["run_id"] == run["id"]
    ]
    assert (summary["queued_for"], summary["held_by"]) == ("task_blocked", held)

    moved(client, blocker_id, "done")  # freed, not yet looked at: waits for nothing
    assert client.get("/api/desk").json()["in_progress"][0]["queued_for"] is None
    assert client.get(f"/api/tasks/{task_id}/workflows/go/sheet").json()["held_by"] == []


def test_retry_never_looks_at_blockers(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)
    task_id = done["task_id"]
    blocker = make_task(client, client.get(f"/api/tasks/{task_id}").json()["project_id"], "later")
    block(client, task_id, blocker["id"])
    succeeds(claude, {"outcome": "ready_for_agent", "comment": "ok"})

    response = retry(client, done["id"])

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "running" and response.json()["held_by"] == []


def test_a_waiting_run_survives_a_restart_and_starts_once_freed(
    client: TestClient,
    tmp_path: Path,
    database_file: Path,
    workflows: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
) -> None:
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "go", GATE)
    run = dispatched(client, task_id, "go")

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        again.app.state.runs.look()
        assert waits(get_run(again, run["id"]), blocker_id)

        moved(again, blocker_id, "done")
        again.app.state.runs.look()

        assert get_run(again, run["id"])["state"] == "at_gate"


def test_no_notification_is_sent_when_a_waiting_run_starts(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "look", LOOKING)
    script(claude, tmp_path)
    run = dispatched(client, task_id, "look")

    moved(client, blocker_id, "done")
    finished(client, run["id"])

    assert get_run(client, run["id"])["state"] == "completed"
    assert push_sender.sent == []


def freed_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> tuple[dict, int, int]:
    """A read-only Agent step's Run on a Task, whose blocker has just reached Done."""
    pid, task_id, blocker_id = pair(client, tmp_path)
    write_workflow(workflows, "look", LOOKING)
    script(claude, tmp_path)
    run = dispatched(client, task_id, "look")
    assert waits(run, blocker_id)
    moved(client, blocker_id, "done")
    return run, pid, task_id


def test_once_freed_a_live_session_on_the_task_holds_it(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run, _, task_id = freed_run(client, tmp_path, workflows, claude)
    started(client, task_id)

    looked(client)
    assert (get_run(client, run["id"])["state"], get_run(client, run["id"])["queued_for"]) == (
        "queued",
        "session",
    )
    assert stand_in_claude.calls(claude) == []

    session_host.end(task_id)
    assert finished(client, run["id"])["state"] == "completed"


def test_once_freed_the_plan_threshold_holds_it(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run, pid, _ = freed_run(client, tmp_path, workflows, claude)
    reporting_session(client, session_host, {"id": pid}, five=80)
    hold(client, 80)

    looked(client)
    assert get_run(client, run["id"])["queued_for"] == "plan_limit"
    assert stand_in_claude.calls(claude) == []

    hold(client, None)
    assert finished(client, run["id"])["state"] == "completed"


def test_once_freed_a_full_limit_holds_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, _, _ = freed_run(client, tmp_path, workflows, claude)
    client.app.state.runs._read_only_step_limit = 0

    looked(client)
    assert get_run(client, run["id"])["queued_for"] == "read_only_cap"
    assert stand_in_claude.calls(claude) == []

    client.app.state.runs._read_only_step_limit = 3
    assert finished(client, run["id"])["state"] == "completed"
