"""Merging a Task with git, in a Project with no GitHub repo (ADR-0050), through the HTTP API with
the fake git: what the dialog is shown, what is refused and leaves everything as it was, and that
the Task ends in Done and frees the Runs that waited for it. The real git is tried in
`test_git_local_merge.py`.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session
from test_merge_by_hand import a_child_run, came_of
from test_pull_requests import add_run, committed, with_worktree
from test_tasks import make_task
from test_unmerged_blockers import (  # noqa: F401  (the fixtures)
    AGENT,
    a_workflow,
    looked,
    the_repo_exists,
    waiting_on,
    with_commits,
)

from cdeck.board.models import Task
from cdeck.git import GitError, MergeRefused, MergeTarget

pytestmark = pytest.mark.parallel_sessions()  # and no GitHub repo


def assessed(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/merge")
    assert response.status_code == 200, response.text
    return response.json()


def press(client: TestClient, task_id: int, head: str | None = None) -> Response:
    shown = assessed(client, task_id)
    body = {"expected_head": head or shown["head"] or "unknown"}
    return came_of(client, task_id, client.post(f"/api/tasks/{task_id}/merge", json=body))


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


@pytest.fixture
def task(client, session_host, git, project) -> dict:
    found, _ = committed(client, session_host, git, project)
    return task_of(client, found)


def repository(project: dict) -> Path:
    return Path(project["working_dir"])


def test_the_dialog_is_given_the_target_and_no_pull_request_or_checks(
    client: TestClient, project: dict, task: dict
) -> None:
    shown = assessed(client, task["id"])

    assert shown["available"] is True
    assert (shown["local"], shown["target_branch"], shown["pushes"]) == (True, "main", False)
    assert shown["remote_host"] is None
    assert shown["refusal"] is None
    assert shown["findings"] == []
    assert (shown["pull_request_url"], shown["merged_url"], shown["checks"]) == (None, None, None)


def test_the_dialog_says_a_merge_is_pushed_to_origin_and_to_which_host(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    git.merge_targets[repository(project)] = MergeTarget("trunk", True, "git.example.org")

    shown = assessed(client, task["id"])

    assert (shown["target_branch"], shown["pushes"], shown["remote_host"]) == (
        "trunk",
        True,
        "git.example.org",
    )


def test_the_button_is_offered_for_a_task_with_a_branch(client: TestClient, task: dict) -> None:
    state = client.get(f"/api/tasks/{task['id']}/pull-request").json()

    assert (state["available"], state["disabled_reason"]) == (True, None)


def test_pressing_merge_merges_with_git_moves_the_task_to_done_and_removes_its_worktree(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    head = git.branch_head(task["worktree_path"], task["worktree_branch"])
    worktree = Path(task["worktree_path"])

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    found = response.json()
    assert found["url"] is None
    assert (found["finished"], found["note"], found["target_branch"]) == (True, None, "main")
    assert found["pushed"] is False
    assert found["head"] == head
    [(_, branch, merged_head, message)] = git.local_merges
    assert (branch, merged_head) == (task["worktree_branch"], head)
    assert message == f"Merge branch '{branch}' (T-{task['id']} {task['title']})"
    after = task_of(client, task)
    assert after["column"] == "done"
    with Session(client.app.state.engine) as db:
        recorded = db.get(Task, task["id"])
        assert recorded is not None
        assert recorded.merge_commit == found["merge_commit"] is not None
        assert recorded.merged_pull_request_at is not None
    assert after["merged_pull_request_url"] is None
    assert not worktree.exists()
    assert git.default_branch_holds(project["working_dir"], head)


def test_a_sync_afterwards_has_nothing_left_to_do(
    client: TestClient, github: FakeGitHub, project: dict, task: dict
) -> None:
    press(client, task["id"])
    before = task_of(client, task)

    # Sync is for Projects with a GitHub repo; there is none to ask here.
    assert client.post(f"/api/projects/{project['id']}/sync").status_code == 409
    assert task_of(client, task) == before


def test_the_merge_frees_the_run_waiting_for_the_task_with_no_sync(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"

    response = press(client, blocker["id"])

    assert response.status_code == 200, response.text
    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_merge_pushed_to_origin_frees_the_waiting_run_too(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    git.merge_targets[repository(project)] = MergeTarget("trunk", True, "git.example.org")
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)

    response = press(client, blocker["id"])

    assert (response.status_code, response.json()["pushed"]) == (200, True)
    assert looked(client, run["id"])["state"] == "at_gate"


def refused(client: TestClient, task: dict, git: FakeGit, reason: str, *, code: int = 409) -> dict:
    """The press is refused with the reason, and nothing is merged or finished."""
    before = task_of(client, task)
    response = press(client, task["id"])
    assert (response.status_code, response.json()["reason"]) == (code, reason), response.text
    assert git.local_merges == []
    assert task_of(client, task) == before
    return response.json()


def test_a_head_that_has_moved_is_refused(client: TestClient, git: FakeGit, task: dict) -> None:
    response = press(client, task["id"], head="0" * 40)

    assert (response.status_code, response.json()["reason"]) == (409, "branch_moved")
    assert git.local_merges == []
    assert task_of(client, task)["column"] != "done"


def test_a_conflict_is_refused_in_the_dialog_and_at_the_press(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    git.default_clashes[(repository(project).resolve(), task["worktree_branch"])] = ["a.txt"]

    shown = assessed(client, task["id"])
    assert "Let an Agent resolve it, or resolve it in a Session, then merge" in shown["refusal"]
    refused(client, task, git, "conflict")


def test_a_conflict_found_by_git_at_the_press_is_refused(
    client: TestClient, git: FakeGit, task: dict
) -> None:
    git.merge_refusal = MergeRefused("conflict", "The branch conflicts with the target in a.txt.")

    body = refused(client, task, git, "conflict")

    assert "a.txt" in body["message"]


def test_changes_that_would_be_overwritten_are_refused_with_what_to_do(
    client: TestClient, git: FakeGit, task: dict
) -> None:
    git.merge_refusal = MergeRefused(
        "uncommitted_changes", "Nothing was merged. Commit or stash your changes in /x, then merge."
    )

    body = refused(client, task, git, "uncommitted_changes")

    assert "Commit or stash your changes" in body["message"]


def test_a_refused_push_is_shown_in_gits_words_and_nothing_moves(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    git.merge_targets[repository(project)] = MergeTarget("trunk", True, None)
    git.merge_refusal = MergeRefused("push_failed", "Could not push to origin: rejected by a hook")

    body = refused(client, task, git, "push_failed")

    assert "rejected by a hook" in body["message"]


def test_a_failure_of_git_is_refused_and_nothing_moves(
    client: TestClient, git: FakeGit, task: dict
) -> None:
    git.merge_refusal = GitError("git is broken")  # type: ignore[assignment]

    body = refused(client, task, git, "merge_failed")

    assert "git is broken" in body["message"]


@pytest.mark.parametrize(
    "failure",
    [
        "The main checkout /x is on no branch, so there is nothing to merge into",
        "The main checkout has the branch itself checked out",
    ],
)
def test_a_main_checkout_with_no_branch_to_merge_into_is_refused_with_the_reason(
    client: TestClient, git: FakeGit, task: dict, failure: str
) -> None:
    git.merge_target_failure = MergeRefused("no_target", failure)

    shown = assessed(client, task["id"])
    assert shown["refusal"] == failure
    body = refused(client, task, git, "unavailable")
    assert body["message"] == failure
    state = client.get(f"/api/tasks/{task['id']}/pull-request").json()
    assert state["disabled_reason"] == failure


def test_a_task_with_no_new_commits_is_refused(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    bare, _ = with_worktree(client, session_host, project)

    response = press(client, bare["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "unavailable")
    assert "no commits" in response.json()["message"]


def test_an_unfinished_run_is_refused(client: TestClient, git: FakeGit, task: dict) -> None:
    add_run(client, task, "running", None)

    body = refused(client, task, git, "unavailable")

    assert "unfinished Run" in body["message"]


def test_a_stopping_step_is_refused(
    client: TestClient,
    git: FakeGit,
    project: dict,
    task: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cdeck.workflows import occupancy
    from cdeck.workflows.models import StoppingAgent

    with Session(client.app.state.engine) as db:
        db.add(
            StoppingAgent(
                project_id=project["id"],
                task_id=task["id"],
                supervisor_pid=1,
                directory=str(tmp_path / "gone"),
            )
        )
        db.commit()
    monkeypatch.setattr(occupancy, "is_stopping", lambda agent: True)
    head = git.branch_head(task["worktree_path"], task["worktree_branch"])

    body = refused(client, task, git, "unavailable")

    assert "still stopping" in body["message"]
    assert git.branch_head(task["worktree_path"], task["worktree_branch"]) == head
    assert not git.default_branch_holds(project["working_dir"], head)
    assert task_of(client, task)["column"] == task["column"]


def in_the_main_checkout(client: TestClient, session_host: FakeSessionHost, project: dict) -> None:
    """A live Session of another Task of the Project, which has no Worktree."""
    other = make_task(client, project["id"], "in main")
    assert other["worktree_path"] is None
    session_host.open(other["id"])


def test_a_session_in_the_main_checkout_is_a_warning(
    client: TestClient, session_host: FakeSessionHost, project: dict, task: dict
) -> None:
    in_the_main_checkout(client, session_host, project)

    shown = assessed(client, task["id"])

    [warning] = shown["findings"]
    assert warning["code"] == "main_checkout_session"
    assert warning["message"] == (
        f"A Session is running in {project['working_dir']}: the merge will change its files "
        "under it."
    )
    assert (warning["refuses"], shown["refusal"]) == (False, None)


def test_a_session_in_the_main_checkout_does_not_stop_the_press(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict, task: dict
) -> None:
    in_the_main_checkout(client, session_host, project)

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    assert len(git.local_merges) == 1
    assert task_of(client, task)["column"] == "done"


def test_a_session_in_the_main_checkout_draws_no_warning_where_the_merge_is_pushed(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict, task: dict
) -> None:
    git.merge_targets[repository(project)] = MergeTarget("trunk", True, None)
    in_the_main_checkout(client, session_host, project)

    assert assessed(client, task["id"])["findings"] == []


def test_sessions_that_cannot_be_asked_draw_no_warning_and_refuse_nothing(
    client: TestClient, session_host: FakeSessionHost, project: dict, task: dict
) -> None:
    in_the_main_checkout(client, session_host, project)
    session_host.listing_failure = "tmux is gone"

    shown = assessed(client, task["id"])

    assert (shown["findings"], shown["refusal"]) == ([], None)


def test_an_unfinished_parent_run_is_a_warning_that_does_not_stop_the_press(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    message = a_child_run(client, project, task, "running")

    shown = assessed(client, task["id"])

    [warning] = shown["findings"]
    assert (warning["code"], warning["message"]) == ("parent_run_unfinished", message)
    assert (warning["refuses"], shown["refusal"]) == (False, None)
    assert press(client, task["id"]).status_code == 200
    assert len(git.local_merges) == 1
    assert task_of(client, task)["column"] == "done"


def test_uncommitted_work_in_the_worktree_is_a_warning_in_words_about_the_merge(
    client: TestClient, git: FakeGit, task: dict
) -> None:
    (Path(task["worktree_path"]) / "loose.txt").write_text("loose")

    shown = assessed(client, task["id"])

    [warning] = shown["findings"]
    assert warning["code"] == "uncommitted_work"
    assert warning["message"].startswith("The merge will not hold")
    assert warning["refuses"] is False
    assert press(client, task["id"]).status_code == 200


def test_the_github_folder_draws_no_warning(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    from fake_git import FileDiff

    git.diffs[(repository(project).resolve(), task["worktree_branch"])] = [
        FileDiff(".github/workflows/ci.yml", 1, 0)
    ]

    assert assessed(client, task["id"])["findings"] == []


def test_an_agent_may_not_merge(client: TestClient, git: FakeGit, task: dict) -> None:
    response = client.post(
        f"/api/tasks/{task['id']}/merge", json={"expected_head": "x"}, headers=AGENT
    )

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert git.local_merges == []


def test_the_merge_method_stays_unavailable_without_a_github_repo(
    client: TestClient, project: dict
) -> None:
    response = client.patch(f"/api/projects/{project['id']}", json={"merge_method": "squash"})

    assert response.json()["reason"] == "project_without_repo"
