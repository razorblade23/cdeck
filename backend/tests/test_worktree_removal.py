"""Remove Worktree: removing a Task's Worktree by hand, after confirming if it holds unfinished
work.
"""

import shutil
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, open_and_sync
from httpx2 import Response
from test_start import started
from test_sync import REPO
from test_tasks import board, make_task
from worktree_helpers import (
    break_it,
    directory,
    remove,
    removed,
    run_once,
    update,
    updated,
    with_worktree,
)

pytestmark = pytest.mark.parallel_sessions


def test_a_worktree_without_unfinished_work_is_removed_and_its_branch_kept(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = with_worktree(client, session_host, project)
    branches = git.branches_of(repository)

    shown = removed(client, task["id"])

    assert (shown["worktree_path"], shown["worktree_branch"]) == (None, None)
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] is None
    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


def assert_refused(
    response: Response, status: int, reason: str, client: TestClient, task: dict, worktree: Path
) -> dict:
    """The removal was refused, and the Task keeps its Worktree."""
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason
    assert client.get(f"/api/tasks/{task['id']}").json()["worktree_path"] == str(worktree)
    return response.json()


def test_unfinished_work_is_refused_until_the_discard_is_confirmed(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    (worktree / "notes.txt").write_text("not yet committed")

    for confirmed in (None, False):
        refusal = assert_refused(
            remove(client, task["id"], confirmed),
            409,
            "worktree_unfinished",
            client,
            task,
            worktree,
        )
        assert "untracked files" in refusal["message"]
        assert (refusal["task_id"], refusal["worktree"]) == (task["id"], str(worktree))
        assert (worktree / "notes.txt").is_file()
        assert git.removed == []

    removed(client, task["id"], discard_unfinished=True)

    assert not worktree.exists()
    assert git.worktrees_of(Path(project["working_dir"])) == []


def test_a_worktree_whose_state_cannot_be_checked_counts_as_unfinished_work(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    git.unchecked_failure = "git did not finish within 10.0 s."

    refusal = assert_refused(
        remove(client, task["id"]), 409, "worktree_unfinished", client, task, worktree
    )

    assert "can't be checked" in refusal["message"]
    assert worktree.is_dir()


def test_a_worktree_deleted_by_hand_is_removed_without_confirming(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    shutil.rmtree(worktree)

    assert removed(client, task["id"])["worktree_path"] is None
    assert git.worktrees_of(Path(project["working_dir"])) == []  # nor is it registered


@pytest.mark.parametrize("deleted", [False, True], ids=["there", "deleted by hand"])
@pytest.mark.parametrize("confirmed", [False, True], ids=["unconfirmed", "confirmed"])
def test_a_locked_worktree_is_refused_with_gits_reason(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    deleted: bool,
    confirmed: bool,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    git.lock(Path(project["working_dir"]), worktree)
    if deleted:
        shutil.rmtree(worktree)

    refusal = assert_refused(
        remove(client, task["id"], confirmed), 409, "worktree_not_removed", client, task, worktree
    )

    assert "cannot remove a locked working tree" in refusal["message"]
    assert worktree.is_dir() is not deleted


def test_a_worktree_is_removed_though_the_main_checkout_no_longer_has_the_projects_folder(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    git.make_branch(repository, "without")
    git.commit_folder(repository, "apps")
    updated(client, project["id"], working_dir=str(repository / "apps"))
    task, worktree = with_worktree(client, session_host, project)
    git.check_out(repository, "without")
    shutil.rmtree(repository / "apps")  # as git does on that switch

    assert removed(client, task["id"])["worktree_path"] is None
    assert not worktree.exists()
    assert git.worktrees_of(repository) == []


def test_a_removal_git_refuses_fails_with_its_reason(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    git.remove_failure = "error: failed to delete 'x': Permission denied"

    refusal = assert_refused(
        remove(client, task["id"]), 409, "worktree_not_removed", client, task, worktree
    )

    assert "Permission denied" in refusal["message"]


@pytest.mark.parametrize("confirmed", [False, True], ids=["unconfirmed", "confirmed"])
def test_a_worktree_with_a_live_session_is_refused(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    confirmed: bool,
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])
    worktree = directory(session_host)

    refusal = assert_refused(
        remove(client, task["id"], confirmed), 409, "worktree_has_session", client, task, worktree
    )

    assert refusal["attach_command"] == session_host.attach_command(task["id"])
    assert worktree.is_dir()
    assert git.removed == []


@pytest.mark.parametrize("confirmed", [False, True], ids=["unconfirmed", "confirmed"])
def test_a_removal_is_refused_while_the_sessions_cannot_be_queried(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    confirmed: bool,
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    session_host.listing_failure = "tmux is gone"

    assert_refused(
        remove(client, task["id"], confirmed), 502, "sessions_unreadable", client, task, worktree
    )

    assert worktree.is_dir()
    assert git.removed == []


def test_a_removed_worktree_does_not_keep_the_working_directory_from_changing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict, tmp_path: Path
) -> None:
    task, _ = with_worktree(client, session_host, project)
    other = tmp_path / "other"
    git.make_repository(other)
    refusal = update(client, project["id"], working_dir=str(other))
    assert refusal.json()["reason"] == "project_has_worktrees"

    removed(client, task["id"])

    assert updated(client, project["id"], working_dir=str(other))["working_dir"] == str(other)


def without_git_file(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> tuple[dict, Path]:
    """A Task whose Worktree lacks its `.git` file."""
    task, worktree = with_worktree(client, session_host, project)
    break_it(worktree)
    return task, worktree


def test_a_worktree_without_its_git_file_is_removed_once_the_discard_is_confirmed(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = without_git_file(client, session_host, project)
    branches = git.branches_of(repository)
    assert_refused(remove(client, task["id"]), 409, "worktree_unfinished", client, task, worktree)
    assert worktree.is_dir()

    assert removed(client, task["id"], discard_unfinished=True)["worktree_path"] is None

    assert not worktree.exists()
    assert git.worktrees_of(repository) == []
    assert git.branches_of(repository) == branches


@pytest.mark.parametrize(
    ("obstacle", "why"),
    [
        ("locked", "locked"),
        ("unregistered", "deleted by hand"),
        ("working directory missing", "deleted by hand"),
    ],
)
def test_a_worktree_without_its_git_file_is_kept_unless_the_repository_vouches_for_it(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    obstacle: str,
    why: str,
) -> None:
    repository = Path(project["working_dir"])
    task, worktree = without_git_file(client, session_host, project)
    if obstacle == "locked":
        git.lock(repository, worktree)
    elif obstacle == "unregistered":
        del git.worktrees[worktree]
    else:
        repository.rename(repository.with_name("moved"))

    refusal = assert_refused(
        remove(client, task["id"], True), 409, "worktree_not_removed", client, task, worktree
    )

    assert why in refusal["message"]
    assert worktree.is_dir()
    assert git.removed == []


@pytest.fixture
def linked(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> tuple[dict, dict, Path]:
    """A Local Task, and a Linked Task of Issue 7 with a Worktree, which linking the Local Task
    to that Issue would delete.
    """
    updated(client, project["id"], github_repo=REPO)
    [holder] = open_and_sync(client, github, project, 7)
    worktree = run_once(client, session_host, holder["id"])
    return make_task(client, project["id"], "mine"), holder, worktree


@pytest.mark.parametrize("deleted", [False, True], ids=["there", "deleted by hand"])
def test_link_is_refused_while_the_task_it_would_delete_has_a_worktree(
    client: TestClient, linked: tuple[dict, dict, Path], project: dict, deleted: bool
) -> None:
    task, holder, worktree = linked
    if deleted:
        shutil.rmtree(worktree)
    before = board(client, project["id"])

    response = link(client, task["id"], 7)

    assert response.status_code == 409, response.text
    assert response.json() == {
        "reason": "link_would_remove_worktree",
        "message": "Linking would delete the Task 'issue 7', which has a Worktree at "
        f"{worktree}. Remove the Worktree first.",
        "task_id": holder["id"],
        "task_number": holder["number"],
        "task_title": "issue 7",
        "issue_number": 7,
        "worktree": str(worktree),
    }
    assert board(client, project["id"]) == before
    assert worktree.is_dir() is not deleted


def test_link_works_once_the_worktree_of_the_task_it_deletes_is_removed(
    client: TestClient, linked: tuple[dict, dict, Path], project: dict
) -> None:
    task, holder, _ = linked
    removed(client, holder["id"])

    assert link(client, task["id"], 7).status_code == 200
    assert [t["id"] for t in board(client, project["id"])["later"]] == [task["id"]]


def test_a_task_without_a_worktree_is_refused(
    client: TestClient, git: FakeGit, project: dict
) -> None:
    task = make_task(client, project["id"])

    refusal = remove(client, task["id"])

    assert (refusal.status_code, refusal.json()["reason"]) == (409, "no_worktree")
    assert remove(client, 999).status_code == 404
