"""An Agent step that was cancelled counts as running until it has stopped, which is when its
supervisor has gone (ADR-0011, ADR-0012). The Agent here is slow to stop: it ignores the signals
that end it and goes on until the test lets it.
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE,
    TRIAGE_LOCAL,
    approved_text,
    attempt_directory,
    dispatched,
    finished,
    get_run,
)
from sqlmodel import Session, select
from task_ids import forget_the_task_sequence
from test_agent_step_runs import reading
from test_archiving import archive
from test_plan_hold import hold
from test_projects import make_project
from test_pull_requests import committed, open_one, state
from test_run_restarts import restarted
from test_start import start
from test_sync import REPO, make_synced_project, sync
from test_sync_timer import wait_until
from test_tasks import board, make_task
from workflow_helpers import write_workflow
from worktree_helpers import (
    delete,
    deleted,
    remove,
    removed,
    run_once,
    shown_worktree,
    switched_on,
    update,
    updated,
    with_worktree,
)

from cdeck.workflows import records
from cdeck.workflows.models import Attempt, StoppingAgent


def slow_to_stop(claude: Path, tmp_path: Path, *printed: dict) -> tuple[Path, Path]:
    """Have the next Agent ignore the signals that end it, until the file the second path names is
    there. The first is the file it leaves once it ignores them and has printed what it was to.
    """
    ready, release = tmp_path / "agent-ready", tmp_path / "agent-release"
    ready.unlink(missing_ok=True)
    release.unlink(missing_ok=True)
    stand_in_claude.script(
        claude,
        ignore_sigint=True,
        ignore_sigterm=True,
        lines=[stand_in_claude.init(), *printed],
        leave_files_after_lines=[str(ready)],
        linger_until=str(release),
    )
    return ready, release


class Stopping:
    """A Run that was cancelled while its Agent goes on."""

    def __init__(self, run: dict, release: Path, pid: int) -> None:
        self.run, self._release, self._pid = run, release, pid

    def alive(self) -> bool:
        return records.supervisor_alive(self._pid, attempt_directory(self.run))

    def stop(self) -> None:
        """Let the Agent end, and wait until its supervisor has gone."""
        self._release.touch()
        wait_until(lambda: not self.alive(), seconds=20)


def running(
    client: TestClient,
    claude: Path,
    tmp_path: Path,
    task_id: int,
    approved: dict | None = None,
    printed: tuple[dict, ...] = (),
) -> tuple[dict, Path]:
    """A Run of `triage` on the Task whose Agent will be slow to stop, and the file that lets it."""
    ready, release = slow_to_stop(claude, tmp_path, *printed)
    run = dispatched(client, task_id, "triage", approved)
    assert run["state"] == "running", run
    wait_until(ready.exists, seconds=20)
    return run, release


def stopping_of(client: TestClient, run: dict, release: Path) -> Stopping:
    """The Run as it is about to be cancelled, with its supervisor to wait for later. Ask before
    whatever cancels it removes its Attempts.
    """
    return Stopping(run, release, supervisor_of(client, attempt_directory(run)))


def supervisor_of(client: TestClient, directory: Path) -> int:
    with Session(client.app.state.engine) as db:
        query = select(Attempt.supervisor_pid).where(Attempt.directory == str(directory))
        return db.exec(query).one()


def running_approved(
    client: TestClient, claude: Path, tmp_path: Path, task_id: int
) -> tuple[dict, Path]:
    """As `running`, for the Linked Task of Issue 1."""
    return running(client, claude, tmp_path, task_id, approved_text("issue 1", ""))


def cancel(
    client: TestClient, claude: Path, tmp_path: Path, task_id: int, printed: tuple[dict, ...] = ()
) -> Stopping:
    """Dispatch on the Task and cancel the Run, whose Agent goes on."""
    run, release = running(client, claude, tmp_path, task_id, printed=printed)
    stopping = stopping_of(client, run, release)
    response = client.post(f"/api/runs/{run['id']}/cancel")
    assert response.status_code == 200, response.text
    cancelled = response.json()
    [step] = cancelled["steps"]
    states = (cancelled["state"], step["state"], step["attempts"][0]["state"])
    assert states == ("cancelled", "cancelled", "cancelled")
    assert stopping.alive()
    return stopping


def a_project(client: TestClient, tmp_path: Path, workflows: Path, name: str = "mine") -> dict:
    directory = tmp_path / name
    directory.mkdir()
    # The triage here only reads, so its place is under the Read-only step limit, which the tests
    # here keep to the Agent step limit.
    runs = client.app.state.runs
    runs._read_only_step_limit = runs._agent_step_limit
    project = make_project(client, directory, name)
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects=name)
    return project


def assert_refused_as_stopping(response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "task_has_step_running"
    assert "still stopping" in response.json()["message"]


def test_no_session_is_opened_on_a_task_until_its_cancelled_step_has_stopped(
    client: TestClient, session_host, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"])

    assert_refused_as_stopping(start(client, task["id"]))
    attempt = stopping.run["steps"][0]["attempts"][0]
    assert_refused_as_stopping(
        client.post(f"/api/runs/{stopping.run['id']}/attempts/{attempt['id']}/resume", json={})
    )
    assert session_host.launches == []

    stopping.stop()

    response = start(client, task["id"])
    assert response.status_code == 200, response.text


@pytest.mark.parallel_sessions
def test_a_worktree_is_not_removed_until_the_cancelled_step_in_it_has_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects=project["name"])
    task, worktree = with_worktree(client, session_host, project)
    stopping = cancel(client, claude, tmp_path, task["id"])

    assert_refused_as_stopping(remove(client, task["id"]))
    assert_refused_as_stopping(remove(client, task["id"], discard_unfinished=True))
    assert worktree.is_dir()

    stopping.stop()

    removed(client, task["id"])
    assert not worktree.exists()


def test_a_cancelled_step_keeps_its_place_under_the_cap_until_it_has_stopped(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    first, other = make_task(client, project["id"]), make_task(client, project["id"], "other")
    stopping = cancel(client, claude, tmp_path, first["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)

    waiting = dispatched(client, other["id"], "triage")
    client.app.state.runs.look()

    assert (waiting["state"], waiting["queued_for"]) == ("queued", "read_only_cap")
    assert get_run(client, waiting["id"])["state"] == "queued"

    stopping.stop()
    client.app.state.runs.look()

    assert get_run(client, waiting["id"])["state"] == "running"


@pytest.mark.parametrize("cap", [1, 5])
def test_a_new_run_on_the_task_waits_for_the_cancelled_step_to_stop_and_starts_by_itself(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, cap: int
) -> None:
    client.app.state.runs._agent_step_limit = cap
    client.app.state.runs._read_only_step_limit = cap  # these Runs' steps are read-only
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)

    again = dispatched(client, task["id"], "triage")
    client.app.state.runs.look()

    assert (again["state"], again["queued_for"]) == ("queued", "stopping")
    assert get_run(client, again["id"])["queued_for"] == "stopping"
    [listed] = client.get(f"/api/projects/{project['id']}/runs").json()[:1]
    assert (listed["run_id"], listed["queued_for"]) == (again["id"], "stopping")
    [summary] = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    assert summary["queued_for"] == "stopping"

    stopping.stop()
    client.app.state.runs.look()

    assert get_run(client, again["id"])["state"] == "running"


def published(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> list[None]:
    """What is added to each time open pages are told of a change."""
    told: list[None] = []
    monkeypatch.setattr(client.app.state.changes, "publish", lambda: told.append(None))
    return told


def done_while_running(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> tuple[dict, Path, Stopping]:
    """A Task with a Worktree moved to Done while its Run went on, which cancels the Run."""
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects=project["name"])
    task, worktree = with_worktree(client, session_host, project)
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    assert moved(client, task["id"], "done")["worktree_path"] == str(worktree)
    return task, worktree, stopping


@pytest.mark.parallel_sessions
def test_the_worktree_of_a_done_task_is_removed_once_its_cancelled_step_has_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task, worktree, stopping = done_while_running(
        client, session_host, project, tmp_path, workflows, claude
    )
    client.app.state.runs.look()
    assert worktree.is_dir()

    stopping.stop()
    told = published(client, monkeypatch)
    client.app.state.runs.look()

    assert shown_worktree(client, task["id"]) == (None, False)
    assert not worktree.exists()
    assert told


@pytest.mark.parallel_sessions
def test_a_worktree_with_unfinished_work_is_kept_and_marked_once_the_step_has_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    task, worktree, stopping = done_while_running(
        client, session_host, project, tmp_path, workflows, claude
    )
    (worktree / "notes.txt").write_text("not yet committed")

    stopping.stop()
    client.app.state.runs.look()

    assert shown_worktree(client, task["id"]) == (str(worktree), True)
    assert worktree.is_dir()


@pytest.mark.parallel_sessions
def test_the_worktree_of_a_task_that_left_done_is_kept_when_the_step_has_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    task, worktree, stopping = done_while_running(
        client, session_host, project, tmp_path, workflows, claude
    )
    moved(client, task["id"], "later")

    stopping.stop()
    client.app.state.runs.look()

    assert shown_worktree(client, task["id"]) == (str(worktree), False)
    assert worktree.is_dir()


def test_a_retry_waits_for_the_cancelled_step_of_the_task_to_stop(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()])  # never reports a result
    failed = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert failed["state"] == "failed"
    stopping = cancel(client, claude, tmp_path, task["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)

    response = client.post(f"/api/runs/{failed['id']}/retry", json={})
    client.app.state.runs.look()

    assert response.status_code == 200, response.text
    assert (response.json()["state"], response.json()["queued_for"]) == ("queued", "stopping")
    assert get_run(client, failed["id"])["state"] == "queued"

    stopping.stop()
    client.app.state.runs.look()

    assert get_run(client, failed["id"])["state"] == "running"


def test_a_triggered_run_waits_for_the_cancelled_step_of_the_task_to_stop(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    write_workflow(workflows, "triage", TRIAGE, projects="alpha")
    write_workflow(
        workflows,
        "labelled",
        TRIAGE.replace("steps:\n", "trigger: {{label: go}}\nsteps:\n"),
        projects="alpha",
    )
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    client.post(f"/api/runs/{run['id']}/cancel")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    github.edit_issue(REPO, 1, labels=("go",))

    sync(client, project["id"])
    client.app.state.runs.look()

    latest = client.get(f"/api/tasks/{task['id']}/runs").json()
    [again] = [r for r in latest if r["id"] != run["id"]]
    assert (again["state"], get_run(client, again["id"])["queued_for"]) == ("queued", "stopping")

    stopping.stop()
    client.app.state.runs.look()

    assert get_run(client, again["id"])["state"] == "running"


@pytest.mark.file_database
def test_a_cancelled_step_still_counts_after_cdeck_restarts(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    push_sender: FakePushSender,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = switched_on(client, git, tmp_path)
    task, worktree, stopping = done_while_running(
        client, session_host, project, tmp_path, workflows, claude
    )
    other = make_task(client, project["id"], "other")

    with restarted(tmp_path, github, git, push_sender) as again:
        again.app.state.runs.look()
        assert_refused_as_stopping(remove(again, task["id"]))
        stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
        again.app.state.runs._read_only_step_limit = 1
        waiting = dispatched(again, other["id"], "triage")
        assert (waiting["state"], waiting["queued_for"]) == ("queued", "read_only_cap")

        stopping.stop()
        again.app.state.runs.look()

        assert not worktree.exists()
        assert shown_worktree(again, task["id"]) == (None, False)
        assert get_run(again, waiting["id"])["state"] == "running"


@pytest.mark.parametrize("cancelled_first", [True, False])
def test_a_task_without_a_worktree_is_deleted_at_once_and_its_agent_counts_until_it_stops(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, cancelled_first: bool
) -> None:
    project = a_project(client, tmp_path, workflows)
    other = make_task(client, project["id"], "other")
    task = make_task(client, project["id"])
    run, release = running(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    waiting = dispatched(client, other["id"], "triage")
    if cancelled_first:
        client.post(f"/api/runs/{run['id']}/cancel")

    deleted(client, task["id"])
    client.app.state.runs.look()

    assert stopping.alive()
    assert get_run(client, waiting["id"])["queued_for"] == "read_only_cap"
    forget_the_task_sequence(client)
    later = make_task(client, project["id"], "later")
    assert later["id"] == task["id"]  # the id is given out again, and holds nothing over
    assert start(client, later["id"]).status_code == 200

    stopping.stop()
    client.app.state.runs.look()

    assert get_run(client, waiting["id"])["state"] == "running"


def issues_with_a_task(client: TestClient, project: dict) -> list[int]:
    """The Issues that have a Task once the Project has been Synced."""
    sync(client, project["id"])
    state = board(client, project["id"])
    columns = ("now", "next", "later", "done")
    return [t["issue_number"] for column in columns for t in state[column]]


def test_a_linked_task_without_a_worktree_is_dismissed_at_once(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    write_workflow(workflows, "triage", TRIAGE, projects="alpha")
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)

    deleted(client, task["id"])

    assert stopping.alive()
    assert issues_with_a_task(client, project) == []  # Dismissed
    stopping.stop()


def linked_task_with_a_worktree(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
) -> tuple[dict, dict, Path]:
    """A Project with a repo and Parallel Sessions, and the Task of Issue 1 with a Worktree."""
    project = switched_on(client, git, tmp_path)
    project = updated(client, project["id"], github_repo=REPO)
    write_workflow(workflows, "triage", TRIAGE, projects=project["name"])
    [task] = open_and_sync(client, github, project, 1)
    return project, task, run_once(client, session_host, task["id"])


@pytest.mark.parametrize("cancelled_first", [True, False])
def test_a_task_with_a_worktree_is_not_deleted_until_its_cancelled_step_has_stopped(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    cancelled_first: bool,
) -> None:
    project, task, worktree = linked_task_with_a_worktree(
        client, git, github, session_host, tmp_path, workflows
    )
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    if cancelled_first:
        client.post(f"/api/runs/{run['id']}/cancel")

    refused = delete(client, task["id"])

    if cancelled_first:
        assert_refused_as_stopping(refused)
    else:  # the step still runs, which the refused deletion leaves so
        assert refused.json()["reason"] == "task_has_step_running"
        client.post(f"/api/runs/{run['id']}/cancel")
    sync(client, project["id"])
    kept = client.get(f"/api/tasks/{task['id']}")
    assert kept.status_code == 200
    assert kept.json()["worktree_path"] == str(worktree)
    assert worktree.is_dir()

    stopping.stop()

    deleted(client, task["id"])
    assert not worktree.exists()
    assert issues_with_a_task(client, project) == []  # Dismissed


def test_a_refused_deletion_dismisses_no_issue(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task, _ = linked_task_with_a_worktree(
        client, git, github, session_host, tmp_path, workflows
    )
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    client.post(f"/api/runs/{run['id']}/cancel")
    assert_refused_as_stopping(delete(client, task["id"]))

    # Were the Issue dismissed, it would not come back once Sync had removed its Task.
    stopping.stop()
    github.close_issue(REPO, 1, "not_planned")
    assert issues_with_a_task(client, project) == []
    github.reopen_issue(REPO, 1)

    assert issues_with_a_task(client, project) == [1]


def test_sync_keeps_a_task_it_would_remove_until_its_cancelled_step_has_stopped(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task, worktree = linked_task_with_a_worktree(
        client, git, github, session_host, tmp_path, workflows
    )
    run, release = running_approved(client, claude, tmp_path, task["id"])
    stopping = stopping_of(client, run, release)
    client.post(f"/api/runs/{run['id']}/cancel")
    github.close_issue(REPO, 1, "not_planned")

    status = sync(client, project["id"])

    assert status["last_error"] is None
    assert client.get(f"/api/tasks/{task['id']}").status_code == 200
    assert worktree.is_dir()

    stopping.stop()
    sync(client, project["id"])

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


def test_a_project_is_not_archived_nor_its_directory_changed_until_the_step_has_stopped(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"])
    deleted(client, task["id"])  # the Agent goes on though its Task is gone
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    for refused in (
        archive(client, project["id"]),
        update(client, project["id"], working_dir=str(elsewhere)),
    ):
        assert refused.status_code == 409, refused.text
        assert refused.json()["reason"] == "project_has_run"
        assert "still stopping" in refused.json()["message"]

    stopping.stop()

    assert update(client, project["id"], working_dir=str(elsewhere)).status_code == 200
    assert archive(client, project["id"]).status_code == 200


@pytest.mark.parallel_sessions(repo=True)
def test_no_pull_request_is_opened_until_the_cancelled_step_has_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects=project["name"])
    task, _ = committed(client, session_host, git, project)
    stopping = cancel(client, claude, tmp_path, task["id"])

    assert "still stopping" in state(client, task["id"])["disabled_reason"]
    refused = open_one(client, task["id"])
    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "pull_request_unavailable"
    assert "still stopping" in refused.json()["message"]
    assert (git.pushed, github.writes) == ([], [])

    stopping.stop()
    told = published(client, monkeypatch)
    client.app.state.runs.look()

    assert told  # which is what has an open page ask again
    assert state(client, task["id"])["disabled_reason"] is None
    assert open_one(client, task["id"]).status_code == 200


@pytest.mark.parallel_sessions(repo=True)
def test_an_unfinished_run_is_named_before_the_stopping_step_and_a_pull_request_still_shows(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects=project["name"])
    task, worktree = committed(client, session_host, git, project)
    stopping = cancel(client, claude, tmp_path, task["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    assert dispatched(client, task["id"], "triage")["queued_for"] == "stopping"

    assert "unfinished Run" in state(client, task["id"])["disabled_reason"]

    url = github.open_pull_request_on(REPO, git.branch_of(worktree))
    found = state(client, task["id"])
    assert (found["url"], found["disabled_reason"]) == (url, None)
    stopping.stop()


# What the Agent prints before it is cancelled, when it gets as far as saying what it cost.
REPORT = (
    reading("allowed", 0.4, 0.1),
    reading("allowed", 0.45, 0.12),
    stand_in_claude.result(),
)


def attempt_of(client: TestClient, run: dict) -> dict:
    return get_run(client, run["id"])["steps"][0]["attempts"][0]


def assert_reported_what_it_cost(attempt: dict) -> None:
    assert attempt["cost_usd"] == 0.0123
    assert (attempt["turns"], attempt["duration_ms"]) == (3, 1200)
    assert attempt["tokens"] == {"input": 10, "output": 20}
    start, end = attempt["plan_limits"]["start"], attempt["plan_limits"]["end"]
    assert (start["five_hour"]["utilization"], end["five_hour"]["utilization"]) == (0.4, 0.45)


def test_a_cancelled_attempt_records_what_it_cost_once_its_step_has_stopped(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"], printed=REPORT)
    client.app.state.runs.look()
    assert attempt_of(client, stopping.run)["cost_usd"] is None  # still stopping

    stopping.stop()
    told = published(client, monkeypatch)
    client.app.state.runs.look()

    assert told  # which is what has an open page ask again
    assert_reported_what_it_cost(attempt_of(client, stopping.run))


@pytest.mark.file_database
def test_a_cancelled_attempt_records_what_it_cost_though_cdeck_restarted_meanwhile(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"], printed=REPORT)

    with restarted(tmp_path, github, git, push_sender) as again:
        again.app.state.runs.look()
        stopping.stop()
        again.app.state.runs.look()

        assert_reported_what_it_cost(attempt_of(again, stopping.run))


def test_the_readings_of_a_cancelled_attempt_count_for_the_plan_limit_hold(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task, other = make_task(client, project["id"]), make_task(client, project["id"], "other")
    resets = int(time.time()) + 7200
    printed = (reading("allowed", 0.9, 0.1, resets),)
    stopping = cancel(client, claude, tmp_path, task["id"], printed=printed)
    stopping.stop()
    client.app.state.runs.look()
    hold(client, 80)

    waiting = dispatched(client, other["id"], "triage")

    assert (waiting["state"], waiting["queued_for"]) == ("queued", "plan_limit")


def test_a_cost_the_cancelled_agent_never_reported_stays_unknown(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"])

    stopping.stop()
    client.app.state.runs.look()

    assert (attempt_directory(stopping.run) / "outcome.json").exists()
    attempt = attempt_of(client, stopping.run)
    unknown = ("cost_usd", "turns", "duration_ms", "tokens", "plan_limits")
    assert [attempt[name] for name in unknown] == [None] * len(unknown)


def test_recording_what_it_cost_changes_nothing_else_though_the_agent_had_succeeded(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    run = dispatched(client, task["id"], "triage")
    # The Agent ends before the Cancel, with nobody having looked.
    wait_until((attempt_directory(run) / "outcome.json").exists, seconds=20)
    pid = supervisor_of(client, attempt_directory(run))
    wait_until(lambda: not records.supervisor_alive(pid, attempt_directory(run)), seconds=20)
    before = client.post(f"/api/runs/{run['id']}/cancel").json()

    client.app.state.runs.look()

    after = get_run(client, run["id"])
    [step], [attempt] = after["steps"], after["steps"][0]["attempts"]
    assert attempt["cost_usd"] == 0.0123
    assert (after["state"], after["cancelled_by"]) == ("cancelled", "user")
    assert after["finished_at"] == before["finished_at"]
    assert (step["state"], step["output"], step["failure_reason"]) == ("cancelled", None, None)
    assert step["finished_at"] == before["steps"][0]["finished_at"]
    [was] = before["steps"][0]["attempts"]
    unchanged = ("state", "reason", "finished_at")
    assert [attempt[name] for name in unchanged] == [was[name] for name in unchanged]
    assert attempt["state"] == "cancelled"


def test_a_stopped_step_whose_task_was_deleted_meanwhile_is_forgotten_without_error(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    stopping = cancel(client, claude, tmp_path, task["id"], printed=REPORT)
    deleted(client, task["id"])

    stopping.stop()
    client.app.state.runs.look()

    assert [r for r in caplog.records if r.levelname == "ERROR"] == []
    with Session(client.app.state.engine) as db:
        assert db.exec(select(StoppingAgent)).all() == []
