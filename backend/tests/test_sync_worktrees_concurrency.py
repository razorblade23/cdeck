"""A Sync's removal of a Worktree and what else happens meanwhile.

Requests here overlap, so the app runs on a database file, as in `test_start_concurrency`.
"""

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_parallel_sessions import updated
from test_start import start, started
from test_start_concurrency import Meanwhile
from test_sync import REPO, sync
from test_sync_worktrees import assert_kept, project, with_worktrees  # noqa: F401  (fixture)
from test_tasks import make_task
from test_worktree_concurrency import client, while_adding  # noqa: F401  (fixture)


def test_a_sync_during_an_opening_in_the_project_keeps_the_task_without_waiting(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,  # noqa: F811
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    other = make_task(client, project["id"], "opened")
    github.close_issue(REPO, 1, "not_planned")
    meanwhile = while_adding(git, lambda: client.post(f"/api/projects/{project['id']}/sync"))

    started(client, other["id"])

    assert meanwhile.got_through is True
    assert meanwhile.response().json()["last_error"] is None
    assert_kept(client, task, worktree)

    sync(client, project["id"])

    assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert not worktree.exists()


def test_a_start_during_the_removal_waits_until_the_task_is_gone(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,  # noqa: F811
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    meanwhile = Meanwhile(lambda: start(client, task["id"]))
    git.during_remove = meanwhile

    sync(client, project["id"])

    assert meanwhile.got_through is False  # it waited for the removal
    assert meanwhile.response().status_code == 404
    assert len(session_host.launches) == 1  # only the one before the Sync
    assert not worktree.exists()


@pytest.mark.parametrize("change", ["its repo is unlinked", "a Session of it appears"])
def test_a_task_changed_while_its_worktree_is_removed_is_kept(
    client: TestClient,  # noqa: F811
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,  # noqa: F811
    change: str,
) -> None:
    [(task, worktree)] = with_worktrees(client, github, session_host, project, 1)
    github.close_issue(REPO, 1, "not_planned")
    if change == "its repo is unlinked":
        git.during_remove = lambda: updated(client, project["id"], github_repo=None)
    else:
        git.during_remove = lambda: session_host.open(task["id"])

    sync(client, project["id"])

    kept = client.get(f"/api/tasks/{task['id']}")
    assert kept.status_code == 200
    assert kept.json()["worktree_path"] is None  # removed, as it held nothing unfinished
    assert not worktree.exists()
