"""`GET /api/runs/{id}/evidence`: what the Run page shows that the Run does not already hold."""

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_sync import REPO
from test_tasks import make_task
from worktree_helpers import with_worktree

from cdeck.git import FileDiff
from cdeck.workflows.models import Run

pytestmark = pytest.mark.parallel_sessions(repo=True)


def add_run(client: TestClient, task: dict) -> int:
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task["id"],
            workflow_id="w",
            workflow_name="w",
            workflow={"steps": []},
            task_title=task["title"],
            state="succeeded",
        )
        db.add(run)
        db.commit()
        return run.id


def evidence(client: TestClient, run_id: int) -> dict:
    response = client.get(f"/api/runs/{run_id}/evidence")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_lines_added_and_removed_in_each_file_come_with_their_totals(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    git.diffs[git.worktrees[worktree.resolve()]] = [
        FileDiff("src/a.py", added=10, removed=2),
        FileDiff("README.md", added=1, removed=0),
    ]

    assert evidence(client, add_run(client, task)) == {
        "files": [
            {"path": "src/a.py", "added": 10, "removed": 2},
            {"path": "README.md", "added": 1, "removed": 0},
        ],
        "added": 11,
        "removed": 2,
        "pull_request_url": None,
    }


def test_the_pull_request_of_the_branch_is_given(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    _, branch = git.worktrees[worktree.resolve()]
    url = github.open_pull_request_on(REPO, branch)

    assert evidence(client, add_run(client, task))["pull_request_url"] == url


def test_a_task_with_no_worktree_branch_has_empty_evidence(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])

    assert evidence(client, add_run(client, task)) == {
        "files": [],
        "added": 0,
        "removed": 0,
        "pull_request_url": None,
    }


def test_a_diff_that_cannot_be_read_is_reported_not_hidden(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = with_worktree(client, session_host, project)
    git.diff_failure = "no default branch"

    response = client.get(f"/api/runs/{add_run(client, task)}/evidence")

    assert response.status_code == 502
    assert "no default branch" in response.json()["message"]


def test_a_run_that_does_not_exist_is_not_found(client: TestClient) -> None:
    assert client.get("/api/runs/999/evidence").status_code == 404
