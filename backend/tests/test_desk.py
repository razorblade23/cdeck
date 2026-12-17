"""The Desk's Needs you section: what waits on you, across all Projects."""

from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import TRIAGE_LOCAL, dispatched, finished
from sqlmodel import Session
from test_agent_step_runs import succeeds
from test_asking import asking_run
from test_gate_steps import GATE
from test_projects import make_project
from test_tasks import make_task
from test_track_gate import held
from test_track_handover import triaging
from workflow_helpers import write_workflow

from cdeck.board.models import Project, Task
from cdeck.workflows.models import Run, Step


def desk(client: TestClient) -> list[dict]:
    response = client.get("/api/desk")
    assert response.status_code == 200, response.text
    return response.json()["needs_you"]


def needing(client: TestClient) -> list[dict]:
    """The Run items of Needs you."""
    return [item for item in desk(client) if item["kind"] == "run"]


def test_nothing_needs_you_before_any_run(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "mine")

    assert needing(client) == []


def test_runs_at_a_gate_or_failed_are_listed_across_projects_and_others_are_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = make_project(client, tmp_path / "a", "first")
    second = make_project(client, tmp_path / "b", "second")
    write_workflow(workflows, "gated", GATE.replace("[mine]", "[first, second]"))
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="first, second")
    gated = make_task(client, first["id"], "Waits")
    failing = make_task(client, second["id"], "Breaks")
    fine = make_task(client, second["id"], "Fine")
    gate_run = dispatched(client, gated["id"], "gated")
    succeeds(claude, {"outcome": "shrug", "comment": "x"})
    failed_run = finished(client, dispatched(client, failing["id"], "triage")["id"])
    succeeds(claude)
    finished(client, dispatched(client, fine["id"], "triage")["id"])

    found = needing(client)

    assert {r["run_id"]: (r["task_title"], r["project_name"], r["state"]) for r in found} == {
        gate_run["id"]: ("Waits", "first", "at_gate"),
        failed_run["id"]: ("Breaks", "second", "failed"),
    }
    assert {r["project_id"] for r in found} == {first["id"], second["id"]}


def test_a_cancelled_run_needs_you_only_if_something_other_than_you_cancelled_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    mine = make_task(client, project["id"], "I cancel")
    mine_run = dispatched(client, mine["id"], "gated")
    theirs = make_task(client, project["id"], "Not mine")
    theirs_run = add_run(client, theirs, "cancelled", ("build", "agent"), cancelled_by="other")
    assert len(needing(client)) == 2

    client.post(f"/api/runs/{mine_run['id']}/cancel")

    assert [(r["run_id"], r["state"]) for r in needing(client)] == [(theirs_run, "cancelled")]


