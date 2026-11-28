"""A Project keeps its working directory for as long as it has a Worktree."""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from sqlmodel import Session
from test_parallel_sessions import shown, switched_on, update, updated
from test_projects import make_project
from test_resume import resume, resumed
from test_tasks import make_task
from test_worktree_sessions import directory, run_once

from cdeck.board.models import Task


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


@pytest.fixture
def other(git: FakeGit, tmp_path: Path) -> Path:
    """Another repository to change the working directory to."""
    directory = tmp_path / "other"
    git.make_repository(directory)
    return directory


def worktree_of_a_new_task(
    client: TestClient, session_host: FakeSessionHost, project: dict, title: str = "task"
) -> tuple[dict, Path]:
    """A Task with a Worktree and no live Session."""
    task = make_task(client, project["id"], title)
    return task, run_once(client, session_host, task["id"])


@pytest.mark.parametrize("switch", [True, False], ids=["switched on", "switched off"])
def test_changing_the_working_directory_with_a_worktree_is_refused_and_nothing_is_saved(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    other: Path,
    switch: bool,
) -> None:
    task, worktree = worktree_of_a_new_task(client, session_host, project, "keeper")
    project = updated(client, project["id"], parallel_sessions=switch)

    refusal = update(
        client,
        project["id"],
        working_dir=str(other),
        name="renamed",
        github_repo="octo/repo",
        parallel_sessions=not switch,
    )

    assert refusal.status_code == 409, refusal.text
    assert refusal.json()["reason"] == "project_has_worktrees"
    assert refusal.json()["task_id"] == task["id"]
    assert "keeper" in refusal.json()["message"]
    assert str(worktree) in refusal.json()["message"]
    assert shown(client, project["id"]) == project
    assert worktree.is_dir()


def test_a_worktree_deleted_by_hand_does_not_block_the_change_which_forgets_it(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    other: Path,
) -> None:
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    shutil.rmtree(worktree)

    updated(client, project["id"], working_dir=str(other))
    resumed(client, task["id"])

    # The Task has none, so one of the new repository is made for it.
    made = directory(session_host)
    assert made != worktree
    assert git.worktrees_of(other) == [made]


def assert_still_the_tasks(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    task: dict,
    branch: str,
) -> None:
    """The Task still has its deleted Worktree: even with the switch off, which leaves a Task
    without one in the main checkout, a Resume makes it again.
    """
    updated(client, project["id"], parallel_sessions=False)
    resumed(client, task["id"])
    assert session_host.launches[-1].working_dir != project["working_dir"]
    assert git.branch_of(directory(session_host)) == branch


