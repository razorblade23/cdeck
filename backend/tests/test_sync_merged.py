"""Sync finishes a Task whose Pull request was merged, Linked or Local, and only once."""

from datetime import UTC, datetime, timedelta

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from test_blockers import block
from test_sync import REPO
from test_tasks import make_task
from worktree_helpers import run_once

pytestmark = pytest.mark.parallel_sessions(repo=True)


@pytest.fixture(autouse=True)
def the_repo_exists(github: FakeGitHub) -> None:
    github.add_repo(REPO)


def with_branch(client: TestClient, host: FakeSessionHost, project: dict, title: str = "t") -> dict:
    """A Local Task in Later with a Worktree, and so a branch."""
    task = make_task(client, project["id"], title)
    run_once(client, host, task["id"])
    moved(client, task["id"], "later")
    return client.get(f"/api/tasks/{task['id']}").json()


def column_of(client: TestClient, task: dict) -> str:
    return client.get(f"/api/tasks/{task['id']}").json()["column"]


def test_a_merged_pull_request_finishes_a_local_task_and_frees_what_it_blocked(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    waiting = make_task(client, project["id"], "waiting")
    assert block(client, waiting["id"], task["id"]).status_code == 200
    assert client.get(f"/api/tasks/{waiting['id']}").json()["blocked"] is True
    url = github.merge_pull_request(REPO, task["worktree_branch"], 31)

    assert sync_and_take_on(client, project["id"])["last_error"] is None

    done = client.get(f"/api/tasks/{task['id']}").json()
    assert done["column"] == "done"
    assert done["finished_at"] is not None
    assert done["merged_pull_request_url"] == url
    assert client.get(f"/api/tasks/{waiting['id']}").json()["blocked"] is False


def test_a_linked_task_is_finished_by_its_merge_too(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    github.open_issue(REPO, 5, "linked")
    sync_and_take_on(client, project["id"])
    [task] = [t for t in client.get(f"/api/projects/{project['id']}/board").json()["later"]]
    run_once(client, session_host, task["id"])
    moved(client, task["id"], "later")
    branch = client.get(f"/api/tasks/{task['id']}").json()["worktree_branch"]
    github.merge_pull_request(REPO, branch, 32)

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "done"


def test_a_pull_request_closed_without_merging_changes_nothing(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.open_pull_request_on(REPO, task["worktree_branch"], 33)
    github.close_pull_request(REPO, task["worktree_branch"])

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert after["column"] == "later"
    assert after["merged_pull_request_url"] is None


def test_a_task_moved_out_of_done_stays_where_it_was_put(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 34)
    sync_and_take_on(client, project["id"])
    assert column_of(client, task) == "done"

    moved(client, task["id"], "later")
    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "later"


def test_a_newer_merge_on_the_same_branch_finishes_it_again(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 35)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], "later")
    url = github.merge_pull_request(REPO, task["worktree_branch"], 36)

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert (after["column"], after["merged_pull_request_url"]) == ("done", url)


def test_a_merge_from_before_the_task_existed_is_not_its_own(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    long_ago = datetime.now(UTC) - timedelta(days=30)
    github.merge_pull_request(REPO, task["worktree_branch"], 37, created_at=long_ago)

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "later"


@pytest.mark.parametrize("head_repo", ["someone/fork", None])
def test_a_merge_from_a_fork_of_the_same_branch_name_is_not_its_own(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    head_repo: str | None,
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 38, head_repo=head_repo)

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "later"


def test_a_parent_with_a_child_still_open_is_not_moved_but_says_it_was_merged(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    parent = with_branch(client, session_host, project, "parent")
    make_task(client, project["id"], "child", parent_id=parent["id"])
    url = github.merge_pull_request(REPO, parent["worktree_branch"], 39)

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{parent['id']}").json()
    assert after["column"] == "later"
    assert after["merged_pull_request_url"] == url


def test_a_parent_merged_in_the_same_sync_as_its_child_is_finished_after_it(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    parent = with_branch(client, session_host, project, "parent")
    child = make_task(client, project["id"], "child", parent_id=parent["id"])
    run_once(client, session_host, child["id"])
    child = client.get(f"/api/tasks/{child['id']}").json()
    github.merge_pull_request(REPO, parent["worktree_branch"], 40)
    github.merge_pull_request(REPO, child["worktree_branch"], 41)

    sync_and_take_on(client, project["id"])

    assert column_of(client, child) == "done"
    assert column_of(client, parent) == "done"


def test_failing_to_read_merges_leaves_the_rest_of_the_sync_and_is_tried_again(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 42)
    github.merged_failure = "GitHub is busy."
    github.open_issue(REPO, 8, "new issue")

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    assert column_of(client, task) == "later"
    assert [
        t["issue_number"]
        for t in client.get(f"/api/projects/{project['id']}/board").json()["later"]
    ].count(8) == 1

    github.merged_failure = None
    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "done"


def test_only_tasks_not_in_done_that_have_a_branch_are_asked_in_one_call(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    first = with_branch(client, session_host, project, "first")
    second = with_branch(client, session_host, project, "second")
    finished = with_branch(client, session_host, project, "finished")
    moved(client, finished["id"], "done")
    make_task(client, project["id"], "no branch")

    sync_and_take_on(client, project["id"])

    assert github.merged_reads == [
        (REPO, tuple(sorted([first["worktree_branch"], second["worktree_branch"]])))
    ]


def test_nothing_is_asked_when_no_task_has_a_branch(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    make_task(client, project["id"], "no branch")

    sync_and_take_on(client, project["id"])

    assert github.merged_reads == []


def test_a_task_finished_by_hand_and_reopened_is_not_finished_by_the_earlier_merge(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 43)
    moved(client, task["id"], "done")  # by hand, before any Sync saw the merge
    moved(client, task["id"], "later")

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "later"


def test_a_task_reopened_after_a_merge_is_not_finished_by_it_again(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 44)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], "later")

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "later"


def test_a_merge_after_the_task_was_reopened_finishes_it(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = with_branch(client, session_host, project)
    github.merge_pull_request(REPO, task["worktree_branch"], 45)
    moved(client, task["id"], "done")
    moved(client, task["id"], "later")
    sync_and_take_on(client, project["id"])
    assert column_of(client, task) == "later"
    github.merge_pull_request(REPO, task["worktree_branch"], 46)

    sync_and_take_on(client, project["id"])

    assert column_of(client, task) == "done"