def test_a_failed_or_cancelled_run_of_a_task_in_done_does_not_need_you(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    failed_task, other_task, kept_task = (
        make_task(client, project["id"], t) for t in ("failed", "other", "kept")
    )
    add_run(client, failed_task, "failed", ("build", "agent"))
    add_run(client, other_task, "cancelled", ("build", "agent"), cancelled_by="other")
    kept = add_run(client, kept_task, "failed", ("build", "agent"))

    moved(client, failed_task["id"], "done")
    moved(client, other_task["id"], "done")

    assert [r["run_id"] for r in needing(client)] == [kept]


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_a_failed_run_needs_you_again_once_its_task_leaves_done(
    client: TestClient, tmp_path: Path, column: str
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    run = add_run(client, task, "failed", ("build", "agent"))
    moved(client, task["id"], "done")
    assert needing(client) == []

    moved(client, task["id"], column)

    assert [r["run_id"] for r in needing(client)] == [run]


def test_a_run_cancelled_by_moving_its_task_to_done_does_not_need_you(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    task = make_task(client, project["id"], "Done")
    dispatched(client, task["id"], "gated")
    assert len(needing(client)) == 1

    moved(client, task["id"], "done")  # which Cancels its Run, not at your bidding

    assert needing(client) == []


def test_done_counts_for_a_child_run_by_its_own_task(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    parent_task, one, two = (make_task(client, project["id"], t) for t in ("big", "one", "two"))
    parent = add_run(client, parent_task, "failed", ("join", "agent"))
    finished_child = add_run(client, one, "failed", ("build", "agent"), parent_run_id=parent)
    open_child = add_run(client, two, "failed", ("build", "agent"), parent_run_id=parent)

    moved(client, one["id"], "done")

    found = {r["run_id"]: r for r in needing(client)}
    assert set(found) == {parent, open_child}
    assert [c["run_id"] for c in found[parent]["children"]] == [finished_child, open_child]

    moved(client, parent_task["id"], "done")

    assert [r["run_id"] for r in needing(client)] == [open_child]


def test_a_failed_run_stops_needing_you_once_the_task_has_a_newer_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude, {"outcome": "shrug", "comment": "x"})
    finished(client, dispatched(client, task["id"], "triage")["id"])
    assert len(needing(client)) == 1
    succeeds(claude)

    finished(client, dispatched(client, task["id"], "triage")["id"])

    assert needing(client) == []


def test_a_run_item_names_its_track_current_step_and_whether_it_has_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "gated", GATE)
    task = make_task(client, project["id"], "Waits")
    run = dispatched(client, task["id"], "gated")

    [item] = needing(client)

    assert item["run_id"] == run["id"]
    assert item["task_id"] == task["id"]
    assert item["track"] == run["track"]
    assert item["step_key"] == run["steps"][-1]["key"]
    assert item["has_questions"] is False
    assert item["parent_run_id"] is None


def test_an_asking_run_has_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    [item] = needing(client)

    assert (item["run_id"], item["state"], item["has_questions"]) == (run["id"], "asking", True)


def test_a_session_in_needs_input_or_ready_is_listed_and_a_working_one_is_not(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    project = make_project(client, tmp_path, "mine")
    asks, done, busy, quiet = (make_task(client, project["id"], t) for t in "abcd")
    for task, state in ((asks, "needs_input"), (done, "ready"), (busy, "working")):
        session_host.open(task["id"])
        session_host.report(task["id"], state)
    session_host.open(quiet["id"])  # has reported nothing

    sessions = [i for i in desk(client) if i["kind"] == "session"]

    assert {(i["task_id"], i["session_state"]) for i in sessions} == {
        (asks["id"], "needs_input"),
        (done["id"], "ready"),
    }
    assert {(i["project_name"], i["task_title"]) for i in sessions} == {
        ("mine", "a"),
        ("mine", "b"),
    }


def test_the_old_endpoint_for_runs_needing_you_is_gone(client: TestClient) -> None:
    assert client.get("/api/runs-needing-you").status_code == 404


def section(client: TestClient, name: str) -> list[dict]:
    response = client.get("/api/desk")
    assert response.status_code == 200, response.text
    return response.json()[name]


def add_run(
    client: TestClient,
    task: dict,
    state: str,
    *steps: tuple[str, str],
    waiting_for: str | None = None,
    **fields,
) -> int:
    """A Run of the Task in the state given that has reached the Steps, (id, type) each, the last
    of which waits for what is said. An Agent step changes files unless the type is `read`.
    """
    definitions = [
        {"id": key, "type": "agent", "changes_files": kind != "read"}
        if kind != "gate"
        else {"id": key, "type": "gate", "answers": ["go"]}
        for key, kind in steps
    ]
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task["id"],
            workflow_id="w",
            workflow_name="w",
            workflow={"steps": definitions},
            task_title=task["title"],
            state=state,
            **fields,
        )
        db.add(run)
        db.commit()
        for position, (key, kind) in enumerate(steps):
            db.add(
                Step(
                    run_id=run.id,
                    key=key,
                    position=position,
                    type="agent" if kind != "gate" else "gate",
                    waiting_for=waiting_for if position == len(steps) - 1 else None,
                )
            )
        db.commit()
        return run.id


def test_in_progress_lists_queued_running_and_at_a_join_runs_across_projects(
    client: TestClient, tmp_path: Path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = make_project(client, tmp_path / "a", "first")
    second = make_project(client, tmp_path / "b", "second")
    tasks = {
        s: make_task(client, (first if i % 2 else second)["id"], s)
        for i, s in enumerate(["queued", "running", "at_join", "failed", "completed"])
    }
    ids = {s: add_run(client, t, s, ("build", "agent")) for s, t in tasks.items()}

    found = section(client, "in_progress")

    assert {r["run_id"]: (r["state"], r["step_key"], r["project_name"]) for r in found} == {
        ids["queued"]: ("queued", "build", "second"),
        ids["running"]: ("running", "build", "first"),
        ids["at_join"]: ("at_join", "build", "second"),
    }
    assert {r["task_title"] for r in found} == {"queued", "running", "at_join"}


def test_a_queued_item_says_what_it_waits_for(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    add_run(client, task, "queued", ("build", "agent"), waiting_for="cap")

    [item] = section(client, "in_progress")

    assert item["queued_for"] == "cap"


def test_a_running_item_waits_for_nothing(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    add_run(client, task, "running", ("build", "agent"))

    [item] = section(client, "in_progress")

    assert item["queued_for"] is None


def test_a_trivial_run_is_not_in_progress_but_still_needs_you_when_it_does(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    quiet, loud = (
        make_task(client, project["id"], "quiet"),
        make_task(client, project["id"], "loud"),
    )
    add_run(client, quiet, "running", ("build", "agent"), track="trivial")
    failed = add_run(client, loud, "failed", ("build", "agent"), track="trivial")

    assert section(client, "in_progress") == []
    assert [r["run_id"] for r in needing(client)] == [failed]


def test_a_child_run_is_nested_under_its_parent_not_listed_on_its_own(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    parent_task, one, two = (make_task(client, project["id"], t) for t in ("big", "one", "two"))
    parent = add_run(client, parent_task, "at_join", ("hand", "agent"), ("join", "agent"))
    first = add_run(client, one, "running", ("build", "agent"), parent_run_id=parent)
    second = add_run(client, two, "queued", ("build", "agent"), parent_run_id=parent)

    [item] = section(client, "in_progress")

    assert item["run_id"] == parent
    assert [
        (c["run_id"], c["task_title"], c["state"], c["step_key"]) for c in item["children"]
    ] == [(first, "one", "running", "build"), (second, "two", "queued", "build")]


def test_a_child_run_that_needs_you_is_still_lifted_and_nested_under_its_parent(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    parent_task, one = (
        make_task(client, project["id"], "big"),
        make_task(client, project["id"], "one"),
    )
    parent = add_run(client, parent_task, "at_join", ("join", "agent"))
    child = add_run(client, one, "failed", ("build", "agent"), parent_run_id=parent)

    [item] = section(client, "in_progress")

    assert [(c["run_id"], c["state"]) for c in item["children"]] == [(child, "failed")]
    assert [r["run_id"] for r in needing(client)] == [child]


def test_to_review_lists_a_completed_run_after_a_step_that_changes_files(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    changed, read_only, none = (
        make_task(client, project["id"], t) for t in ("changed", "read only", "none")
    )
    run = add_run(client, changed, "completed", ("plan", "read"), ("build", "agent"))
    add_run(client, read_only, "completed", ("plan", "read"))
    add_run(client, none, "completed")

    [item] = section(client, "to_review")

    assert item["run_id"] == run
    assert (item["task_id"], item["task_title"], item["project_name"]) == (
        changed["id"],
        "changed",
        "mine",
    )
    assert item["pull_request_url"] is None


def test_to_review_leaves_when_the_task_is_done_or_a_newer_run_begins(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    finished_task, again = (
        make_task(client, project["id"], "a"),
        make_task(client, project["id"], "b"),
    )
    add_run(client, finished_task, "completed", ("build", "agent"))
    add_run(client, again, "completed", ("build", "agent"))
    assert len(section(client, "to_review")) == 2

    moved(client, finished_task["id"], "done")
    newer = add_run(client, again, "running", ("build", "agent"))

    assert section(client, "to_review") == []
    assert [r["run_id"] for r in section(client, "in_progress")] == [newer]


def test_to_review_says_whether_a_pull_request_is_open_and_keeps_the_item(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    add_run(client, task, "completed", ("build", "agent"))
    with Session(client.app.state.engine) as db:
        db.get(Task, task["id"]).pull_request_url = "https://example.test/pull/9"
        db.commit()

    [item] = section(client, "to_review")

    assert item["pull_request_url"] == "https://example.test/pull/9"


def test_a_child_run_is_never_in_to_review_but_its_parent_nests_it(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    parent_task, one = (
        make_task(client, project["id"], "big"),
        make_task(client, project["id"], "one"),
    )
    parent = add_run(client, parent_task, "completed", ("build", "agent"))
    child = add_run(client, one, "completed", ("build", "agent"), parent_run_id=parent)

    [item] = section(client, "to_review")

    assert item["run_id"] == parent
    assert [c["run_id"] for c in item["children"]] == [child]


def test_archived_projects_are_left_out_of_to_review(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    add_run(client, task, "completed", ("build", "agent"))
    assert len(section(client, "to_review")) == 1

    assert client.post(f"/api/projects/{project['id']}/archive").status_code == 200

    assert section(client, "to_review") == []


def test_archived_projects_are_left_out_of_in_progress(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    add_run(client, task, "running", ("build", "agent"))
    with Session(client.app.state.engine) as db:  # archiving refuses an unfinished Run
        db.get(Project, project["id"]).archived = True
        db.commit()

    assert section(client, "in_progress") == []


def test_sessions_of_archived_projects_are_left_out(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    session_host.open(task["id"])
    session_host.report(task["id"], "needs_input")
    assert [i["task_id"] for i in desk(client)] == [task["id"]]
    with Session(client.app.state.engine) as db:
        db.get(Project, project["id"]).archived = True
        db.commit()

    assert desk(client) == []


def test_a_parent_run_that_needs_you_carries_its_child_runs(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    parent_task, one = (
        make_task(client, project["id"], "big"),
        make_task(client, project["id"], "one"),
    )
    parent = add_run(client, parent_task, "failed", ("join", "agent"))
    child = add_run(client, one, "running", ("build", "agent"), parent_run_id=parent)

    [item] = needing(client)

    assert item["run_id"] == parent
    assert [(c["run_id"], c["task_title"], c["step_key"]) for c in item["children"]] == [
        (child, "one", "build")
    ]


def test_a_run_item_without_child_runs_has_none(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    add_run(client, make_task(client, project["id"]), "failed", ("build", "agent"))

    [item] = needing(client)

    assert item["children"] == []
    assert (item["track_from"], item["track_to"]) == (None, None)


def test_an_escalate_up_item_carries_the_old_and_new_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    [item] = needing(client)

    assert item["run_id"] == run["id"]
    assert (item["track_from"], item["track_to"]) == ("trivial", "large")


def test_a_queued_run_with_no_step_yet_says_what_it_waits_for(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    blocked_task, free_task, blocker_task = (
        make_task(client, project["id"], t) for t in ("blocked", "free", "blocker")
    )
    blocker = add_run(client, blocker_task, "running", ("build", "agent"))
    blocked = add_run(client, blocked_task, "queued", blocked_by_run_id=blocker)
    free = add_run(client, free_task, "queued")

    found = {r["run_id"]: r["queued_for"] for r in section(client, "in_progress")}

    assert found[blocked] == "blocker"
    assert found[free] is None  # freed from its blockers: not "a free place" (ADR-0039)
