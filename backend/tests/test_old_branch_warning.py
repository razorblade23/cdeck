"""A waiting Run's page warns that the Task's branch lacks the work of a blocker known to be
merged (ADR-0039). It is worked out from git when the page is read.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatched
from test_sync import REPO, sync
from test_tasks import make_task
from test_unmerged_blockers import (
    AGENT,
    block,
    finish,
    merge_in_git,
    with_commits,
)
from workflow_helpers import write_workflow

pytestmark = pytest.mark.parallel_sessions(repo=True)

GATE = (
    "version: 1\nprojects: [{project}]\nsteps:\n  - id: ask\n    type: gate\n    message: Go?\n"
    "    answers: [go, no]\n"
)


@pytest.fixture(autouse=True)
def the_repo_exists(github: FakeGitHub, workflows: Path, project: dict) -> None:
    github.add_repo(REPO)
    write_workflow(workflows, "go", GATE.format(project=project["name"]))


def lacks(client: TestClient, run: dict) -> list[int]:
    response = client.get(f"/api/runs/{run['id']}/old-branch")
    assert response.status_code == 200, response.text
    return [b["id"] for b in response.json()["blockers"]]


def next_up(client: TestClient, blocker: dict, task: dict | None = None) -> tuple[dict, dict]:
    """A Task blocked by `blocker` (one with a branch already, if given), and its Run."""
    task = task or make_task(client, blocker["project_id"], "next up")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    return task, dispatched(client, task["id"], "go")


def test_a_branch_made_before_the_blocker_was_merged_lacks_its_work(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    old = with_commits(client, git, session_host, project, "old")
    _, run = next_up(client, blocker, old)
    finish(client, blocker["id"], headers=AGENT)
    assert lacks(client, run) == []  # not known to be merged yet

    merge_in_git(git, project, blocker)
    sync(client, project["id"])

    response = client.get(f"/api/runs/{run['id']}/old-branch").json()
    assert response["blockers"] == [{"id": blocker["id"], "title": "blocker"}]


def test_a_branch_made_after_the_merge_has_the_work(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    sync(client, project["id"])
    fresh = with_commits(client, git, session_host, project, "fresh")
    _, run = next_up(client, blocker, fresh)

    assert lacks(client, run) == []


def test_a_branch_that_took_in_the_blockers_branch_has_the_work(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    old = with_commits(client, git, session_host, project, "old")
    _, run = next_up(client, blocker, old)
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    sync(client, project["id"])
    repository = Path(project["working_dir"])
    git.merge_branch_into(repository, old["worktree_branch"], blocker["worktree_branch"])

    assert lacks(client, run) == []


def test_a_squash_merge_commit_in_the_branch_counts_and_one_it_lacks_does_not(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    old = with_commits(client, git, session_host, project, "old")
    _, run = next_up(client, blocker, old)
    squashed = "a" * 40
    github.merge_pull_request(REPO, blocker["worktree_branch"], 7, merge_commit=squashed)
    sync(client, project["id"])

    assert lacks(client, run) == [blocker["id"]]  # the commit isn't in the repository at all

    git.merge_into_default(Path(project["working_dir"]), squashed)
    later = with_commits(client, git, session_host, project, "later")
    _, run_on_later = next_up(client, blocker, later)
    assert lacks(client, run_on_later) == []
    assert lacks(client, run) == [blocker["id"]]  # the old branch still lacks it


def test_a_blocker_you_put_in_done_gives_no_warning(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    old = with_commits(client, git, session_host, project, "old")
    _, run = next_up(client, blocker, old)
    finish(client, blocker["id"])

    assert lacks(client, run) == []


def test_a_task_with_no_branch_has_nothing_to_lack(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, "blocker")
    _, run = next_up(client, blocker)
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    sync(client, project["id"])

    assert lacks(client, run) == []
