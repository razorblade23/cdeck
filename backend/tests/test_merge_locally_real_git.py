"""Merging a Task with git through the HTTP API and the real git adapter (ADR-0050), in the three
set-ups the merge has: no `origin`, an `origin` that is not on GitHub, and a main checkout with
uncommitted work. The Task is finished as a merged Pull request finishes it.
"""

import stat
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from git_repository import GitRepositories
from git_repository import git as run_git
from helpers import moved
from sqlmodel import Session
from test_merge_by_hand import came_of
from test_projects import make_project
from test_tasks import make_task
from test_unmerged_blockers import a_workflow, looked, waiting_on  # noqa: F401
from worktree_helpers import run_once, updated

from cdeck.board.models import Task
from cdeck.git import GitCli

pytestmark = [pytest.mark.heavy, pytest.mark.parallel_sessions()]


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture
def git(tmp_path: Path) -> GitCli:
    return GitCli(tmp_path / "data" / "worktrees")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    found = tmp_path / "repository"
    GitRepositories().make_repository(found)
    (found / "base.txt").write_text("base\n")
    run_git(found, "add", "--", "base.txt")
    run_git(found, "commit", "--quiet", "-m", "base")
    return found


@pytest.fixture
def project(client: TestClient, repository: Path) -> dict:
    found = make_project(client, repository)
    return updated(client, found["id"], parallel_sessions=True)


def with_work(
    client: TestClient, host: FakeSessionHost, project: dict, name: str = "a.txt", text: str = "x\n"
) -> tuple[dict, Path]:
    """A Task whose Worktree branch has a commit of its own, and no live Session."""
    task = make_task(client, project["id"], "the work")
    worktree = run_once(client, host, task["id"])
    moved(client, task["id"], "later")  # out of Now, which has a WIP limit
    (worktree / name).write_text(text)
    run_git(worktree, "add", "--", name)
    run_git(worktree, "commit", "--quiet", "-m", "work")
    return client.get(f"/api/tasks/{task['id']}").json(), worktree


def press(client: TestClient, task_id: int) -> object:
    shown = client.get(f"/api/tasks/{task_id}/merge").json()
    pressed = client.post(f"/api/tasks/{task_id}/merge", json={"expected_head": shown["head"]})
    return came_of(client, task_id, pressed)


def add_origin(tmp_path: Path, repository: Path) -> Path:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    run_git(origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
    run_git(repository, "remote", "add", "origin", str(origin))
    run_git(repository, "push", "--quiet", "origin", "main:trunk")
    run_git(repository, "fetch", "--quiet", "origin")
    run_git(repository, "remote", "set-head", "origin", "trunk")
    return origin


def parents(directory: Path, commit: str) -> list[str]:
    return run_git(directory, "rev-list", "--parents", "-n1", commit).split()[1:]


def recorded(client: TestClient, task_id: int) -> Task:
    with Session(client.app.state.engine) as db:
        found = db.get(Task, task_id)
        assert found is not None
        db.expunge(found)
        return found


def test_with_no_origin_merge_makes_a_merge_commit_on_main_and_finishes_the_task(
    client: TestClient, session_host: FakeSessionHost, project: dict, repository: Path
) -> None:
    task, worktree = with_work(client, session_host, project)
    tip = run_git(worktree, "rev-parse", "HEAD")
    before = run_git(repository, "rev-parse", "main")

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    commit = run_git(repository, "rev-parse", "main")
    assert response.json()["merge_commit"] == commit
    assert parents(repository, commit) == [before, tip]
    assert run_git(repository, "log", "-1", "--format=%s", commit) == (
        f"Merge branch '{task['worktree_branch']}' (T-{task['id']} the work)"
    )
    assert (repository / "a.txt").read_text() == "x\n"
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] == "done"
    assert recorded(client, task["id"]).merge_commit == commit
    assert not worktree.exists()


