"""A Start or Resume of a Task whose Worktree directory is gone makes it again from the Task's
branch.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from test_resume import resume, resumed
from test_start import start, started
from test_tasks import make_task
from test_worktree_failures import assert_refused
from worktree_helpers import directory, removed, run_once, updated

from cdeck.session_host import ResumedConversation

pytestmark = pytest.mark.parallel_sessions


@pytest.mark.parametrize("switch", [True, False], ids=["switched on", "switched off"])
@pytest.mark.parametrize("request_", [started, resumed], ids=["Start", "Resume"])
def test_a_deleted_worktree_is_made_again_from_the_tasks_branch(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    switch: bool,
    request_: Callable[..., Response],
) -> None:
    repository = Path(project["working_dir"])
    task = make_task(client, project["id"], "first title")
    old = run_once(client, session_host, task["id"])
    branch = git.branch_of(old)
    git.commit(old)
    work = git.head_of(old)
    git.commit(repository)  # the main checkout has moved on
    client.patch(f"/api/tasks/{task['id']}", json={"title": "second title"})
    updated(client, project["id"], parallel_sessions=switch)
    shutil.rmtree(old)

    request_(client, task["id"])

    made = directory(session_host)
    assert made.is_dir()
    assert made.parent == git.worktrees_directory
    assert (git.branch_of(made), git.head_of(made)) == (branch, work)
    assert git.worktrees_of(repository) == [made]
    assert list(git.branches_of(repository)) == [branch]
    session_host.end(task["id"])
    resumed(client, task["id"])
    assert directory(session_host) == made  # it is the Task's Worktree now
    assert len(git.added) == 2


def test_a_resume_in_a_recreated_worktree_continues_the_tasks_conversation(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    old = run_once(client, session_host, task["id"])
    begun = session_host.launches[-1].conversation.id
    shutil.rmtree(old)

    resumed(client, task["id"])

    assert directory(session_host) != old
    assert session_host.launches[-1].conversation == ResumedConversation(begun)


def test_a_new_branch_is_made_only_if_the_tasks_branch_is_gone(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task = make_task(client, project["id"], "first title")
    old = run_once(client, session_host, task["id"])
    git.commit(old)
    git.commit(repository)
    client.patch(f"/api/tasks/{task['id']}", json={"title": "second title"})
    shutil.rmtree(old)
    git.delete_branch(repository, f"cdeck/{task['id']}-first-title")

    resumed(client, task["id"])

    made = directory(session_host)
    assert git.branch_of(made) == f"cdeck/{task['id']}-second-title"
    assert git.head_of(made) == git.head_of(repository)
    assert git.worktrees_of(repository) == [made]
    assert list(git.branches_of(repository)) == [git.branch_of(made)]


@pytest.mark.parametrize("switch", [True, False], ids=["switched on", "switched off"])
def test_a_task_whose_worktree_was_removed_reuses_its_branch_only_with_the_switch_on(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    switch: bool,
) -> None:
    repository = Path(project["working_dir"])
    task = make_task(client, project["id"])
    old = run_once(client, session_host, task["id"])
    branch = git.branch_of(old)
    git.commit(old)
    work = git.head_of(old)
    removed(client, task["id"])
    updated(client, project["id"], parallel_sessions=switch)

    resumed(client, task["id"])

    assert list(git.branches_of(repository)) == [branch]
    if switch:
        made = directory(session_host)
        assert (git.branch_of(made), git.head_of(made)) == (branch, work)
    else:
        assert session_host.launches[-1].working_dir == project["working_dir"]
        assert git.worktrees_of(repository) == []


def deleted(client: TestClient, session_host: FakeSessionHost, project: dict) -> tuple[dict, Path]:
    """A Task whose Worktree was deleted by hand."""
    task = make_task(client, project["id"], "deleted")
    worktree = run_once(client, session_host, task["id"])
    shutil.rmtree(worktree)
    return task, worktree


@pytest.mark.parametrize("request_", [started, resumed], ids=["Start", "Resume"])
def test_a_worktree_forgotten_while_the_working_directory_was_missing_is_made_again(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    request_: Callable[..., Response],
) -> None:
    repository = Path(project["working_dir"])
    task, old = deleted(client, session_host, project)
    branch = git.branch_of(old)
    away = repository.with_name("away")
    repository.rename(away)
    assert removed(client, task["id"])["worktree_path"] is None
    away.rename(repository)
    assert git.worktrees_of(repository) == [old]  # git keeps its registration

    request_(client, task["id"])

    made = directory(session_host)
    assert git.branch_of(made) == branch
    assert git.worktrees_of(repository) == [made]
    assert list(git.branches_of(repository)) == [branch]


def check_out_elsewhere(git: FakeGit, repository: Path, worktree: Path) -> str:
    branch = git.branch_of(worktree)
    del git.worktrees[worktree]  # pruned by the user, so that another checkout can have it
    git.check_out(repository, branch)
    return "already"


def lock(git: FakeGit, repository: Path, worktree: Path) -> str:
    git.lock(repository, worktree)
    return "locked"


def fill_the_disk(git: FakeGit, repository: Path, worktree: Path) -> str:
    git.add_failure = "fatal: the disk is full"
    return "the disk is full"


@pytest.mark.parametrize("switch", [True, False], ids=["switched on", "switched off"])
@pytest.mark.parametrize("obstacle", [check_out_elsewhere, lock, fill_the_disk])
def test_a_worktree_that_cannot_be_made_again_refuses_with_the_reason(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    obstacle: Callable[[FakeGit, Path, Path], str],
    switch: bool,
) -> None:
    repository = Path(project["working_dir"])
    task, old = deleted(client, session_host, project)
    holder = make_task(client, project["id"], "holder")
    started(client, holder["id"])
    updated(client, project["id"], parallel_sessions=switch)
    reason = obstacle(git, repository, old)
    branches = git.branches_of(repository)

    message = assert_refused(
        client,
        session_host,
        project,
        task,
        "worktree_failed",
        resume,
        stop_session_task_ids=[holder["id"]],
    )

    assert reason in message
    assert git.branches_of(repository) == branches
    assert len(git.added) == 2  # the Task's and the holder's: none in place of the deleted one


@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_a_launch_that_fails_after_recreation_removes_only_the_new_directory(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    request_: Callable[..., Response],
) -> None:
    repository = Path(project["working_dir"])
    task, _ = deleted(client, session_host, project)
    branches = git.branches_of(repository)  # the Task's is still where it began
    session_host.launch_failure = "Claude Code exited right after starting."

    assert_refused(client, session_host, project, task, "launch_failed", request_)

    assert len(git.added) == 2
    assert not Path(git.added[-1].path).exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches
    session_host.launch_failure = None
    resumed(client, task["id"])
    assert [git.branch_of(directory(session_host))] == list(branches)


def test_a_launch_that_fails_after_a_new_branch_was_made_removes_that_too(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, old = deleted(client, session_host, project)
    git.delete_branch(repository, git.branch_of(old))
    session_host.launch_failure = "Claude Code exited right after starting."

    assert_refused(client, session_host, project, task, "launch_failed", resume)

    assert len(git.added) == 2
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == {}


def test_switched_off_while_a_worktree_is_made_again_the_task_still_gets_it(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, _ = deleted(client, session_host, project)
    git.during_add = lambda: updated(client, project["id"], parallel_sessions=False)

    resumed(client, task["id"])

    assert [directory(session_host)] == git.worktrees_of(Path(project["working_dir"]))
