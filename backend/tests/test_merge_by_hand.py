"""Merging a Task from cdeck by your press (ADR-0042), through the HTTP API with the fake GitHub
and the fake git: what the dialog is shown, what reaches GitHub and git, and where the Task ends.
"""

import shutil
import threading
import time
from pathlib import Path

import pytest
from fake_git import FakeGit, FileDiff
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session
from test_pull_requests import add_run, committed
from test_sync import REPO, sync
from test_tasks import make_task
from test_unmerged_blockers import (  # noqa: F401  (the fixtures)
    AGENT,
    a_workflow,
    looked,
    the_repo_exists,
    waiting_on,
    with_commits,
)

from cdeck.github import Checks, FailedCheck
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run

pytestmark = pytest.mark.parallel_sessions(repo=True)


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def assessed(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/merge")
    assert response.status_code == 200, response.text
    return response.json()


def press(
    client: TestClient, task_id: int, head: str | None = None, method: str = "merge", **extra
) -> Response:
    shown = assessed(client, task_id)
    body = {
        "title": shown["title"],
        "body": shown["body"],
        "method": method,
        "expected_head": head or shown["head"] or "unknown",
    }
    return came_of(client, task_id, client.post(f"/api/tasks/{task_id}/merge", json=body | extra))


# The status a failure that a press itself answers with has.
FAILED_STATUS = {
    "github_unavailable": 502,
    "merge_method_unknown": 422,
    "pull_request_title_missing": 422,
}


def came_of(client: TestClient, task_id: int, pressed: Response) -> Response:
    """What came of a press of Merge, as one answer: the press's own where it refused, else what
    the progress says of the merge, which the test client has let end: the result with 200, or
    the failure with the status its reason has as a refusal.
    """
    if pressed.status_code != 202:
        return pressed
    progress = client.get(f"/api/tasks/{task_id}/merge/progress").json()
    if progress["state"] == "merged":
        return Response(200, json=progress["result"])
    assert progress["state"] == "failed", progress
    failure = {"reason": progress["reason"], "message": progress["message"]}
    return Response(FAILED_STATUS.get(progress["reason"], 409), json=failure)


def head_of(git: FakeGit, project: dict, task: dict) -> str:
    return git.branches_of(Path(project["working_dir"]))[task["worktree_branch"]]


def kinds(github: FakeGitHub) -> list[str]:
    return [write[0] for write in github.writes]


def board_of(client: TestClient, project: dict) -> dict:
    return client.get(f"/api/projects/{project['id']}/board").json()


@pytest.fixture
def task(client, session_host, git, project) -> dict:
    found, _ = committed(client, session_host, git, project)
    return client.get(f"/api/tasks/{found['id']}").json()


def test_the_dialog_is_shown_the_title_the_methods_and_no_findings_for_a_clean_branch(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    shown = assessed(client, task["id"])

    assert shown["available"] is True
    assert shown["title"] == task["title"]
    assert shown["head"] == head_of(git, project, task)
    assert shown["pull_request_url"] is None
    assert shown["methods"] == ["merge", "squash", "rebase"]
    assert shown["default_method"] == "merge"
    assert shown["checks"] is None
    assert (shown["findings"], shown["refusal"]) == ([], None)


def test_looking_at_the_dialog_writes_nothing(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    before = board_of(client, project)

    assessed(client, task["id"])

    assert board_of(client, project) == before
    assert github.writes == []
    assert git.pushed == []


def test_pressing_merge_pushes_opens_a_ready_pull_request_merges_and_finishes_the_task(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)

    response = press(client, task["id"], method="squash")

    assert response.status_code == 200, response.text
    assert [(w[0], w[3], w[4]) for w in github.writes if w[0] == "merge"] == [
        ("merge", "squash", head)
    ]
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    assert [branch for _, branch in git.pushed] == [task["worktree_branch"]]
    found = response.json()
    assert (found["finished"], found["note"], found["head"], found["method"]) == (
        True,
        None,
        head,
        "squash",
    )
    assert found["url"].startswith("https://github.com/")
    assert found["merge_commit"]
    after = task_of(client, task)
    assert after["column"] == "done"
    assert after["merged_pull_request_url"] == found["url"]


def test_a_sync_after_a_merge_by_hand_finds_nothing_left_to_do(
    client: TestClient, project: dict, task: dict
) -> None:
    assert press(client, task["id"]).status_code == 200
    before = board_of(client, project)
    after_merge = task_of(client, task)

    assert sync(client, project["id"])["last_error"] is None

    assert task_of(client, task) == after_merge
    done = {t["id"]: t for t in board_of(client, project)["done"]}
    assert done[task["id"]] == {t["id"]: t for t in before["done"]}[task["id"]]


def test_a_draft_is_marked_ready_and_then_merged(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)
    github.open_pull_request_on(REPO, task["worktree_branch"], draft=True, head=head)
    assert assessed(client, task["id"])["pull_request_draft"] is True

    assert press(client, task["id"]).status_code == 200

    assert kinds(github) == ["mark_ready", "merge"]
    assert task_of(client, task)["column"] == "done"


def test_a_pull_request_that_is_ready_is_merged_with_its_own_title_and_body(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head)

    response = press(client, task["id"], title="")

    assert response.status_code == 200, response.text
    assert kinds(github) == ["merge"]


def test_a_new_pull_request_needs_a_title(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    response = press(client, task["id"], title="  ", new_pull_request=True)

    assert (response.status_code, response.json()["reason"]) == (
        422,
        "pull_request_title_missing",
    )
    assert github.writes == []


def test_a_pull_request_into_another_branch_is_not_merged_from_cdeck(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)
    github.open_pull_request_on(REPO, task["worktree_branch"], base="release", head=head)

    shown = assessed(client, task["id"])
    response = press(client, task["id"])

    assert [f["code"] for f in shown["findings"]] == ["wrong_base"]
    assert shown["findings"][0]["refuses"] is True
    assert "release" in shown["refusal"]
    assert (response.status_code, response.json()["reason"]) == (409, "wrong_base")
    assert "merge" not in kinds(github)
    assert task_of(client, task)["column"] != "done"


def test_a_conflict_with_the_default_branch_refuses_with_the_hint_to_resolve_it(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    git.default_clashes[Path(project["working_dir"]), task["worktree_branch"]] = ["a.txt"]

    shown = assessed(client, task["id"])
    response = press(client, task["id"])

    assert [f["code"] for f in shown["findings"]] == ["conflict"]
    assert "a.txt" in shown["refusal"]
    assert "Session" in shown["refusal"]
    assert (response.status_code, response.json()["reason"]) == (409, "conflict")
    assert github.writes == [] and git.pushed == []


@pytest.mark.parametrize("path", [".github/workflows/ci.yml", ".github"])  # a link, say
def test_changes_under_the_github_folder_only_warn(
    client: TestClient, git: FakeGit, project: dict, task: dict, path: str
) -> None:
    git.diffs[Path(project["working_dir"]), task["worktree_branch"]] = [
        FileDiff(path, 3, 0),
        FileDiff("src/a.py", 1, 1),
    ]

    shown = assessed(client, task["id"])

    [finding] = shown["findings"]
    assert (finding["code"], finding["refuses"], shown["refusal"]) == (
        "github_changes",
        False,
        None,
    )
    assert press(client, task["id"]).status_code == 200


def test_a_diff_that_could_not_be_read_only_warns_a_press_which_has_the_last_word(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    git.diff_failure = "bad object"

    shown = assessed(client, task["id"])

    [finding] = shown["findings"]
    assert (finding["code"], finding["refuses"], shown["refusal"]) == (
        "github_changes_unchecked",
        False,
        None,
    )
    assert "bad object" in finding["message"]
    assert press(client, task["id"]).status_code == 200


def test_uncommitted_work_only_warns(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, worktree = committed(client, session_host, git, project)
    (worktree / "notes.txt").write_text("not committed")

    [finding] = assessed(client, task["id"])["findings"]

    assert (finding["code"], finding["refuses"]) == ("uncommitted_work", False)
    assert press(client, task["id"]).status_code == 200


@pytest.mark.parametrize(
    ("checks", "state", "code"),
    [
        (Checks("none"), "none", None),
        (Checks("passed"), "passed", None),
        (Checks("running"), "running", "checks_running"),
        (Checks("failed", (FailedCheck("build"),)), "failed", "checks_failed"),
    ],
)
def test_the_state_of_the_checks_is_shown_and_running_or_failed_ones_only_warn(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    task: dict,
    checks: Checks,
    state: str,
    code: str | None,
) -> None:
    head = head_of(git, project, task)
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head)
    github.set_checks(REPO, head, checks)

    shown = assessed(client, task["id"])

    assert shown["checks"] == state
    assert [f["code"] for f in shown["findings"]] == ([code] if code else [])
    assert all(not f["refuses"] for f in shown["findings"])
    # Running and failed checks hold a press back only while it waits for them.
    skip = state in ("running", "failed")
    assert press(client, task["id"], skip_checks=skip).status_code == 200


def test_checks_that_cannot_be_read_are_said_so_and_do_not_stop_the_dialog(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head_of(git, project, task))
    github.checks_failure = "rate limited"

    shown = assessed(client, task["id"])

    assert (shown["checks"], shown["checks_unread"], shown["findings"]) == (None, True, [])


def test_the_methods_the_repository_allows_are_offered_with_merge_commit_as_default(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    github.allowed_methods[REPO] = ("squash", "rebase")

    shown = assessed(client, task["id"])

    assert shown["methods"] == ["squash", "rebase"]
    assert shown["default_method"] == "squash"


def test_all_three_methods_are_offered_when_github_cannot_be_asked_which_are_allowed(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    github.methods_failure = "forbidden"

    shown = assessed(client, task["id"])

    assert (shown["methods"], shown["default_method"]) == (["merge", "squash", "rebase"], "merge")


def test_an_unknown_method_is_refused(client: TestClient, github: FakeGitHub, task: dict) -> None:
    response = press(client, task["id"], method="fast-forward")

    assert response.status_code == 422
    assert github.writes == []


def test_a_branch_that_moved_since_the_dialog_was_shown_is_not_merged(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    shown = assessed(client, task["id"])
    git.commit_on_branch(Path(project["working_dir"]), task["worktree_branch"])

    response = press(client, task["id"], head=shown["head"])

    assert (response.status_code, response.json()["reason"]) == (409, "branch_moved")
    assert github.writes == [] and git.pushed == []
    assert task_of(client, task)["column"] != "done"


def test_githubs_refusal_of_a_stale_head_is_shown_and_the_task_stays(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head_of(git, project, task))
    github.branch_tips[REPO, task["worktree_branch"]] = "f" * 40
    before = task_of(client, task)

    response = press(client, task["id"])

    assert response.status_code == 409
    assert "Head branch was modified" in response.json()["message"]
    assert task_of(client, task) == before


def test_githubs_refusal_by_a_rule_is_shown_in_its_words_and_the_task_stays(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    github.merge_failure = "Required status check build is expected."
    before = task_of(client, task)

    response = press(client, task["id"])

    assert response.status_code == 409
    assert "Required status check build is expected." in response.json()["message"]
    assert task_of(client, task) == before


def test_a_push_that_fails_merges_nothing(
    client: TestClient, git: FakeGit, github: FakeGitHub, task: dict
) -> None:
    git.push_failure = "rejected"

    response = press(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "push_failed")
    assert github.writes == []


def test_an_unfinished_run_refuses_a_merge_with_the_reason_of_the_pull_request(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)
    add_run(client, task, "running", None)

    shown = assessed(client, task["id"])
    response = press(client, task["id"])

    assert "unfinished Run" in shown["refusal"]
    assert (response.status_code, response.json()["reason"]) == (409, "unavailable")


@pytest.mark.parametrize("what", ["gone", "no commits"])
def test_the_reasons_of_the_pull_request_hold_for_merge_by_hand(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict, what: str
) -> None:
    if what == "gone":
        task, worktree = committed(client, session_host, git, project)
        shutil.rmtree(worktree)
    else:
        from worktree_helpers import with_worktree

        task, _ = with_worktree(client, session_host, project)

    assert assessed(client, task["id"])["refusal"] is not None
    assert press(client, task["id"], head="x").status_code == 409


def test_the_reason_shows_in_the_pull_request_read_even_where_one_is_open(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, github: FakeGitHub, project
) -> None:
    found, _ = committed(client, session_host, git, project)
    task = client.get(f"/api/tasks/{found['id']}").json()
    url = github.open_pull_request_on(REPO, task["worktree_branch"])
    add_run(client, task, "running", None)

    found = client.get(f"/api/tasks/{task['id']}/pull-request").json()

    assert found["url"] == url
    assert "unfinished Run" in found["disabled_reason"]


def test_no_merge_is_offered_for_a_task_with_no_branch_in_a_project_without_a_github_repo(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})
    branchless = make_task(client, project["id"], "no branch yet")

    assert assessed(client, branchless["id"])["available"] is False
    response = press(client, branchless["id"], head="x")
    assert (response.status_code, response.json()["reason"]) == (409, "project_without_repo")


def test_a_project_with_a_github_repo_is_not_offered_a_local_merge(
    client: TestClient, task: dict
) -> None:
    shown = assessed(client, task["id"])

    assert (shown["local"], shown["target_branch"], shown["pushes"]) == (False, None, False)


def test_an_agent_may_not_merge(client: TestClient, github: FakeGitHub, task: dict) -> None:
    response = client.post(
        f"/api/tasks/{task['id']}/merge",
        json={"title": "t", "method": "merge", "expected_head": "x"},
        headers=AGENT,
    )

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert response.json()["message"].startswith("An Agent may not")
    assert github.writes == []


def test_a_merge_cancels_nothing_it_would_not_with_a_finished_run_and_ends_in_done(
    client: TestClient, project: dict, task: dict
) -> None:
    add_run(client, task, "completed", None)

    assert press(client, task["id"]).status_code == 200
    assert task_of(client, task)["column"] == "done"


def test_task_a_merge_frees_the_queued_run_of_task_b_with_no_sync_between(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    assert client.get(f"/api/runs/{run['id']}").json()["queued_for"] == "task_blocked"

    response = press(client, blocker["id"])

    assert response.status_code == 200, response.text
    assert task_of(client, blocker)["column"] == "done"
    assert client.get(f"/api/runs/{run['id']}").json()["state"] == "at_gate"
    before = task_of(client, blocker)
    sync(client, project["id"])
    assert task_of(client, blocker) == before
    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_merge_whose_answer_was_lost_still_finishes_the_task_without_merging_twice(
    client: TestClient, github: FakeGitHub, task: dict
) -> None:
    github.merge_answer_lost = True

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["finished"] is True
    assert kinds(github).count("merge") == 1
    assert task_of(client, task)["column"] == "done"


def test_a_merge_already_made_is_finished_though_its_commit_was_fetched(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    task: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = github.merge_pull_request(
        REPO, task["worktree_branch"], 77, head_commit=head_of(git, project, task)
    )
    # The default branch holds the merge commit, so the branch has nothing it lacks.
    monkeypatch.setattr(git, "commits_ahead_of_default", lambda worktree, branch: 0)

    shown = assessed(client, task["id"])
    response = press(client, task["id"])

    assert (shown["merged_url"], shown["refusal"]) == (url, None)
    assert response.status_code == 200, response.text
    assert response.json()["finished"] is True
    assert github.writes == []


def test_a_pull_request_already_merged_by_the_same_head_is_finished_not_merged_again(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)
    url = github.merge_pull_request(
        REPO, task["worktree_branch"], 77, head_commit=head, merge_commit="c" * 40
    )
    shown = assessed(client, task["id"])
    assert shown["merged_url"] == url
    github.merge_failure = "must not be asked"

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["url"] == url
    assert response.json()["merge_commit"] == "c" * 40
    assert github.writes == [] and git.pushed == []
    after = task_of(client, task)
    assert (after["column"], after["merged_pull_request_url"]) == ("done", url)


def test_a_read_back_that_fails_leaves_the_merge_and_the_next_sync_finishes_the_task(
    client: TestClient, github: FakeGitHub, project: dict, task: dict
) -> None:
    def fail() -> None:
        github.merged_failure = "GitHub is down"

    github.after_merge = fail

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    found = response.json()
    assert found["finished"] is False
    assert "next Sync" in found["note"]
    assert kinds(github).count("merge") == 1
    assert task_of(client, task)["column"] != "done"

    github.merged_failure = None
    assert sync(client, project["id"])["last_error"] is None
    assert task_of(client, task)["column"] == "done"


def test_a_task_with_open_child_tasks_is_merged_but_not_finished(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict, task: dict
) -> None:
    make_task(client, project["id"], "child", parent_id=task["id"])

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    found = response.json()
    assert found["finished"] is False
    assert "Child Tasks" in found["note"]
    assert task_of(client, task)["column"] != "done"


def test_cdeck_never_deletes_a_branch_or_uses_administrator_rights(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    assert press(client, task["id"]).status_code == 200

    assert (Path(project["working_dir"]), task["worktree_branch"]) in git.branches
    assert set(kinds(github)) <= {"create_ready_pull_request", "mark_ready", "merge"}


def test_the_dialog_starts_at_the_projects_method(
    client: TestClient,
    project: dict,
    task: dict,
) -> None:
    client.patch(f"/api/projects/{project['id']}", json={"merge_method": "rebase"})

    shown = assessed(client, task["id"])

    assert shown["default_method"] == "rebase"


def test_merging_by_another_method_for_one_task_leaves_the_projects_method(
    client: TestClient, project: dict, task: dict
) -> None:
    assert press(client, task["id"], method="squash").status_code == 200

    assert client.get("/api/projects").json()[0]["merge_method"] == "merge"


def test_the_dialog_starts_at_the_first_allowed_method_when_the_saved_one_is_not_allowed(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
) -> None:
    client.patch(f"/api/projects/{project['id']}", json={"merge_method": "rebase"})
    github.allowed_methods[REPO] = ("squash", "merge")

    shown = assessed(client, task["id"])

    assert (shown["methods"], shown["default_method"]) == (["squash", "merge"], "squash")


def test_a_merge_github_took_but_has_not_made_is_refused_in_words_and_records_nothing(
    client: TestClient, github: FakeGitHub, project: dict, task: dict
) -> None:
    github.merge_is_queued = True

    response = press(client, task["id"])

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "merge_refused"
    assert "has not merged" in response.json()["message"]
    assert "merge queue" in response.json()["message"]
    assert task_of(client, task)["column"] != "done"
    assert task_of(client, task)["merged_pull_request_url"] is None


GITHUB_READS = ("pull_request", "merged_pull_requests", "allowed_merge_methods", "default_branch")
GIT_READS = (
    "branch_head",
    "commits_ahead_of_default",
    "unfinished_work",
    "default_branch_conflicts",
    "diff_stat",
)


def slowed(
    monkeypatch: pytest.MonkeyPatch, fake: object, names: tuple[str, ...], seconds: float
) -> dict[str, list[tuple[float, float]]]:
    """Have each named call of the fake take `seconds`, and record when each call began and ended,
    by name.
    """
    spans: dict[str, list[tuple[float, float]]] = {name: [] for name in names}

    for name in names:
        real = getattr(fake, name)

        def slow(*arguments, real=real, name=name, **options):
            began = time.monotonic()
            time.sleep(seconds)
            try:
                return real(*arguments, **options)
            finally:
                spans[name].append((began, time.monotonic()))

        monkeypatch.setattr(fake, name, slow)
    return spans


def assess_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("cdeck-assess")]


def test_the_dialogs_reads_of_github_are_asked_at_once_and_git_one_command_at_a_time(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    task: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pause = 0.3
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head_of(git, project, task))
    remote = slowed(monkeypatch, github, (*GITHUB_READS, "checks"), pause)
    local = slowed(monkeypatch, git, GIT_READS, 0.02)

    began = time.monotonic()
    shown = assessed(client, task["id"])
    took = time.monotonic() - began

    assert (shown["checks"], shown["findings"]) == ("none", [])
    first = [remote[name][0] for name in GITHUB_READS]
    assert max(start for start, _ in first) < min(end for _, end in first), "asked one by one"
    # The checks wait only for the Pull request; asked one by one, the five took 5 pauses.
    assert took < 3.5 * pause, took
    spans = sorted(span for name in GIT_READS for span in local[name])
    assert len(spans) >= len(GIT_READS)
    pairs = zip(spans, spans[1:], strict=False)
    assert all(end <= after for (_, end), (after, _) in pairs), "git overlapped"
    assert assess_threads() == []


def test_no_thread_of_the_assessment_is_left_when_github_cannot_be_asked(
    client: TestClient, github: FakeGitHub, task: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    slowed(monkeypatch, github, ("allowed_merge_methods", "default_branch"), 0.2)
    github.merged_failure = "rate limited"

    response = client.get(f"/api/tasks/{task['id']}/merge")

    assert response.status_code == 502, response.text
    assert "rate limited" in response.json()["message"]
    assert assess_threads() == []


def test_a_press_that_does_not_wait_does_not_read_the_checks(
    client: TestClient, git: FakeGit, github: FakeGitHub, project: dict, task: dict
) -> None:
    head = head_of(git, project, task)
    github.open_pull_request_on(REPO, task["worktree_branch"], head=head)
    github.set_checks(REPO, head, Checks("failed", (FailedCheck("build"),)))
    shown = assessed(client, task["id"])
    assert github.check_reads == [(REPO, head)]

    response = client.post(
        f"/api/tasks/{task['id']}/merge",
        json={
            "title": "t",
            "body": "",
            "method": "merge",
            "expected_head": shown["head"],
            "skip_checks": True,
        },
    )

    assert response.status_code == 202, response.text
    assert came_of(client, task["id"], response).status_code == 200
    assert github.check_reads == [(REPO, head)]


def a_child_run(client: TestClient, project: dict, task: dict, parent_state: str) -> str:
    """Give `task` a Completed Child Run of a Parent Run of another Task, which is in
    `parent_state`. Returns the warning the dialog is to give of it.
    """
    parent = make_task(client, project["id"], "the parent")
    with Session(client.app.state.engine) as db:
        common = {"workflow_id": "w", "workflow_name": "w", "workflow": {"steps": []}}
        parent_run = Run(
            task_id=parent["id"], task_title=parent["title"], state=parent_state, **common
        )
        db.add(parent_run)
        db.commit()
        db.add(
            Run(
                task_id=task["id"],
                task_title=task["title"],
                state="completed",
                parent_run_id=parent_run.id,
                **common,
            )
        )
        db.commit()
    return (
        f"The Parent Run on T-{parent['id']} the parent is not finished yet: merging now brings "
        "this Child Task's work into the default branch before the Parent Task's."
    )


@pytest.mark.parametrize("parent_state", UNFINISHED_RUN_STATES)
def test_an_unfinished_parent_run_is_a_warning(
    client: TestClient, project: dict, task: dict, parent_state: str
) -> None:
    message = a_child_run(client, project, task, parent_state)

    shown = assessed(client, task["id"])

    [warning] = shown["findings"]
    assert (warning["code"], warning["message"]) == ("parent_run_unfinished", message)
    assert (warning["refuses"], shown["refusal"]) == (False, None)


@pytest.mark.parametrize("parent_state", ["completed", "failed", "cancelled"])
def test_a_finished_parent_run_draws_no_warning(
    client: TestClient, project: dict, task: dict, parent_state: str
) -> None:
    a_child_run(client, project, task, parent_state)

    assert assessed(client, task["id"])["findings"] == []


def test_an_unfinished_parent_run_does_not_stop_the_press(
    client: TestClient, project: dict, task: dict
) -> None:
    a_child_run(client, project, task, "running")

    response = press(client, task["id"])

    assert response.status_code == 200, response.text
    assert task_of(client, task)["column"] == "done"