def test_with_no_origin_a_run_waiting_for_the_task_starts_after_the_merge(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, _ = with_work(client, session_host, project)
    _, run = waiting_on(client, task, project)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"

    assert press(client, task["id"]).status_code == 200

    assert looked(client, run["id"])["state"] == "at_gate"


def test_with_a_bare_origin_the_merge_is_pushed_and_the_main_checkout_is_left_alone(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    tmp_path: Path,
) -> None:
    origin = add_origin(tmp_path, repository)
    task, worktree = with_work(client, session_host, project)
    tip = run_git(worktree, "rev-parse", "HEAD")
    trunk = run_git(origin, "rev-parse", "trunk")
    main = run_git(repository, "rev-parse", "main")
    shown = client.get(f"/api/tasks/{task['id']}/merge").json()
    assert (shown["target_branch"], shown["pushes"]) == ("trunk", True)

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    commit = run_git(origin, "rev-parse", "trunk")
    assert parents(origin, commit) == [trunk, tip]
    assert response.json()["merge_commit"] == commit
    assert run_git(repository, "rev-parse", "main") == main
    assert not (repository / "a.txt").exists()
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] == "done"


def test_with_a_bare_origin_a_run_waiting_for_the_task_starts_after_the_merge(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    tmp_path: Path,
) -> None:
    add_origin(tmp_path, repository)
    task, _ = with_work(client, session_host, project)
    _, run = waiting_on(client, task, project)

    assert press(client, task["id"]).status_code == 200

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_push_a_hook_refuses_merges_nothing_and_leaves_the_task_where_it_is(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    tmp_path: Path,
) -> None:
    origin = add_origin(tmp_path, repository)
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    task, worktree = with_work(client, session_host, project)
    trunk = run_git(origin, "rev-parse", "trunk")

    response = press(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "push_failed")
    assert "protected branch" in response.json()["message"]
    assert run_git(origin, "rev-parse", "trunk") == trunk
    assert worktree.exists()
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] != "done"


def test_a_conflict_is_refused_and_nothing_moves(
    client: TestClient, session_host: FakeSessionHost, project: dict, repository: Path
) -> None:
    task, worktree = with_work(client, session_host, project, "base.txt", "theirs\n")
    (repository / "base.txt").write_text("ours\n")
    run_git(repository, "commit", "--quiet", "-am", "ours")
    main = run_git(repository, "rev-parse", "main")

    response = press(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "conflict")
    assert run_git(repository, "rev-parse", "main") == main
    assert (repository / "base.txt").read_text() == "ours\n"
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] != "done"


def test_uncommitted_changes_that_do_not_overlap_are_kept_by_the_merge(
    client: TestClient, session_host: FakeSessionHost, project: dict, repository: Path
) -> None:
    task, _ = with_work(client, session_host, project)
    (repository / "base.txt").write_text("mine\n")

    assert press(client, task["id"]).status_code == 200

    assert (repository / "base.txt").read_text() == "mine\n"
    assert (repository / "a.txt").exists()


def test_uncommitted_changes_that_overlap_refuse_the_merge_and_change_nothing(
    client: TestClient, session_host: FakeSessionHost, project: dict, repository: Path
) -> None:
    task, worktree = with_work(client, session_host, project)
    (repository / "a.txt").write_text("mine\n")
    main = run_git(repository, "rev-parse", "main")

    response = press(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "uncommitted_changes")
    assert f"commit or stash your changes in {repository}".lower() in (
        response.json()["message"].lower()
    )
    assert run_git(repository, "rev-parse", "main") == main
    assert (repository / "a.txt").read_text() == "mine\n"
    assert worktree.exists()
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] != "done"


def test_a_detached_main_checkout_is_refused_with_the_reason(
    client: TestClient, session_host: FakeSessionHost, project: dict, repository: Path
) -> None:
    task, _ = with_work(client, session_host, project)
    run_git(repository, "switch", "--quiet", "--detach")

    shown = client.get(f"/api/tasks/{task['id']}/merge").json()
    response = press(client, task["id"])

    assert "on no branch" in shown["refusal"]
    assert (response.status_code, response.json()["reason"]) == (409, "unavailable")
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] != "done"
