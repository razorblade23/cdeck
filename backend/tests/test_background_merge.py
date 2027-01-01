"""A press of Merge answers before the merge is made (ADR-0042): what it refuses at once, what the
progress says while and after, and that while a merge works nothing else begins on its Task. The
fake GitHub and the fake git are held with events.
"""

import asyncio
import json
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from run_helpers import dispatched, retry_run
from sqlmodel import Session
from test_delegate_steps import child_tasks_of, delegating
from test_gate_steps import answer
from test_merge_by_hand import assessed, kinds, press, task, task_of  # noqa: F401
from test_pull_requests import committed
from test_run_children import family, plan_of, reasons_of
from test_sync import sync
from test_triggers import runs_of
from test_unmerged_blockers import (  # noqa: F401  (the fixtures)
    a_workflow,
    looked,
    the_repo_exists,
)
from workflow_helpers import write_workflow

from cdeck.board import merge_progress
from cdeck.board.models import Task
from cdeck.db import lock_out_other_changes
from cdeck.workflows.models import Run

# ruff: noqa: F811  (the `task` fixture of test_merge_by_hand)
pytestmark = pytest.mark.parallel_sessions(repo=True)


class Held:
    """A call of a fake, held until it is let go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fake: object, name: str) -> None:
        self.reached = threading.Event()
        self.let_go = threading.Event()
        real = getattr(fake, name)

        def held(*arguments, **options):
            self.reached.set()
            assert self.let_go.wait(30)
            return real(*arguments, **options)

        monkeypatch.setattr(fake, name, held)


def progress(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/merge/progress")
    assert response.status_code == 200, response.text
    return response.json()


def body_of(client: TestClient, task_id: int) -> dict:
    shown = assessed(client, task_id)
    return {"title": shown["title"], "method": "merge", "expected_head": shown["head"]}


def post(client: TestClient, task_id: int, body: dict) -> Response:
    return client.post(f"/api/tasks/{task_id}/merge", json=body)


@contextmanager
def working(client: TestClient, task_id: int, held: Held) -> Iterator[None]:
    """A press whose merge is held at `held` while the body runs, and then let end."""
    body = body_of(client, task_id)
    pressed: list[Response] = []
    thread = threading.Thread(target=lambda: pressed.append(post(client, task_id, body)))
    thread.start()
    try:
        assert held.reached.wait(30)
        yield
    finally:
        held.let_go.set()
        thread.join(30)
    assert [r.status_code for r in pressed] == [202]


def refused(response: Response, reason: str = "merge_in_progress") -> None:
    assert (response.status_code, response.json()["reason"]) == (409, reason), response.text


def answered_while_held(client: TestClient, task_id: int, body: dict) -> list[dict]:
    """The messages the app sends for a press, up to the end of the answer. The test client would
    wait for the merge too, so the app is called as a server calls it.
    """
    sent: list[dict] = []
    ended = threading.Event()
    received = False

    async def receive() -> dict:
        nonlocal received
        if received:
            await asyncio.Event().wait()
        received = True
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            ended.set()

    path = f"/api/tasks/{task_id}/merge"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    assert client.portal is not None
    client.portal.start_task_soon(client.app, scope, receive, send)
    assert ended.wait(30)
    return sent


@pytest.mark.parametrize("held_call", ["push_branch", "merge_open_pull_request"])
def test_the_press_answers_while_the_push_or_the_merge_is_still_held(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    task: dict,
    monkeypatch: pytest.MonkeyPatch,
    held_call: str,
) -> None:
    held = Held(monkeypatch, git if held_call == "push_branch" else github, held_call)

    sent = answered_while_held(client, task["id"], body_of(client, task["id"]))

    assert sent[0]["status"] == 202
    assert held.reached.wait(30)
    found = progress(client, task["id"])
    assert (found["state"], found["mode"]) == ("working", "merge-new")
    assert task_of(client, task)["column"] != "done"
    held.let_go.set()
    assert client.app.state.runs is not None
    assert merge_progress.of(client.app.state.engine).wait_until_idle(30)
    assert progress(client, task["id"])["result"]["finished"] is True


def test_a_second_press_a_draft_and_a_resolution_are_refused_and_one_merge_is_made(
    client: TestClient, github: FakeGitHub, task: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = body_of(client, task["id"])

    with working(client, task["id"], Held(monkeypatch, github, "merge_open_pull_request")):
        refused(post(client, task["id"], body))
        api = f"/api/tasks/{task['id']}"
        refused(client.post(f"{api}/pull-request", json={"title": "again"}))
        refused(client.post(f"{api}/merge/resolve"))

    assert kinds(github).count("merge") == 1
    assert [k for k in kinds(github) if k.startswith("create")] == ["create_ready_pull_request"]


def test_a_branch_that_moves_after_the_press_answered_is_not_merged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    task: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = body_of(client, task["id"])
    real = git.branch_head
    moved: list[str] = []

    def moving(*arguments):  # the branch moves as soon as the press has looked at it
        found = real(*arguments)
        if not moved:
            moved.append(
                git.commit_on_branch(Path(project["working_dir"]), task["worktree_branch"])
            )
        return found

    monkeypatch.setattr(git, "branch_head", moving)

    assert post(client, task["id"], body).status_code == 202

    assert progress(client, task["id"])["reason"] == "branch_moved"
    assert github.writes == [] and git.pushed == []


def test_a_title_is_asked_for_at_once_where_a_pull_request_is_opened(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    body = body_of(client, task["id"]) | {"title": " ", "new_pull_request": True}

    response = post(client, task["id"], body)

    assert (response.status_code, response.json()["reason"]) == (422, "pull_request_title_missing")
    assert progress(client, task["id"])["state"] == "none"  # nothing was claimed


def test_a_refusal_at_once_leaves_no_claim_and_the_next_press_merges(
    client: TestClient, task: dict
) -> None:
    refused(
        post(client, task["id"], body_of(client, task["id"]) | {"expected_head": "old"}),
        "branch_moved",
    )

    assert press(client, task["id"]).status_code == 200


def test_the_progress_asks_neither_github_nor_git(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    task: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert press(client, task["id"]).status_code == 200
    for fake in (git, github):
        for name in dir(fake):
            if not name.startswith("_") and callable(getattr(fake, name)):
                monkeypatch.setattr(fake, name, _unasked)

    assert progress(client, task["id"])["state"] == "merged"


def _unasked(*arguments, **options):
    raise AssertionError("asked")


def test_a_refused_press_keeps_what_a_merge_left_of_an_unfinished_task(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    left = merged_but_not_read_back(client, github, task)
    stale = {"expected_head": "old"}

    refused(post(client, task["id"], stale), "branch_moved")

    assert progress(client, task["id"])["result"] == left


# --- no Run begins on a Task while its merge works -------------------------------------------


@pytest.mark.usefixtures("a_workflow")
def test_no_run_begins_by_dispatch_retry_or_any_other_path_while_a_merge_works(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = dispatched(client, task["id"], "go")
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    with working(client, task["id"], Held(monkeypatch, github, "merge_open_pull_request")):
        dispatch = client.post(f"/api/tasks/{task['id']}/runs", json={"workflow_id": "go"})
        refused(dispatch)
        refused(retry_run(client, run["id"]))
        with Session(client.app.state.engine) as db:  # whatever other path adds one
            db.add(
                Run(
                    task_id=task["id"],
                    workflow_id="w",
                    workflow_name="w",
                    workflow={"steps": []},
                    task_title=task["title"],
                )
            )
            with pytest.raises(Exception, match="being merged"):
                db.commit()

    assert [r["state"] for r in client.get(f"/api/tasks/{task['id']}/runs").json()] == ["cancelled"]


@pytest.mark.usefixtures("a_workflow")
def test_a_run_begun_before_the_press_refuses_the_merge(
    client: TestClient, github: FakeGitHub, project: dict, task: dict, workflows: Path
) -> None:
    body = body_of(client, task["id"])
    dispatched(client, task["id"], "go")

    refused(post(client, task["id"], body), "unavailable")

    assert github.writes == []
    assert progress(client, task["id"])["state"] == "none"


def test_a_trigger_waits_for_the_merge_and_begins_its_run_once_the_merge_failed(
    client: TestClient,
    git: FakeGit,
    project: dict,
    task: dict,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_workflow(
        workflows,
        "on-label",
        f"version: 1\nname: on-label\nprojects: [{project['name']}]\n"
        "trigger: {label: build}\nsteps:\n"
        "  - {id: g, type: gate, message: Go, answers: [go]}\n",
    )
    git.push_failure = "the remote said no"
    held = Held(monkeypatch, git, "push_branch")

    with working(client, task["id"], held):
        added = client.post(f"/api/tasks/{task['id']}/labels", json={"name": "build"})
        assert added.status_code in (200, 201), added.text
        assert client.get(f"/api/tasks/{task['id']}/runs").json() == []

    [run] = client.get(f"/api/tasks/{task['id']}/runs").json()
    assert run["workflow_id"] == "on-label"


def claim(client: TestClient, task_id: int) -> None:
    """The claim a working merge holds."""
    with Session(client.app.state.engine) as db:
        lock_out_other_changes(db)
        found = db.get(Task, task_id)
        assert found is not None
        merge_progress.of(db.get_bind()).claim(found)


def test_a_child_task_being_merged_is_left_out_of_run_children(
    client: TestClient, project: dict
) -> None:
    parent, [first, second] = family(client, project, None, None)
    claim(client, second["id"])

    plan = plan_of(client, parent["id"])

    assert reasons_of(plan) == {second["id"]: "merge_in_progress"}


def test_a_delegate_step_begins_nothing_while_a_child_task_is_being_merged(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    git.make_repository(tmp_path)  # as `children_commit` of test_delegate_steps
    git.commits_on_add = True
    mine, run = delegating(client, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    client.app.state.runs.look()  # creates the Child Tasks; the Delegate step is next
    second = child_tasks_of(client, mine, run)[1]
    claim(client, second["id"])

    parent = looked(client, run["id"])
    for _ in range(3):
        parent = looked(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_task_unavailable"
    assert "being merged" in parent["steps"][-1]["failure_message"]
    assert [r["id"] for r in runs_of(client, mine)] == [run["id"]]


# --- a failed merge is shown, and releases the Task ------------------------------------------


def push_fails(git: FakeGit, github: FakeGitHub) -> None:
    git.push_failure = "the remote said no"


def github_refuses(git: FakeGit, github: FakeGitHub) -> None:
    github.merge_failure = "A required check is missing."


def merge_queue(git: FakeGit, github: FakeGitHub) -> None:
    github.merge_is_queued = True


@pytest.mark.parametrize(
    ("break_it", "reason", "words"),
    [
        (push_fails, "push_failed", "the remote said no"),
        (github_refuses, "merge_refused", "A required check is missing."),
        (merge_queue, "merge_refused", "merge queue"),
    ],
)
def test_a_failed_merge_is_shown_and_logged_and_a_new_press_works(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    task: dict,
    caplog: pytest.LogCaptureFixture,
    break_it: Callable[[FakeGit, FakeGitHub], None],
    reason: str,
    words: str,
) -> None:
    break_it(git, github)

    with caplog.at_level(logging.WARNING):
        assert post(client, task["id"], body_of(client, task["id"])).status_code == 202

    found = progress(client, task["id"])
    assert (found["state"], found["reason"]) == ("failed", reason)
    assert words in found["message"]
    assert words in caplog.text
    assert task_of(client, task)["column"] != "done"
    git.push_failure = github.merge_failure = None
    github.merge_is_queued = False
    assert press(client, task["id"]).status_code == 200


def test_an_unexpected_exception_is_shown_and_logged_and_a_new_press_works(
    client: TestClient,
    git: FakeGit,
    task: dict,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = git.push_branch

    def broken(*arguments):
        raise ZeroDivisionError("boom")

    monkeypatch.setattr(git, "push_branch", broken)

    assert post(client, task["id"], body_of(client, task["id"])).status_code == 202

    found = progress(client, task["id"])
    assert (found["state"], found["reason"]) == ("failed", "merge_failed")
    assert found["message"] == f"POST /api/tasks/{task['id']}/merge failed: 500"
    assert "boom" in caplog.text
    monkeypatch.setattr(git, "push_branch", real)
    assert press(client, task["id"]).status_code == 200


def test_a_change_is_published_as_a_merge_starts_and_as_it_fails(
    client: TestClient, git: FakeGit, task: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    git.push_failure = "no"
    body = body_of(client, task["id"])
    states: list[str] = []
    monkeypatch.setattr(
        client.app.state.changes,
        "publish",
        lambda: states.append(
            merge_progress.of(client.app.state.engine).working(task["id"]) and "working" or "not"
        ),
    )

    post(client, task["id"], body)

    assert states[0] == "working"
    assert states[-1] == "not"


def test_a_shutdown_waits_for_the_merges(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited: list[float] = []
    monkeypatch.setattr(
        merge_progress.Merges,
        "wait_until_idle",
        lambda self, timeout: waited.append(timeout) or True,
    )

    client.__exit__(None, None, None)
    client.__enter__()

    assert waited == [60]


# --- what is kept, and what a restart loses --------------------------------------------------


def merged_but_not_read_back(client: TestClient, github: FakeGitHub, task: dict) -> dict:
    """A merge GitHub made whose result could not be read, so that the Task is not finished."""

    def fail() -> None:
        github.merged_failure = "GitHub is down"

    body = body_of(client, task["id"])
    github.after_merge = fail
    assert post(client, task["id"], body).status_code == 202
    github.merged_failure = github.after_merge = None
    return progress(client, task["id"])["result"]


def test_a_merge_github_made_is_finished_by_a_sync_where_nothing_is_remembered(
    client: TestClient, github: FakeGitHub, project: dict, task: dict
) -> None:
    merged_but_not_read_back(client, github, task)
    merge_progress.of(client.app.state.engine).release(task["id"])  # as a restart forgets
    assert progress(client, task["id"])["state"] == "none"

    sync(client, project["id"])

    assert task_of(client, task)["column"] == "done"
    assert kinds(github).count("merge") == 1


def test_the_result_says_finished_once_a_sync_finished_the_task(
    client: TestClient, github: FakeGitHub, project: dict, task: dict
) -> None:
    left = merged_but_not_read_back(client, github, task)
    assert left["finished"] is False and "next Sync" in left["note"]

    sync(client, project["id"])

    found = progress(client, task["id"])["result"]
    assert (found["finished"], found["note"]) == (True, None)


def test_the_result_outlives_the_worktree(client: TestClient, task: dict) -> None:
    assert press(client, task["id"]).status_code == 200

    assert task_of(client, task)["worktree_branch"] is None
    assert progress(client, task["id"])["result"]["finished"] is True


def test_the_result_is_gone_once_the_task_is_taken_up_again(client: TestClient, task: dict) -> None:
    assert press(client, task["id"]).status_code == 200
    assert progress(client, task["id"])["state"] == "merged"

    moved = client.post(f"/api/tasks/{task['id']}/move", json={"column": "next", "position": 0})
    assert moved.status_code == 200, moved.text

    assert progress(client, task["id"])["state"] == "none"


@pytest.mark.parallel_sessions
def test_a_local_merge_answers_while_git_merges(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found, _ = committed(client, session_host, git, project)
    shown = assessed(client, found["id"])
    held = Held(monkeypatch, git, "merge_branch")

    sent = answered_while_held(client, found["id"], {"expected_head": shown["head"]})

    assert sent[0]["status"] == 202
    assert held.reached.wait(30)
    state = progress(client, found["id"])
    assert (state["state"], state["mode"], state["target_branch"]) == (
        "working",
        "merge-local",
        shown["target_branch"],
    )
    held.let_go.set()
    assert merge_progress.of(client.app.state.engine).wait_until_idle(30)
    assert progress(client, found["id"])["result"]["target_branch"] == shown["target_branch"]
