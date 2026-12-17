"""Only a Pull request merged into the default branch frees a Run waiting on an Unmerged blocker,
and Sync asks about blockers in Done and their ancestors too (ADR-0040).
"""

from datetime import timedelta

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_sync import REPO, sync
from test_unmerged_blockers import (  # noqa: F401  (the fixtures)
    AGENT,
    a_workflow,
    finish,
    held,
    looked,
    the_repo_exists,
    waiting_on,
    with_commits,
)

from cdeck.board.models import utcnow

pytestmark = pytest.mark.parallel_sessions(repo=True)


def blocker_and_run(client, git, host, project):
    blocker = with_commits(client, git, host, project)
    _, run = waiting_on(client, blocker, project)
    finish(client, blocker["id"], headers=AGENT)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"
    return blocker, run


def test_a_merge_into_the_default_branch_frees_the_run_of_a_blocker_in_done(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker, run = blocker_and_run(client, git, session_host, project)
    github.merge_pull_request(REPO, blocker["worktree_branch"], 7, merge_commit="a" * 40)

    sync(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"
    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "done"


def test_a_merge_into_another_branch_does_not_free_the_run(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker, run = blocker_and_run(client, git, session_host, project)
    github.merge_pull_request(REPO, blocker["worktree_branch"], 7, into_default=False)

    sync(client, project["id"])

    after = looked(client, run["id"])
    assert after["queued_for"] == "task_blocked"
    assert held(after) == [(blocker["id"], "unmerged")]


def test_a_newer_merge_into_another_branch_does_not_hide_an_older_one_into_the_default(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker, run = blocker_and_run(client, git, session_host, project)
    branch = blocker["worktree_branch"]
    now = utcnow()
    github.merge_pull_request(REPO, branch, 7, merged_at=now - timedelta(seconds=5))
    github.merge_pull_request(REPO, branch, 8, merged_at=now, into_default=False)

    sync(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_merge_into_the_default_is_recorded_though_the_pull_request_was_seen_before(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker, run = blocker_and_run(client, git, session_host, project)
    branch = blocker["worktree_branch"]
    now = utcnow()
    github.merge_pull_request(REPO, branch, 8, merged_at=now, into_default=False)
    sync(client, project["id"])
    assert looked(client, run["id"])["queued_for"] == "task_blocked"
    github.merge_pull_request(REPO, branch, 7, merged_at=now - timedelta(seconds=5))

    sync(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_merge_into_another_branch_still_finishes_a_task_not_in_done(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    task = with_commits(client, git, session_host, project)
    url = github.merge_pull_request(REPO, task["worktree_branch"], 9, into_default=False)

    sync(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert (after["column"], after["merged_pull_request_url"]) == ("done", url)


def test_sync_asks_about_a_blocker_in_done_only_while_a_run_waits_for_it(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker = with_commits(client, git, session_host, project)
    finish(client, blocker["id"], headers=AGENT)
    sync(client, project["id"])
    assert all(blocker["worktree_branch"] not in branches for _, branches in github.merged_reads)

    waiting_on(client, blocker, project)
    sync(client, project["id"])

    assert blocker["worktree_branch"] in github.merged_reads[-1][1]
