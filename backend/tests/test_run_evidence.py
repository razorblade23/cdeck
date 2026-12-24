"""`GET /api/runs/{id}/evidence`: what the Run page shows that the Run does not already hold."""

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session
from task_numbers import rotate_numbers
from test_sync import REPO
from test_tasks import make_task
from worktree_helpers import with_worktree

from cdeck.board.models import Task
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
        "conflicts": [],
        "conflicts_unchecked": None,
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
        "conflicts": [],
        "conflicts_unchecked": None,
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


def set_column(client: TestClient, task: dict, column: str) -> None:
    """Put the Task in the column as it is, which moving it would not leave alone: a Task in Done
    has its Worktree removed.
    """
    with Session(client.app.state.engine) as db:
        db.get(Task, task["id"]).column = column
        db.commit()


OLD_GIT = "Conflicts with other Tasks can't be checked: this needs git 2.38 or newer."


def two_tasks(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> tuple[dict, str, dict, str]:
    """Two Tasks with Worktrees, each with its branch: (task, branch, other, other's branch)."""
    task, worktree = with_worktree(client, session_host, project, "mine")
    other, other_worktree = with_worktree(client, session_host, project, "theirs")
    git.commit(worktree)  # each has work of its own, so neither holds the other
    git.commit(other_worktree)
    return (
        task,
        git.worktrees[worktree.resolve()][1],
        other,
        git.worktrees[other_worktree.resolve()][1],
    )


def test_another_tasks_branch_that_clashes_is_named_with_its_files_and_latest_run(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, other, theirs = two_tasks(client, session_host, git, project)
    repository = next(iter(git.worktrees.values()))[0]
    git.clashes[repository, mine, theirs] = ["a.py", "b/c.py"]
    add_run(client, other)
    latest = add_run(client, other)
    number = rotate_numbers(client, project["id"])

    found = evidence(client, add_run(client, task))

    assert found["conflicts"] == [
        {
            "task_id": other["id"],
            "task_number": number[other["id"]],
            "issue_number": None,
            "title": "theirs",
            "files": ["a.py", "b/c.py"],
            "run_id": latest,
        }
    ]
    assert found["conflicts_unchecked"] is None


def test_a_task_with_no_run_has_a_conflict_with_no_run(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, _, theirs = two_tasks(client, session_host, git, project)
    git.clashes[next(iter(git.worktrees.values()))[0], theirs, mine] = ["a.py"]

    [conflict] = evidence(client, add_run(client, task))["conflicts"]

    assert conflict["run_id"] is None


def test_branches_that_merge_cleanly_are_not_reported(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, *_ = two_tasks(client, session_host, git, project)

    found = evidence(client, add_run(client, task))

    assert found["conflicts"] == []
    assert found["conflicts_unchecked"] is None


def test_a_task_in_done_is_not_compared_with(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, other, theirs = two_tasks(client, session_host, git, project)
    git.clashes[next(iter(git.worktrees.values()))[0], mine, theirs] = ["a.py"]
    set_column(client, other, "done")

    assert evidence(client, add_run(client, task))["conflicts"] == []


def test_a_task_in_done_has_no_conflicts_and_nothing_is_asked(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, _, theirs = two_tasks(client, session_host, git, project)
    git.clashes[next(iter(git.worktrees.values()))[0], mine, theirs] = ["a.py"]
    set_column(client, task, "done")

    assert evidence(client, add_run(client, task))["conflicts"] == []
    assert git.conflict_checks == []


def test_a_branch_whose_worktree_directory_is_gone_is_still_compared_by_branch(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, other, theirs = two_tasks(client, session_host, git, project)
    git.clashes[next(iter(git.worktrees.values()))[0], mine, theirs] = ["a.py"]
    with Session(client.app.state.engine) as db:
        db.get(Task, other["id"]).worktree_path = "/gone/for/good"
        db.commit()

    [conflict] = evidence(client, add_run(client, task))["conflicts"]

    assert conflict["task_id"] == other["id"]


def test_a_task_with_no_other_branch_asks_git_nothing(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = with_worktree(client, session_host, project)
    git.git_is_old = True

    found = evidence(client, add_run(client, task))

    assert found["conflicts_unchecked"] is None
    assert git.conflict_checks == []


def test_an_old_git_says_conflicts_cannot_be_checked_and_the_rest_is_given(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, *_ = two_tasks(client, session_host, git, project)
    git.git_is_old = True
    git.diffs[next(iter(git.worktrees.values()))[0], next(iter(git.worktrees.values()))[1]] = [
        FileDiff("a.py", added=1, removed=0)
    ]

    found = evidence(client, add_run(client, task))

    assert found["conflicts"] == []
    assert found["conflicts_unchecked"] == OLD_GIT
    assert found["added"] == 1


def test_a_check_that_fails_is_a_sentence_not_an_error(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, *_ = two_tasks(client, session_host, git, project)
    git.conflict_check_failure = "no default branch"

    found = evidence(client, add_run(client, task))

    assert found["conflicts"] == []
    assert "no default branch" in found["conflicts_unchecked"]


def test_a_branch_that_cannot_be_read_is_named_and_the_others_are_still_checked(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, mine, other, theirs = two_tasks(client, session_host, git, project)
    set_column(client, other, "next")
    third, third_worktree = with_worktree(client, session_host, project, "third")
    git.commit(third_worktree)
    branch = git.worktrees[third_worktree.resolve()][1]
    repository = git.worktrees[third_worktree.resolve()][0]
    git.clashes[repository, mine, branch] = ["x.py"]
    git.unreadable_branches.add(theirs)

    found = evidence(client, add_run(client, task))

    assert [c["task_id"] for c in found["conflicts"]] == [third["id"]]
    assert theirs in found["conflicts_unchecked"]