def deleted_in_a_repository_with_a_folder(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> tuple[dict, Path, Path]:
    """A Task whose Worktree was deleted by hand, with its path, and a folder of the repository,
    committed before the Worktree was made.
    """
    repository = Path(project["working_dir"])
    git.commit_folder(repository, "apps")
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    shutil.rmtree(worktree)
    return task, worktree, repository / "apps"


def test_after_a_change_within_the_repository_a_deleted_worktree_is_made_again(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, _, folder = deleted_in_a_repository_with_a_folder(client, git, session_host, project)
    [branch] = git.branches_of(repository)

    updated(client, project["id"], working_dir=str(folder))
    assert git.worktrees_of(repository) == []  # nothing stays registered for what is forgotten
    resumed(client, task["id"])

    [made] = git.worktrees_of(repository)
    assert directory(session_host) == made / "apps"
    assert git.branch_of(made) == branch


def test_a_change_to_another_repository_removes_the_deleted_worktrees_registration(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    other: Path,
) -> None:
    repository = Path(project["working_dir"])
    deleted_in_a_repository_with_a_folder(client, git, session_host, project)
    branches = git.branches_of(repository)

    updated(client, project["id"], working_dir=str(other))

    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


def test_a_locked_registration_of_a_deleted_worktree_stays_and_does_not_block_the_change(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree, folder = deleted_in_a_repository_with_a_folder(
        client, git, session_host, project
    )
    git.lock(repository, worktree)

    updated(client, project["id"], working_dir=str(folder))
    refusal = resume(client, task["id"])

    assert git.worktrees_of(repository) == [worktree]
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "worktree_failed")
    assert "already" in refusal.json()["message"]


@pytest.mark.parametrize("refused_for", ["another Worktree", "a name that is taken"])
def test_a_refused_change_removes_no_registration(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    refused_for: str,
) -> None:
    repository = Path(project["working_dir"])
    _, _, folder = deleted_in_a_repository_with_a_folder(client, git, session_host, project)
    changes = {"working_dir": str(folder)}
    if refused_for == "another Worktree":
        worktree_of_a_new_task(client, session_host, project, "kept")
    else:
        changes["name"] = make_project(client, tmp_path, "taken")["name"]
    registered = git.worktrees_of(repository)

    refusal = update(client, project["id"], **changes)

    assert refusal.is_client_error, refusal.text
    assert git.worktrees_of(repository) == registered


def test_a_worktree_still_there_blocks_the_change_though_another_was_deleted_by_hand(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    other: Path,
) -> None:
    gone_task, gone = worktree_of_a_new_task(client, session_host, project, "gone")
    kept_task, _ = worktree_of_a_new_task(client, session_host, project, "kept")
    branch = git.branch_of(gone)
    shutil.rmtree(gone)

    refusal = update(client, project["id"], working_dir=str(other))

    assert refusal.status_code == 409, refusal.text
    assert refusal.json()["task_id"] == kept_task["id"]
    # Nothing is forgotten by a change that is refused.
    assert_still_the_tasks(client, git, session_host, project, gone_task, branch)


def break_it(worktree: Path) -> None:
    (worktree / ".git").unlink()


def replace_with_a_file(worktree: Path) -> None:
    shutil.rmtree(worktree)
    worktree.write_text("in the way")


@pytest.mark.parametrize("damage", [break_it, replace_with_a_file])
def test_a_broken_worktree_blocks_the_change(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    other: Path,
    damage: Callable[[Path], None],
) -> None:
    _, worktree = worktree_of_a_new_task(client, session_host, project)
    damage(worktree)

    refusal = update(client, project["id"], working_dir=str(other))

    assert (refusal.status_code, refusal.json()["reason"]) == (409, "project_has_worktrees")


def recorded_branch(client: TestClient, task_id: int) -> str | None:
    """The branch stored for the Task, which the API does not show."""
    with Session(client.app.state.engine) as db:
        return db.get_one(Task, task_id).worktree_branch


def test_a_change_within_the_repository_keeps_the_branches_of_tasks(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    branch = git.branch_of(worktree)
    shutil.rmtree(worktree)

    for folder in ("apps", "docs"):  # the second time round, the Task has no Worktree
        (repository / folder).mkdir()
        updated(client, project["id"], working_dir=str(repository / folder))
        assert recorded_branch(client, task["id"]) == branch


@pytest.mark.parametrize("forgotten_before", [False, True], ids=["with a path", "with none"])
def test_a_change_to_another_repository_forgets_the_branches_of_tasks_but_deletes_none(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    forgotten_before: bool,
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    shutil.rmtree(worktree)
    if forgotten_before:
        (repository / "apps").mkdir()
        updated(client, project["id"], working_dir=str(repository / "apps"))
    new = tmp_path / "new"
    git.make_repository(new)
    branches = git.branches_of(repository)

    updated(client, project["id"], working_dir=str(new))

    assert recorded_branch(client, task["id"]) is None
    assert git.branches_of(repository) == branches


@pytest.mark.parametrize("unknown", ["the new one in no repository", "the old one gone"])
def test_a_change_that_git_cannot_tell_is_to_another_repository_keeps_the_branches(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    tmp_path: Path,
    unknown: str,
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    branch = git.branch_of(worktree)
    shutil.rmtree(worktree)
    new = tmp_path / "new"
    if unknown == "the old one gone":
        (repository / "apps").mkdir()
        updated(client, project["id"], working_dir=str(repository / "apps"))
        (repository / "apps").rmdir()
        git.make_repository(new)
    else:
        new.mkdir()

    updated(client, project["id"], working_dir=str(new), parallel_sessions=False)

    assert recorded_branch(client, task["id"]) == branch


def test_saving_the_same_working_directory_forgets_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    branch = git.branch_of(worktree)
    shutil.rmtree(worktree)

    updated(client, project["id"], working_dir=project["working_dir"])

    assert_still_the_tasks(client, git, session_host, project, task, branch)


def test_with_a_worktree_other_edits_and_the_same_working_directory_are_saved(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    worktree_of_a_new_task(client, session_host, project)

    # The edit form sends every field, changed or not.
    changed = updated(
        client,
        project["id"],
        name="renamed",
        working_dir=project["working_dir"],
        github_repo="octo/repo",
        parallel_sessions=False,
    )

    assert (changed["name"], changed["github_repo"]) == ("renamed", "octo/repo")
    assert changed["parallel_sessions"] is False


def test_the_worktrees_of_another_project_block_nothing(
    client: TestClient, session_host: FakeSessionHost, project: dict, other: Path, tmp_path: Path
) -> None:
    worktree_of_a_new_task(client, session_host, project)
    plain = make_project(client, tmp_path, "plain")

    assert updated(client, plain["id"], working_dir=str(other))["working_dir"] == str(other)


def test_a_project_with_worktrees_can_be_archived_and_keeps_them(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = worktree_of_a_new_task(client, session_host, project)
    moved(client, task["id"], "later")  # out of Now, as archiving asks
    repository = Path(project["working_dir"])
    branches = git.branches_of(repository)

    response = client.post(f"/api/projects/{project['id']}/archive")

    assert response.status_code == 200, response.text
    assert worktree.is_dir()
    assert git.worktrees_of(repository) == [worktree]
    assert git.branches_of(repository) == branches
    assert client.post(f"/api/projects/{project['id']}/unarchive").status_code == 200
    resumed(client, task["id"])
    assert directory(session_host) == worktree
