"""The other two ways a Run begins wait for a Blocked Task's blockers as a Dispatch does
(ADR-0039): a Trigger's Label you add, and a Follow-on Run.
"""

from pathlib import Path

import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from run_helpers import finished, get_run
from sqlmodel import Session
from test_blockers import block
from test_file_changing_steps import wait_until_called
from test_projects import make_project
from test_sync import REPO
from test_track_handover import described, triaging
from test_track_run import track_run
from test_triggers import (
    AGENT,
    add,
    held,
    local_task,
    notes_of,
    runs_of,
    synced_project,
    task_of,
    triggered,
)
from worktree_helpers import run_once, updated

from cdeck.workflows.models import TriggerNote


def looked(client: TestClient) -> None:
    client.app.state.runs.look()


def blocked_pair(client: TestClient, project: dict) -> tuple[dict, dict]:
    blocker, task = local_task(client, project, "first"), local_task(client, project, "second")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    return blocker, task


def test_a_label_on_a_blocked_task_makes_a_waiting_run_that_starts_when_freed(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    blocker, task = blocked_pair(client, project)

    add(client, task["id"], "needs-triage")

    [run] = runs_of(client, project)
    run = get_run(client, run["id"])
    assert (run["state"], run["queued_for"], run["steps"]) == ("queued", "task_blocked", [])
    assert [h["id"] for h in run["held_by"]] == [blocker["id"]]
    assert run["trigger_label"] == "needs-triage"
    assert notes_of(client, task["id"]) == []
    looked(client)
    assert get_run(client, run["id"])["state"] == "queued"

    moved(client, blocker["id"], "done")
    looked(client)

    started = get_run(client, run["id"])
    assert (started["state"], started["queued_for"]) == ("at_gate", None)


def test_the_waiting_run_holds_the_issue_as_read_when_the_label_was_added(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    blocker = local_task(client, project, "first")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    github.edit_issue(REPO, 1, body="Before.")
    sync_and_take_on(client, project["id"])
    task = task_of(client, project, 1)

    add(client, task["id"], "needs-triage")
    github.edit_issue(REPO, 1, body="After.", title="renamed")
    moved(client, blocker["id"], "done")
    looked(client)

    [run] = runs_of(client, project)
    assert get_run(client, run["id"])["state"] == "at_gate"
    stored = held(client, run["id"])
    assert (stored.issue_title, stored.issue_body) == ("issue 1", "Before.")
    assert notes_of(client, task["id"]) == []


def test_taking_the_label_off_does_not_cancel_the_waiting_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    blocker, task = blocked_pair(client, project)
    add(client, task["id"], "needs-triage")
    [run] = runs_of(client, project)

    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})
    looked(client)

    assert get_run(client, run["id"])["queued_for"] == "task_blocked"
    moved(client, blocker["id"], "done")
    looked(client)
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_a_label_on_a_blocked_task_with_an_unfinished_run_is_still_dropped_with_a_note(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    _, task = blocked_pair(client, project)
    add(client, task["id"], "needs-triage")
    [first] = runs_of(client, project)
    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})

    add(client, task["id"], "needs-triage")

    assert [r["id"] for r in runs_of(client, project)] == [first["id"]]
    assert [n["reason"] for n in notes_of(client, task["id"])] == ["already_has_a_run"]


def test_a_label_an_agent_sets_on_a_blocked_task_begins_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    _, task = blocked_pair(client, project)

    add(client, task["id"], "needs-triage", headers=AGENT)

    assert runs_of(client, project) == []
    assert notes_of(client, task["id"]) == []


def test_a_note_an_earlier_version_left_with_task_blocked_still_shows(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project)
    with Session(client.app.state.engine) as db:
        db.add(
            TriggerNote(
                task_id=task["id"],
                workflow_name="triage",
                label="needs-triage",
                reason="task_blocked",
                message="Label 'needs-triage' was added, but no Run began: Blocked by T-1.",
            )
        )
        db.commit()

    [note] = notes_of(client, task["id"])

    assert note["reason"] == "task_blocked"


def test_a_follow_on_run_waits_if_the_task_became_blocked_during_the_run_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    blocker = local_task(client, project, "first")
    release = tmp_path / "release"
    output = {"outcome": "routed", **described("small"), "why": "One file."}
    stand_in_claude.script(
        claude,
        wait_for=str(release),
        lines=[stand_in_claude.init(), stand_in_claude.result(output)],
    )

    started = track_run(client, task["id"])
    assert started.status_code == 201, started.text
    wait_until_called(claude)
    assert block(client, task["id"], blocker["id"]).status_code == 200
    release.touch()

    ended = finished(client, started.json()["id"])

    assert ended["state"] == "completed"
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert (follow["state"], follow["queued_for"], follow["steps"]) == (
        "queued",
        "task_blocked",
        [],
    )
    assert [h["id"] for h in follow["held_by"]] == [blocker["id"]]
    moved(client, blocker["id"], "done")
    looked(client)
    assert get_run(client, follow["id"])["state"] == "at_gate"


def test_a_follow_on_run_is_freed_at_once_by_a_blocker_merged_in_git(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    git.make_repository(tmp_path)
    updated(client, project["id"], parallel_sessions=True)
    release = tmp_path / "release"
    output = {"outcome": "routed", **described("small"), "why": "One file."}
    stand_in_claude.script(
        claude,
        wait_for=str(release),
        lines=[stand_in_claude.init(), stand_in_claude.result(output)],
    )
    started = track_run(client, task["id"])
    assert started.status_code == 201, started.text
    wait_until_called(claude)
    blocker = local_task(client, project, "first")  # the Task becomes Blocked during the Run
    git.commit(run_once(client, session_host, blocker["id"]))
    moved(client, blocker["id"], "later")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    branch = client.get(f"/api/tasks/{blocker['id']}").json()["worktree_branch"]
    done = client.post(f"/api/tasks/{blocker['id']}/finish", json={}, headers=AGENT)
    assert done.status_code == 200, done.text
    git.merge_into_default(tmp_path, git.branches_of(tmp_path)[branch])
    release.touch()

    ended = finished(client, started.json()["id"])

    follow = get_run(client, ended["follow_on"]["run_id"])
    assert follow["queued_for"] != "task_blocked"
    looked(client)
    assert get_run(client, follow["id"])["state"] == "at_gate"
